---
name: delegate-to-gemini
description: Delegate a code task to a Gemini agent through `gemini-run` (Gemini CLI, billed to your Google Cloud project through Vertex AI, so it spends the Google Cloud credits). Use when the user asks for Gemini, wants to spend Google Cloud credits on coding work, or wants a second model's take on a code task. Code only: never client documents, transcripts, personal data or credentials.
---

# delegate-to-gemini: `gemini-run`

Script: `gemini-run` in this folder (link it onto `$PATH`), Python stdlib only.
Engine: **Gemini CLI** (`npm i -g @google/gemini-cli`; developed against 0.74.1).

## Data boundary (hard rule)

Gemini runs at Google, outside your organization's control. Send **code tasks only**. Never a client
document, a call transcript, a client name, personal data, a credential or any other secret.
Everything in the workspace folder can be read by the agent and sent to Google, so the
workspace must be a code folder. `gemini-run` refuses `$HOME`, `/`, secret folders (`~/.config`, `~/.ssh`, `~/.claude`, `~/.gnupg`,
`~/.kube`, `~/.aws`, `~/.docker`, `~/.password-store`) and every path listed, one per line, in
`~/.config/gemini-run/deny-paths` (put client and personal-data project folders there). The deny list is a safety net, not permission: judge every task.

## Use

```sh
gemini-run status                                   # config, never secrets; READY or what is missing
gemini-run ping [--model pro]                       # tiny read-only call: proves auth + billing
gemini-run models                                   # models usable with this config
gemini-run run --workspace <repo> "<task>"          # default: flash tier, may EDIT files, no shell
gemini-run run --workspace <repo> --readonly "<q>"  # plan mode: reads only, answers
gemini-run run --workspace <repo> --model pro "<task>"
gemini-run run --workspace <repo> --worktree "<task>"   # in a new git worktree (keeps main clean)
gemini-run run --workspace <repo> --yolo "<task>"   # also auto-approves shell commands: only when needed
echo "<long task>" | gemini-run run --workspace <repo> -
```

Options: `--model pro|flash|<explicit id>` (pro/flash map to `GEMINI_RUN_MODEL_PRO/FLASH`; unset =
the CLI's default), `--timeout` seconds (default 1800, exit 124 on timeout), `--json` (answer plus
token stats). Exit codes: 0 ok, 2 not configured, 3 workspace refused, 4 key not obtained, 124 timeout, otherwise the CLI's own code.

**State the model and mode used each time.** Run long tasks with
`run_in_background: true`. Review what it changed (`git diff`) before trusting it; Gemini's
output gets the same independent check as any delegated work.

## What it does

- Auth: `GEMINI_RUN_AUTH=service-account` (JSON key, default) or `api-key` (Vertex AI API key bound
  to a service account, express mode: the CLI gets `GOOGLE_API_KEY` and no project/location).
- Reads `~/.config/gemini-run/env` (mode 600, no secret values): `GOOGLE_CLOUD_PROJECT`,
  `GOOGLE_CLOUD_LOCATION`, one key source (`GEMINI_RUN_KEY_COMMAND`, a command writing the JSON key to
  `{out}`, or `GEMINI_RUN_KEY_FILE`), `GEMINI_RUN_MODEL_PRO`, `GEMINI_RUN_MODEL_FLASH`.
- Per run with a key command: the key goes into a private temp dir (mode 700/600), the CLI runs with
  `GOOGLE_GENAI_USE_VERTEXAI=true`, and the temp dir is deleted afterwards, also on error or timeout.
- The CLI gets a **minimal environment** (PATH, HOME, LANG, the Vertex variables): no API keys or tokens
  from the calling shell reach the agent or its tools.
- Own config home `~/.local/state/gemini-run/home` (`GEMINI_CLI_HOME`) with
  `privacy.usageStatisticsEnabled=false`, `telemetry.enabled=false`, auth `vertex-ai`.
- Modes map to the CLI's `--approval-mode`: readonly -> `plan`, default -> `auto_edit` (file edits only;
  shell commands are not auto-approved), `--yolo` -> `yolo`. Always `--skip-trust` and headless `-p`.
- Logs one line per run to `~/.local/state/gemini-run/runs.log` (time, workspace, model, mode, exit,
  seconds); never the task text.
- Tests: `python3 -m unittest discover -s tests` (offline: fake
  `gemini` and key command; check argv, minimal env, key removal, deny list, timeout).

## Why Gemini CLI and not Antigravity CLI

Since June 2026 Google recommends Antigravity CLI (`agy`) for free / Google AI plan accounts and
for Gemini 4+, and says Gemini CLI is maintained for Code Assist and "legacy paid API / Vertex
keys", not tuned for Gemini 4. Gemini CLI was chosen because it is the documented path for an
unattended **service account on Vertex AI**, billed to the Cloud project. `agy` has a
headless `-p` mode but relies on a saved interactive sign-in and its billing against the Cloud
credits was not confirmed. The engine sits behind `GEMINI_RUN_GEMINI_CMD`, so swapping it later only
touches the argument mapping.

## This installation

If a `LOCAL.md` exists next to this file (untracked), it holds this machine's account, billing and
key-source details: read it before the first run.

## Authentication setup (the user's steps, then the agent finishes)

1. Google Cloud console, with the account that owns the billing: pick (or create) a project and note its **project ID**; enable the **Vertex AI API**.
2. IAM > Service accounts: create `gemini-run`, role **Vertex AI User** only.
3. Keys > Add key > JSON. Store the key in a secret manager (or as a mode-600 file outside any
   repository), then delete the download. (If an organization policy blocks key
   creation, say so; the alternative is ADC.)
4. The agent then: sets `GOOGLE_CLOUD_PROJECT` and the key source, runs `gemini-run ping` and
   `gemini-run models`, fills the two model ids, and checks the billing report.
