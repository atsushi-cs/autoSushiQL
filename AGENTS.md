# AGENTS.md

Instructions for coding agents (Claude Code and Codex) working on autoSushiQL.
See `README.md` for architecture and setup, and `progress.md` for the build log
and known model failures.

## Delegating by difficulty

The user wants work routed to a model that matches its difficulty. This section
is the standing request to use subagents for that. Rate each task, then use the
matching row for the tool you are running in.

| Tier | Claude Code | Codex | Codex effort |
|---|---|---|---|
| **Hard** | `opus` | `gpt-6.3-astra` | `high` |
| **Medium** | `sonnet` | `gpt-6.2-sol` | `medium` |
| **Easy** | `haiku` | `gpt-6-luna` | `low` |
| **Visual check** | `sonnet` | `gpt-6.1-terra` | `medium` |

### What belongs in each tier

**Hard:** a mistake could lose data, leak secrets or give wrong answers without
an error, or the work needs a design decision.
- Read-only enforcement, SQL validation, timeouts, anything that touches
  credentials or connection URLs
- The agent loop (`src/agent.py`) and provider adapters (`src/providers.py`)
- Differences between SQLite, Postgres and MySQL
- Eval scoring: deciding whether two query results mean the same thing
- Bugs with no known cause, designs that span several files, and final review

**Medium:** the approach is clear, but it takes real code and judgment.
- New API endpoints and React components that follow existing patterns
- Tests for behaviour that is already specified
- Bug fixes with a known cause, and refactors within one module

**Easy:** mechanical, and quick to check by looking at the result.
- Docs, comments, renames, dependency lists, formatting
- Finding files or usages, summarising logs
- Adding ground-truth questions whose SQL someone has already checked

**Visual check:** looking at the running UI in light, dark and narrow layouts.

### Rules

- If a task sits between two tiers, use the higher one.
- Split mixed tasks: a hard model settles the design, then cheaper models do the
  parts that are fully specified.
- Do a task directly when explaining it would take longer than doing it. Don't
  delegate a one-line edit.
- If a model fails the same task twice, move it up one tier and pass along what
  was tried.
- Give each subagent the goal, the files it may touch, what done looks like and
  the command that proves it. It cannot see your conversation.
- Never let two agents edit the same file at the same time.
- The agent that delegated the work owns the result: read the diff and run the
  checks before calling it done.
- If a listed model is unavailable, say so. Don't quietly use a weaker model for
  a hard task.

### How to pick the model

- **Claude Code:** set `model` on the Agent tool to the name in the table.
- **Codex:** set the model and effort when spawning a subagent. To run a task
  from a script or from Claude Code, start a separate process:

  ```bash
  codex exec -s read-only -m gpt-6-luna -c model_reasoning_effort='"low"' "<task>"
  ```

  Use `-s workspace-write` only when the task has to edit files.

`gpt-6.3-astra` and `gpt-6.2-sol` need a recent Codex CLI. Version 0.164.0
rejects them as "not supported"; 0.166.0 runs Astra. If you see that error,
check `codex --version` first.

## Cross-review between Claude and Codex

The tool that did not write the code reviews it.

1. Review every **hard** change and every finished phase. Medium changes get a
   review when they touch `src/`. Easy changes don't need one.
2. Claude's work is reviewed by `gpt-6.3-astra`. From the repo root:

   ```bash
   codex exec review --uncommitted -m gpt-6.3-astra -c model_reasoning_effort='"high"'
   ```

   Use `--base main` instead of `--uncommitted` for a committed branch.
3. Codex's work is reviewed by `opus`:

   ```bash
   git add -N .   # makes new files show up in the diff
   git diff main | claude -p --model opus "Review this diff for real defects. Do not edit files."
   ```

4. Reviewers report and don't edit. Don't tell the reviewer what you expect it to
   find.
5. The author checks each finding against the code before acting on it: fix the
   real ones, and give a reason for each one rejected.
6. If the two still disagree after one round, show the user both positions.

## Project rules

- Treat every connected database as precious. Never run write or DDL statements
  against one; test on a throwaway copy in a temp directory.
- Never commit databases, `.env` files or connection URLs containing passwords.
- Run the backend from the repo root (`uvicorn api:app --app-dir src --port 8000`);
  the data paths are relative.
- For backend changes, run `pytest`. If you touch the prompt, the tools or the agent
  loop, also run `python scripts/run_eval.py --models llama3.1:8b --repeat 3` and
  compare with the results in `progress.md`. A single run is too noisy to judge by.
- Keep follow-up off by default. Small models copy the SQL they are shown and then get
  unrelated questions wrong.
- This repo is public. Check what you are about to commit, and don't put anyone's
  email address or other personal details in files.
- `demo/` shows the current UI. If a change makes it out of date, say so.
- For frontend changes, run `npm run lint` and `npm run build` in `frontend/`.
- Record new model mistakes in the failure log in `progress.md`.
- Commit or push only when the user asks.
