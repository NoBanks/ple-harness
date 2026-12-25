# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Pi coding agent harness (`@earendil-works/pi-coding-agent`).

Runs one headless Pi session per task. Pi runs in the serve container while the
task's files live in the task container. `task-tools.ts` replaces Pi's built-in
`read`, `write`, `edit`, and `bash` tools with versions that operate on the task
container through `taskbridge.Relay`, and the task's MCP servers are proxied
through the same relay. Pi's agent loop handles model calls, tool execution,
retries, and conversation compaction, returning its last response as the final
message.

Each task runs in three steps:

1. A briefing pack (`brief.py`), built in the task container without a model
   call: an inventory of the working directory and the text of its documents.
   It goes into the first prompt, so the model starts from the whole record.
2. A solving session that works to the method in `NOTE`. It is restarted if it
   stops without a final message, and resumed after a wait if the model's
   endpoint fails past Pi's own retries.
3. A checking session with an empty context (`REVIEW`): it reads the
   instruction and the deliverables on disk, recomputes what the conclusions
   rest on, repairs what it can show is wrong, and writes the final message.

The model is configured from the environment variables set by the evaluator in
`models.json` for each task. Claude and Gemini models use their native APIs
under Pi's built-in provider names (`anthropic` and `google`) so Pi's catalog
supplies their limits, thinking support, and image input capabilities. Any other
model uses the OpenAI-compatible `MODEL_BASE_URL` and `MODEL_API_KEY` under a
custom `model` provider with `UNKNOWN_MODEL` limits.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import tempfile
from typing import Any

import taskbridge

HERE = pathlib.Path(__file__).resolve().parent
# npm ci, from package-lock.json
PI = shutil.which("pi") or str(HERE / "node_modules" / ".bin" / "pi")
# pi's --thinking level: off, minimal, low, medium, high, xhigh or max
THINKING = "max"
# stop pi this long before the deadline (less on short tasks) so its answer
# arrives
STOP_BEFORE_SEC = 90
CATALOG_TIMEOUT_SEC = 30
# Request features the Google Cloud route for Claude refuses. pi leaves them
# out, and the Anthropic API works without them too.
COMPAT = {
    "supportsStrictTools": False,
    "supportsMidConvoEffort": False,
    "supportsMidConvoSystemMessages": False,
    "supportsMidConvoToolChanges": False,
}
# Pi settings: retry failed requests up to 8 times with exponential backoff
# from 2 s to 60 s, and a 1-hour HTTP idle timeout so long max-effort thinking
# is not cut off at 5 minutes.
SETTINGS = {
    "defaultProjectTrust": "never",
    "quietStartup": True,
    "cacheWarming": "streaming",
    "retry": {"maxRetries": 8, "baseDelayMs": 2000, "maxAgentDelayMs": 60000},
    "httpIdleTimeoutMs": 3_600_000,
}
# A model pi's catalog does not know gets these limits; tune them for yours.
UNKNOWN_MODEL = {"input": ["text"], "contextWindow": 128000, "maxTokens": 16384}
# The Gemini 4 models and Gemini Helium read images and take 1M tokens. Pi
# compacts the conversation at CONTEXT_GUARD instead: every turn re-sends the
# context, so a smaller window caps what a long task can cost. `reasoning` stays
# unset: these models reject a thinking token budget, and the gateway applies
# their highest thinking level when the request names none.
CONTEXT_GUARD = 400_000
GEMINI_MODEL = {
    "input": ["text", "image"],
    "contextWindow": CONTEXT_GUARD,
    "maxTokens": 65536,
}
# Gemma 4 reads images and accepts 32k output tokens; at 16k its thinking ran
# out of room and the reply ended with no tool call, which Pi takes as done
GEMMA_MODEL = {"input": ["text", "image"], "contextWindow": 128000, "maxTokens": 32768}
# fresh Pi runs after one stops without a final message, while time remains
MAX_RUNS = 6
MIN_RESTART_SEC = 600
# when the model's endpoint fails past Pi's own retries (an outage, a rate
# limit), wait OUTAGE_WAIT_SEC and resume, for up to OUTAGE_MAX_SEC of waiting
OUTAGE_WAIT_SEC = 120
OUTAGE_MAX_SEC = 3600
RESUME = (
    "\n\n---\nAn earlier session of you worked on this task and stopped before"
    " finishing. Everything it wrote is still in the container. Look at what"
    " already exists under the working directory, then finish every"
    " deliverable the task asks for and check it."
)
# brief.py runs in the task container before the first model call
BRIEF = HERE / "brief.py"
BRIEF_TIMEOUT_SEC = 240
# the pack's hard limit in characters; a model with a smaller context window
# gets one character per token of its window
MAX_PACK_CHARS = 240_000
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
BRIEF_NOTE = (
    "\n\n---\nBriefing pack, made before any work on the task began: an"
    " inventory of the working directory as it was given and the text"
    " extracted from its documents. Files written since then are not in it."
    " It is an extract, not the record. Open the files themselves where"
    " layout, tables, drawings or exact figures matter, and use the task's"
    " tools for anything that is not a file.\n\n"
)
# a reply that ends with one of these stop reasons is not a finished answer
UNFINISHED = {"toolUse", "tool_use", "error", "aborted", "length"}
# the checking session gets this much of the task's time (time_share caps it at
# a quarter of what is left), and is skipped when less than REVIEW_MIN_SEC is left
REVIEW_RESERVE_SEC = 1800
REVIEW_MIN_SEC = 240
# the earlier session's final message, as quoted to the checking session
MAX_QUOTED_CHARS = 20000
NOTE = (
    "You are working on an engineering task, as the engineer responsible for"
    " it. Your tools act on the task's Linux container, whose working"
    " directory is {workdir}; it has no internet access. You have about"
    " {minutes} minutes for this session; it is stopped when they are up.\n\n"
    "How to work:\n"
    "1. Read the whole instruction. List every question it asks and every"
    " deliverable it names, with the exact file name, format, location, form"
    " or template, author, recipients and date it asks for.\n"
    "2. Take stock of the record before you conclude anything. When a"
    " briefing pack follows the instruction, it lists the files in the"
    " working directory and holds the text of its documents: read all of it,"
    " then open what it could not capture (drawings, images, large files)."
    " When none follows, list the files yourself and open every document."
    " Look at the tools you have. Weigh every document that could bear on"
    " the task, including"
    " the ones that look peripheral. Project records hold"
    " superseded revisions, amended figures and documents that disagree."
    " Decide which source governs (the latest revision, the certified or"
    " signed document, the project's own procedure) and say what that rests"
    " on.\n"
    "3. Compute with code, not in your head. Carry units through every step,"
    " compare each result with the limit or criterion that governs it, and"
    " check that its magnitude is plausible.\n"
    "4. When the result is checked mechanically (a script, a model, a design"
    " with constraints and an objective): first produce a deliverable that"
    " meets every hard constraint and save it, then improve the objective and"
    " check again after each change. Never give up a hard constraint for a"
    " better objective. Write your own check of the stated constraints and"
    " run the deliverable the way the instruction says it will be run.\n"
    "5. Keep notes, drafts and helper scripts under /tmp, never in the"
    " working directory: everything you leave there is read as part of your"
    " answer. Put each deliverable exactly where and in the format the"
    " instruction asks, and save a complete version early; work that is not"
    " on disk when time runs out counts for nothing.\n"
    "6. In a written deliverable, answer every question asked, each with its"
    " number and unit, the basis and the working behind it, a clear"
    " disposition, and who has to do what next.\n"
    "7. Before you finish, read each deliverable back from disk as its"
    " reader would (convert a document to text), compare it with your list"
    " from step 1, and fix what is missing or wrong.\n\n"
    "When you are done, reply with a summary of what you delivered and where,"
    " with the main results."
)
REVIEW = (
    "\n\n---\nYou are the independent checker of the task above. An earlier"
    " session of you worked on it; its files are in the container and its"
    " closing report is quoted at the end. Do not trust the report.\n"
    "1. List from the instruction every question asked and every deliverable"
    " required (file name, format, location, form, people, date).\n"
    "2. Open each deliverable from disk. Confirm that it exists where it is"
    " required, opens in its format, and answers every question.\n"
    "3. Check the facts it relies on against the source documents, and"
    " recompute the numbers that carry the conclusions yourself, in code. Run"
    " every check the instruction describes, the way it says the result will"
    " be run.\n"
    "4. Fix every defect you can demonstrate, in the deliverables themselves."
    " Leave correct work as it is. If a deliverable is missing or unfinished,"
    " complete it. Check again after every change.\n"
    "5. Keep your own notes and scripts under /tmp, and remove from the"
    " working directory any notes, drafts or helper files that are not part"
    " of the answer. Never delete or overwrite a file that was given with"
    " the task. Save each repair as soon as it is made: this session is"
    " stopped when its time is up.\n\n"
    "End with the final message for the person who asked: what is delivered"
    " and where, with the main results. It replaces the earlier report, so it"
    " must stand on its own.\n\nThe earlier session's report:\n"
)


def provider() -> tuple[str, dict[str, Any]]:
  """Returns the Pi provider name and its `models.json` entry.

  Returns:
    A tuple of `(provider_name, provider_config)`.
  """
  if os.environ.get("ANTHROPIC_BASE_URL"):
    return "anthropic", {
        "baseUrl": os.environ["ANTHROPIC_BASE_URL"],
        "api": "anthropic-messages",
        "apiKey": "$ANTHROPIC_API_KEY",
        "compat": COMPAT,
    }
  if os.environ.get("GOOGLE_GEMINI_BASE_URL"):
    return "google", {
        "baseUrl": os.environ["GOOGLE_GEMINI_BASE_URL"] + "/v1beta",
        "api": "google-generative-ai",
        "apiKey": "$GEMINI_API_KEY",
    }
  return "model", {
      "baseUrl": os.environ["MODEL_BASE_URL"],
      "api": "openai-completions",
      "apiKey": "$MODEL_API_KEY",
  }


def limits_for(model: str) -> dict[str, Any]:
  """Returns the limits of a model Pi's catalog does not know.

  Args:
    model: Model identifier string.

  Returns:
    The `models.json` fields (`input`, `contextWindow`, `maxTokens`).
  """
  name = model.lower()
  if "gemma" in name:
    return GEMMA_MODEL
  if "gemini" in name:
    return GEMINI_MODEL
  return UNKNOWN_MODEL


def in_catalog(name: str, model: str, env: dict[str, str]) -> bool:
  """Checks whether Pi's built-in model catalog recognizes `model`.

  If the probe hangs beyond `CATALOG_TIMEOUT_SEC` or fails, returns `False` so
  the model is configured explicitly with `UNKNOWN_MODEL` limits.

  Args:
    name: Provider name (`anthropic`, `google`, or `model`).
    model: Model identifier string.
    env: Subprocess environment variables for the Pi CLI probe.

  Returns:
    `True` if `(name, model)` appears in `pi --list-models`, else `False`.
  """
  try:
    out = subprocess.run(
        [PI, "--offline", "--list-models", model],
        env=env,
        capture_output=True,
        text=True,
        timeout=CATALOG_TIMEOUT_SEC,
        check=False,
    ).stdout
  except (subprocess.TimeoutExpired, OSError):
    return False
  return any(line.split()[:2] == [name, model] for line in out.splitlines())


def configure(
    agent_dir: pathlib.Path,
    relay: taskbridge.Relay,
    session: taskbridge.Session,
    env: dict[str, str],
) -> tuple[str, str]:
  """Writes Pi's model, settings, and MCP configuration files for a task.

  Args:
    agent_dir: Directory where Pi reads its configuration files.
    relay: Local HTTP relay for the task container and its MCP servers.
    session: Active task session.
    env: Environment dictionary passed to Pi subprocesses.

  Returns:
    A tuple of `(provider_name, model_name)`.
  """
  model = os.environ["MODEL_NAME"]
  name, config = provider()
  models = agent_dir / "models.json"
  # `pi --list-models` reads the provider here
  models.write_text(json.dumps({"providers": {name: config}}))
  if not in_catalog(name, model, env):
    config["models"] = [{"id": model, "name": model, **limits_for(model)}]
    models.write_text(json.dumps({"providers": {name: config}}))
  (agent_dir / "settings.json").write_text(json.dumps(SETTINGS))
  servers = {
      s["name"]: {"url": relay.mcp_url(s["name"]), "timeout": 300}
      for s in session.mcp_servers
  }
  (agent_dir / "mcp.json").write_text(json.dumps({"mcpServers": servers}))
  return name, model


class Run:
  """Tracks JSON stream events from a single Pi subprocess run."""

  def __init__(
      self, session: taskbridge.Session, model: str, publish: bool = True
  ):
    self.session, self.model, self.replies = session, model, 0
    # the checking session keeps its text here until it ends cleanly, so a
    # half-finished check never replaces the solving session's final message
    self.publish, self.text = publish, ""
    # the last assistant message: its text, how it ended, and whether it was
    # a model error Pi gave up on
    self.last, self.stop, self.failed = "", "", False

  def begin(self) -> int:
    """Clears the last-message state before a new Pi run; returns `replies`."""
    self.last, self.stop, self.failed = "", "", False
    return self.replies

  @property
  def finished(self) -> bool:
    """Whether the run's last message was a complete answer with text."""
    return bool(self.last) and self.stop not in UNFINISHED and not self.failed

  async def on_event(self, event: dict[str, Any]) -> None:
    """Processes a parsed JSON event from Pi, updating final message and usage.

    Args:
      event: Decoded JSON event dictionary from Pi's stdout stream.
    """
    kind, message = event.get("type"), event.get("message") or {}
    if kind == "message_end" and message.get("role") == "assistant":
      self.replies += 1
      text = "\n".join(
          b.get("text", "")
          for b in message.get("content") or []
          if b.get("type") == "text"
      )
      self.last = text.strip()
      self.stop = str(message.get("stopReason") or "")
      if self.last:
        self.text = self.last
        if self.publish:
          self.session.final_message = self.text
      self.failed = self.stop == "error"
      if self.failed:
        await self.session.log(
            f"pi: model error: {message.get('errorMessage')}"
        )
      # input_tokens counts cached prompt tokens too
      u = message.get("usage") or {}
      await self.session.usage(
          self.model,
          input_tokens=u.get("input", 0)
          + u.get("cacheRead", 0)
          + u.get("cacheWrite", 0),
          output_tokens=u.get("output", 0),
          cache_read_tokens=u.get("cacheRead", 0),
      )
    elif kind == "tool_execution_start":
      await self.session.log(
          f"pi: {event.get('toolName')} {json.dumps(event.get('args'))[:300]}"
      )
    elif kind in ("auto_retry_start", "compaction_start"):
      await self.session.log(f"pi: {kind} {json.dumps(event)[:300]}")

  async def on_line(self, line: bytes) -> None:
    """Parses a raw stdout line from Pi as JSON and forwards it to `on_event`.

    Args:
      line: Raw line bytes emitted by Pi.
    """
    try:
      event = json.loads(line)
    except ValueError:
      return
    if isinstance(event, dict):
      await self.on_event(event)


async def briefing(session: taskbridge.Session, limit: int) -> str:
  """Builds the briefing pack in the task container, without a model call.

  Any failure (no `python3` in the container, a timeout, an unreadable file)
  returns an empty pack, and the task runs as it would without one.

  Args:
    session: Active task session.
    limit: The most characters the pack may hold.

  Returns:
    `BRIEF_NOTE` and the pack's text, or an empty string.
  """
  if session.workdir.rstrip("/") == "":
    await session.log("harness: no briefing pack: the working directory is /")
    return ""
  script, out = "/tmp/.ple-brief.py", "/tmp/.ple-brief.txt"
  run = f"python3 {script} {shlex.quote(session.workdir)} {out}"
  # `timeout` ends the script even if the evaluator's own limit does not
  guard = BRIEF_TIMEOUT_SEC - 15
  try:
    await session.write_file(script, BRIEF.read_bytes())
    done = await session.exec(
        "if command -v timeout >/dev/null 2>&1;"
        f" then timeout -k 5 {guard} {run}; else {run}; fi",
        timeout_sec=BRIEF_TIMEOUT_SEC,
    )
    text = ""
    if done.get("exit_code") == 0:
      text = (await session.read_file(out)).decode("utf-8", "replace")
    await session.exec(f"rm -f {script} {out}", timeout_sec=30)
  except taskbridge.Cancelled:
    raise
  except Exception as exc:  # pylint: disable=broad-exception-caught
    await session.log(f"harness: no briefing pack: {type(exc).__name__}: {exc}")
    return ""
  text = CONTROL.sub("", text).strip()
  if len(text) > limit:
    text = text[:limit] + "\n[the briefing pack is cut here; read the rest from the files]"
  await session.log(f"harness: briefing pack, {len(text)} characters")
  return BRIEF_NOTE + text if text else ""


def minutes_for(session: taskbridge.Session, reserve: float) -> int:
  """Returns the minutes a Pi run started now gets, as `run_process` cuts it."""
  share = taskbridge.time_share(session.time_left(), reserve)
  return max(1, round((share or 21600) / 60))


async def solve(session: taskbridge.Session) -> str:
  """Runs Pi on a single task and returns the final response.

  Creates an isolated temporary agent home, configures tools and MCP servers to
  communicate through `taskbridge.Relay`, and feeds the task instruction on
  standard input.

  Args:
    session: Active task session.

  Returns:
    The final message produced by Pi.

  Raises:
    RuntimeError: If Pi never got an assistant reply from the model.
  """
  with tempfile.TemporaryDirectory(
      prefix="pi-",
      dir=os.environ.get("HOME") or None,
      ignore_cleanup_errors=True,
  ) as scratch:
    agent_dir, work = (
        pathlib.Path(scratch) / "agent",
        pathlib.Path(scratch) / "work",
    )
    agent_dir.mkdir()
    work.mkdir()
    async with taskbridge.Relay(session) as relay:
      env = relay.env()
      env.update(
          PI_CODING_AGENT_DIR=str(agent_dir),
          PI_OFFLINE="1",
          PI_SKIP_VERSION_CHECK="1",
          PI_TELEMETRY="0",
          NODE_NO_WARNINGS="1",
          TASK_WORKDIR=session.workdir,
      )
      name, model = await asyncio.to_thread(
          configure, agent_dir, relay, session, env
      )
      thinking = "high" if "gemma" in model.lower() else THINKING
      base = [
          PI,
          "--print",
          "--mode",
          "json",
          "--no-session",
          "-nc",
          "-ns",
          "-np",
          "-na",
          "-e",
          str(HERE / "task-tools.ts"),
          "--provider",
          name,
          "--model",
          model,
          "--thinking",
          thinking,
          "--append-system-prompt",
      ]

      def argv(reserve: float) -> list[str]:
        """Returns Pi's command line, telling it the time this run gets."""
        note = NOTE.format(
            workdir=session.workdir, minutes=minutes_for(session, reserve)
        )
        return base + [note]

      run = Run(session, model)
      window = limits_for(model)["contextWindow"]
      pack = await briefing(session, min(MAX_PACK_CHARS, window))
      prompt = session.instruction + pack
      restarts = waited = choked = 0
      while True:
        before = run.begin()
        done = await taskbridge.run_process(
            argv(REVIEW_RESERVE_SEC),
            session,
            env=env,
            cwd=str(work),
            on_line=run.on_line,
            stdin=prompt.encode("utf-8", "replace"),
            # leaves the checking session its share of the time
            stop_before_sec=REVIEW_RESERVE_SEC,
            log_prefix="pi: ",
        )
        answered = run.replies - before
        left = session.time_left()
        if done.stopped or run.finished:
          break
        if left is not None and left < MIN_RESTART_SEC:
          break
        if run.failed or not answered:
          # the model's endpoint failed past Pi's own retries, or Pi ended
          # before any reply: wait, then go on from the files
          if waited >= OUTAGE_MAX_SEC:
            break
          if pack and answered <= 1:
            choked += 1
            if choked >= 2:
              # the request itself may be what fails: go on without the pack
              await session.log("harness: dropping the briefing pack")
              pack = ""
          await session.log(
              f"harness: model unavailable (pi exit {done.code}), waiting"
          )
          await asyncio.sleep(OUTAGE_WAIT_SEC)
          waited += OUTAGE_WAIT_SEC
        else:
          restarts += 1
          if restarts >= MAX_RUNS:
            break
          await session.log(f"harness: pi stopped early, restart {restarts}")
        prompt = session.instruction + pack + RESUME
      if not run.replies:
        raise RuntimeError(
            f"pi exited with {done.code} before the model answered:"
            f" {done.stderr[-2000:]}"
        )
      await review(session, argv, env, str(work), model, pack)
  return session.final_message or "(pi stopped without a final message)"


async def review(
    session: taskbridge.Session,
    argv: Any,
    env: dict[str, str],
    cwd: str,
    model: str,
    pack: str,
) -> None:
  """Runs a fresh Pi session that checks and repairs the first one's work.

  The checker starts with an empty context, so it re-reads the instruction and
  the deliverables on disk instead of the solving session's reasoning. Its
  final message replaces the solving session's only when it ends by itself with
  a complete answer; a check cut short by the deadline, by a model error or by
  a crash keeps the earlier one.

  Args:
    session: Active task session.
    argv: Returns Pi's command line for a run with a given time reserve.
    env: Environment dictionary passed to Pi subprocesses.
    cwd: Pi's scratch working directory.
    model: Model identifier string, for usage reports.
    pack: The briefing pack the solving session was given.
  """
  first = session.final_message
  report = first[:MAX_QUOTED_CHARS] or "(it stopped without a report)"
  prompt = (session.instruction + pack + REVIEW + report).encode(
      "utf-8", "replace"
  )
  for attempt in (1, 2):
    left = session.time_left()
    if left is not None and left < REVIEW_MIN_SEC:
      await session.log(f"harness: no check, {left:.0f} s left")
      return
    check = Run(session, model, publish=False)
    await session.log(f"harness: checking session {attempt} starts")
    done = await taskbridge.run_process(
        argv(STOP_BEFORE_SEC),
        session,
        env=env,
        cwd=cwd,
        on_line=check.on_line,
        stdin=prompt,
        stop_before_sec=STOP_BEFORE_SEC,
        log_prefix="pi: ",
    )
    clean = check.finished and not done.stopped
    await session.log(
        f"harness: checking session ended, clean={clean},"
        f" stopped={done.stopped}, exit={done.code}, replies={check.replies}"
    )
    if clean:
      session.final_message = check.last
    elif check.text and not first:
      session.final_message = check.text
    if clean or done.stopped or attempt == 2:
      return
    left = session.time_left()
    if left is not None and left < OUTAGE_WAIT_SEC + REVIEW_MIN_SEC:
      return
    if check.failed or not check.replies:
      # a model error ended the check: wait once, then check again
      await asyncio.sleep(OUTAGE_WAIT_SEC)