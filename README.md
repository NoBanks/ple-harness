# nobanks-ple

An entry for the Physical-Engineering's Last Exam harness competition. It runs the [Pi](https://github.com/badlogic/pi-mono) coding agent on one sponsored model, in three steps per task.

Built from the competition's Pi submission template. What this entry adds is in `brief.py` and `harness.py`.

## How a task runs

1. **Briefing pack, no model call.** `brief.py` runs inside the task container. It lists every file in the working directory and extracts the text of the documents it finds: docx, xlsx (cell values and formulas), pptx, pdf, eml, html, csv, json and plain text, capped at 120,000 characters (less for a model with a small context window). The pack is appended to the first prompt, so the model starts from the project record. If the container has no `python3`, or the pack fails for any reason, the task runs without it.
2. **Solving session, on a budget.** Pi works to a nine-step method in the system prompt (`NOTE`): list every question and deliverable; take stock of the record and say which source governs when documents disagree; keep a notes file; save a complete first version of every deliverable by a third of the budget; compute in code with units; for mechanically checked designs reach a feasible result first and improve after; keep scratch files out of the working directory; answer every question with a number, a unit, a basis and a disposition; read each deliverable back from disk once.
3. **Checking session.** A second Pi session starts with an empty context. It gets the instruction, the pack, the list of files the first session wrote and its report as a quote. It lists the requirements again, opens the deliverables, recomputes what the conclusions rest on, runs the checks the task names, repairs what it can show is wrong, cleans the working directory and writes the final message. If the first session neither finished nor wrote any file, this is a **rescue session** instead: it writes the deliverables from the first session's notes under `/tmp`.

## The budget

The first dev runs of this entry failed in one way: the model analysed for the whole six hours and never wrote the deliverable. So every session now has a budget of tool calls and a clock, and the model is told where it stands.

| Session | Planned calls | Calls refused after |
|---|---|---|
| Solving | 100 | 130 |
| Checking | 30 | 40 |
| Rescue | 40 | 55 |

`task-tools.ts` counts the model's tool calls through Pi's `tool_call` hook and appends a `[pace: ...]` note to tool results through the `tool_result` hook: a one-line clock every ten calls, and an instruction when a third, a half, three quarters and nine tenths of the budget are used (by calls or by time, whichever is further on). At a third the note says to write the first complete version now. Past the hard limit a call is not run and the model is told to reply with its closing summary; after three refused calls the session ends and the harness moves on.

## Guards

| Guard | What it does |
|---|---|
| Restart | Pi stopped without a final message: a new session continues on the same files with what is left of the budget, up to 6 times |
| Outage | The model's endpoint failed past Pi's 8 retries: wait 2 minutes and resume, for up to 60 minutes of waiting. Pi ending before any reply is handled the same way |
| Reserve | A fifth of the task's time, at least 30 minutes (a quarter of the time on a short task), is kept for the second session. None starts with under 4 minutes left |
| Final message | A check that was cut off, crashed or ended on a model error never replaces the solving session's final message |

## Tests without a model

`tests/test_loop.py` runs `harness.solve`'s control flow through 18 scripted scenarios with a fake Pi (answers, outages, restarts, budgets, rescue, a stop at the time limit), and `tests/pace_test.mts` tests the pacing hooks against a fake extension API. Neither makes a model call.

## Run it

From the competition repository, with this repository cloned next to it (a `google-cloud` model needs a local proxy, see the competition's `docs/models.md`):

```bash
uv run python -m kit check ../ple-harness
uv run python eval/run.py ../ple-harness     # writes artifacts/
```

## Files

| File | Purpose |
|---|---|
| `submission.yaml` | The model, and the install and start commands |
| `serve.py` | The WebSocket endpoint: hands each task to `harness.solve` |
| `harness.py` | The three steps, the budgets and the guards. `NOTE` is the method prompt, `REVIEW` the checking prompt, `RESCUE` the rescue prompt |
| `brief.py` | The briefing pack. Standard library only; runs in the task container |
| `task-tools.ts` | Points Pi's `read`, `write`, `edit` and `bash` tools at the task container, and paces the session |
| `tests/` | The two offline tests |
| `taskbridge.py` | The competition protocol |
| `package.json`, `package-lock.json` | Pi 1.1.0 and every package it uses, pinned |
| `artifacts/` | The dev-set artifacts the portal grades, one folder per dev task |
| `AGENTS.md` | The competition's rules, for a coding agent working on this entry |

## License

Apache 2.0, as in the template. See `LICENSE`.
