# nobanks-ple

An entry for the Physical-Engineering's Last Exam harness competition. It runs the [Pi](https://github.com/badlogic/pi-mono) coding agent on one sponsored model, in three steps per task.

Built from the competition's Pi submission template. What this entry adds is in `brief.py` and `harness.py`.

## How a task runs

1. **Briefing pack, no model call.** `brief.py` runs inside the task container. It lists every file in the working directory and extracts the text of the documents it finds: docx, xlsx (cell values and formulas), pptx, pdf, eml, html, csv, json and plain text, capped at about 180,000 characters (less for a model with a small context window). The pack is appended to the first prompt, so the model starts from the whole project record and does not spend its first twenty tool calls opening files one at a time. If the container has no `python3`, or the pack fails for any reason, the task runs without it.
2. **Solving session.** Pi works to a seven-step method in the system prompt (`NOTE`): list every question and deliverable; weigh the whole record and say which source governs when documents disagree; compute in code with units; for mechanically checked designs reach a feasible result first and improve after; keep scratch files out of the working directory; answer every question with a number, a unit, a basis and a disposition; read each deliverable back from disk.
3. **Checking session.** A second Pi session starts with an empty context. It gets the instruction, the pack and the first session's report as a quote. It lists the requirements again, opens the deliverables, recomputes what the conclusions rest on, runs the checks the task names, repairs what it can show is wrong, cleans the working directory and writes the final message.

## Guards

| Guard | What it does |
|---|---|
| Restart | Pi stopped without a final message: a new session continues on the same files, up to 6 times |
| Outage | The model's endpoint failed past Pi's 8 retries: wait 2 minutes and resume, for up to 60 minutes of waiting. Pi ending before any reply is handled the same way |
| Reserve | The last 30 minutes of the task's time, or a quarter of it on a short task, are kept for the check. No check starts with under 4 minutes left. Each session is told how many minutes it has |
| Final message | A check that was cut off, crashed or ended on a model error never replaces the solving session's final message |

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
| `harness.py` | The three steps and the guards. `NOTE` is the method prompt, `REVIEW` the checking prompt |
| `brief.py` | The briefing pack. Standard library only; runs in the task container |
| `task-tools.ts` | Points Pi's `read`, `write`, `edit` and `bash` tools at the task container |
| `taskbridge.py` | The competition protocol |
| `package.json`, `package-lock.json` | Pi 1.1.0 and every package it uses, pinned |
| `artifacts/` | The dev-set artifacts the portal grades, one folder per dev task |
| `AGENTS.md` | The competition's rules, for a coding agent working on this entry |

## License

Apache 2.0, as in the template. See `LICENSE`.
