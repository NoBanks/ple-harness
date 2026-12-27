"""Offline test of harness.solve's control flow with a fake Pi and a fake session. No model, no Docker.
Run from the repository root, in the harness environment: python tests/test_loop.py"""
import asyncio, json, sys

sys.path.insert(0, ".")
import taskbridge
import harness


class FakeSession:
    def __init__(self, left=21600, found=None):
        self.workdir, self.instruction, self.final_message = "/app", "Do the task.", ""
        self.mcp_servers, self.clock, self.limit, self.logs = [], 0.0, left, []
        self.found = found  # what `find -newer` prints; None = the listing fails

    def time_left(self):
        return self.limit - self.clock

    async def log(self, m):
        self.logs.append(m)

    async def usage(self, *a, **k):
        pass

    async def write_file(self, *a, **k):
        pass

    async def exec(self, command, **k):
        if self.found is not None and "find " in command:
            return {"exit_code": 0, "output": self.found}
        if self.found is not None and command.startswith("ls -lt /tmp"):
            return {"exit_code": 0, "output": "-rw-r--r-- 1 root root 10 NOTES.md"}
        return {"exit_code": 1}

    async def read_file(self, *a, **k):
        return b""


class FakeRelay:
    def __init__(self, s):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def env(self):
        return {}

    def mcp_url(self, n):
        return ""


def msg(text, stop="stop", tool=False):
    content = [{"type": "text", "text": text}] if text else []
    return json.dumps({"type": "message_end", "message": {"role": "assistant", "content": content,
                                                           "stopReason": "toolUse" if tool else stop, "usage": {}}}).encode()


TOOL = json.dumps({"type": "tool_execution_start", "toolName": "bash", "args": {}}).encode()


def scenario(name, script, left=21600, expect=None, raises=False, found=None, want=None):
    """script: list of runs; each run = (seconds, [lines], code, stopped). want(calls) -> bool, extra check."""
    s = FakeSession(left, found)
    runs = iter(script)
    calls = []

    async def fake_run(argv, session, *, env, cwd, on_line, stdin, stop_before_sec, log_prefix=""):
        secs, lines, code, stopped = next(runs)
        calls.append({
            "left": round(session.time_left()), "reserve": round(stop_before_sec),
            "resume": b"stopped before" in stdin, "checker": b"independent checker" in stdin,
            "rescue": b"without saving any deliverable" in stdin, "files": b"since the task" in stdin,
            "role": env.get("PLE_PACE_ROLE"), "soft": env.get("PLE_PACE_SOFT"), "hard": env.get("PLE_PACE_HARD"),
            "used": env.get("PLE_PACE_USED"), "timed": float(env.get("PLE_PACE_T1", 0)) > float(env.get("PLE_PACE_T0", 1)),
            "note_calls": "about " + argv[-1].split("Budget: about ")[1].split(" ")[0] if "Budget: about " in argv[-1] else "?",
            "stdin": stdin,
        })
        for l in lines:
            await on_line(l)
        session.clock += secs
        return taskbridge.Finished(code=code, stderr="boom", stopped=stopped)

    async def fake_sleep(n):
        s.clock += n

    harness.taskbridge.run_process = fake_run
    harness.taskbridge.Relay = FakeRelay
    harness.asyncio.sleep = fake_sleep
    harness.configure = lambda *a: ("google", "gemini-4-hydrogen")
    try:
        out = asyncio.get_event_loop().run_until_complete(harness.solve(s))
        ok = (not raises) and (expect is None or out == expect)
    except RuntimeError as e:
        out, ok = f"RuntimeError: {str(e)[:40]}", raises
    if ok and want is not None:
        ok = bool(want(calls))
    left_end = s.time_left()
    print(f"{'PASS' if ok and left_end > 0 else 'FAIL'}  {name}: final={out!r:.60} runs={len(calls)} time_left={left_end:.0f}")
    for c in calls:
        print("        left={left} reserve={reserve} resume={resume} checker={checker} rescue={rescue} files={files}"
              " pace={role}/{soft}/{hard}/used {used} timed={timed} note={note_calls}".format(**c))
    return ok and left_end > 0


E = msg("", "error")
results = [
    scenario("normal: solver answers, checker answers", [(600, [msg("thinking", tool=True), msg("SOLVED")], 0, False),
                                                        (300, [msg("CHECKED")], 0, False)], expect="CHECKED",
             want=lambda c: c[0]["role"] == "solve" and c[0]["soft"] == "100" and c[0]["hard"] == "130" and c[0]["timed"]
             and c[0]["reserve"] == 4320 and c[1]["role"] == "check" and c[1]["soft"] == "30" and c[1]["checker"]
             and not c[1]["rescue"] and not c[1]["files"] and c[0]["note_calls"] == "about 100"),
    scenario("outage twice, then solver, then checker", [(200, [E], 1, False), (200, [E], 1, False),
                                                        (600, [msg("SOLVED")], 0, False), (300, [msg("CHECKED")], 0, False)], expect="CHECKED"),
    scenario("narration then empty last turn -> restart", [(300, [msg("Let me look", tool=True), msg("")], 0, False),
                                                          (600, [msg("SOLVED")], 0, False), (300, [msg("CHECKED")], 0, False)], expect="CHECKED"),
    scenario("checker crashes after narration: keep solver's answer", [(600, [msg("SOLVED")], 0, False),
                                                                      (60, [msg("Let me open the files", tool=True)], 1, False),
                                                                      (60, [msg("Let me open the files", tool=True)], 1, False)], expect="SOLVED"),
    scenario("checker stopped by deadline: keep solver's answer", [(600, [msg("SOLVED")], 0, False),
                                                                  (1700, [msg("partial", tool=True)], -1, True)], expect="SOLVED"),
    scenario("checker model error then clean", [(600, [msg("SOLVED")], 0, False), (30, [msg("x", tool=True), E], 1, False),
                                               (300, [msg("CHECKED")], 0, False)], expect="CHECKED"),
    scenario("solver stopped at reserve with text, checker finishes", [(17280, [msg("draft done", tool=True)], -1, True),
                                                                      (900, [msg("CHECKED")], 0, False)], expect="CHECKED"),
    scenario("1 h task: outage near the end must not overrun", [(2400, [msg("work", tool=True), E], 1, False),
                                                               (500, [msg("SOLVED")], 0, False), (200, [E], 1, False),
                                                               (100, [E], 1, False)], left=3600, expect="SOLVED",
             want=lambda c: c[0]["reserve"] == 1800),
    scenario("pi never answers: waits, then raises", [(5, [], 1, False)] * 40, raises=True),
    scenario("endless model errors: bounded, returns last text", [(100, [msg("some work", tool=True), E], 1, False)] * 40),
    # new on Dec 27: budgets, rescue, the list of written files
    scenario("call budget used with no answer: no restart, on to the check",
             [(3000, [TOOL] * 130 + [msg("still analysing", tool=True)], 0, False), (300, [msg("CHECKED")], 0, False)],
             expect="CHECKED", want=lambda c: len(c) == 2 and c[1]["role"] == "check"),
    scenario("restart carries the calls already used",
             [(900, [TOOL] * 40 + [msg("Let me look", tool=True), msg("")], 0, False),
              (600, [msg("SOLVED")], 0, False), (300, [msg("CHECKED")], 0, False)], expect="CHECKED",
             want=lambda c: c[1]["used"] == "40" and c[1]["resume"] and c[1]["note_calls"] == "about 60" and c[2]["used"] == "0"),
    scenario("nothing saved and no answer: rescue session with its own budget",
             [(17280, [TOOL] * 90 + [msg("", tool=True)], -1, True), (900, [msg("RESCUED")], 0, False)], found="",
             expect="RESCUED", want=lambda c: c[1]["rescue"] and not c[1]["checker"] and c[1]["soft"] == "40"
             and c[1]["hard"] == "55" and b"NOTES.md" in c[1]["stdin"]),
    scenario("answered but wrote no file: a check, told that no file was written",
             [(600, [msg("SOLVED")], 0, False), (300, [msg("CHECKED")], 0, False)], found="", expect="CHECKED",
             want=lambda c: c[1]["checker"] and not c[1]["rescue"] and b"(none)" in c[1]["stdin"]),
    scenario("files were written: the checker gets the list",
             [(600, [msg("SOLVED")], 0, False), (300, [msg("CHECKED")], 0, False)], found="/app/output/memo.docx\n",
             expect="CHECKED", want=lambda c: c[1]["checker"] and c[1]["files"] and b"/app/output/memo.docx" in c[1]["stdin"]
             and c[1]["stdin"].index(b"memo.docx") < c[1]["stdin"].index(b"earlier session's report")),
    scenario("stopped by the time limit with a file saved and no summary: the final message lists the file",
             [(450, [TOOL, msg("", tool=True)], -1, True)], left=599, found="/app/hello.txt\n",
             expect=harness.STOPPED_NOTE + "/app/hello.txt", want=lambda c: len(c) == 1),
    scenario("stopped by the time limit with nothing saved and no summary: the placeholder stays",
             [(450, [TOOL, msg("", tool=True)], -1, True)], left=599, found="",
             expect="(pi stopped without a final message)"),
    scenario("checker stops unfinished with its budget used: no second check",
             [(600, [msg("SOLVED")], 0, False), (900, [TOOL] * 40 + [msg("", tool=True)], 0, False)], expect="SOLVED",
             want=lambda c: len(c) == 2),
]
print("ALL PASS" if all(results) else "SOME FAILED")
