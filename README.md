# gemini-delegate

**Hand one coding task to a Gemini agent, from a script or from another coding agent, and
pay for it with your Google Cloud project (Vertex AI) instead of a personal API key.**

```sh
gemini-run run --workspace ./my-repo "add input validation to parse_config() and a unit test for it"
```

`gemini-delegate` provides `gemini-run`, a small, dependency-free Python wrapper around Google's
[Gemini CLI](https://github.com/google-gemini/gemini-cli) in headless mode. It was written to let
agents such as Claude Code or Codex delegate a self-contained task to Gemini (a second opinion, a
batch of mechanical edits, a review) the same way they can delegate to other models, while keeping
credentials and private folders away from the delegated agent.

---

## Contents

- [Why a wrapper](#why-a-wrapper)
- [How a run works](#how-a-run-works)
- [Requirements](#requirements)
- [Installation](#installation)
- [Google Cloud setup](#google-cloud-setup)
- [Configuration](#configuration)
- [Usage](#usage)
- [Modes: what the agent is allowed to do](#modes-what-the-agent-is-allowed-to-do)
- [Models](#models)
- [Workspace deny list](#workspace-deny-list)
- [Exit codes](#exit-codes)
- [Files it creates](#files-it-creates)
- [Security model and limits](#security-model-and-limits)
- [Using it from a coding agent](#using-it-from-a-coding-agent)
- [Troubleshooting](#troubleshooting)
- [Tests](#tests)
- [Design notes](#design-notes)

---

## Why a wrapper

Calling `gemini -p "..."` directly works, but in an automated setting it has sharp edges:

| Plain `gemini -p` | `gemini-run` |
|---|---|
| The agent inherits **your whole shell environment**: every API key and token exported there is visible to it and to any command it runs. | The agent gets a **minimal environment**: `PATH`, `HOME`, locale and the Vertex AI variables only. |
| Credentials are a long-lived key file on disk or an interactive login. | The service-account key can come from **any secret manager's CLI for each run**: it is written to a private temp folder and **deleted afterwards**, also on error or timeout. |
| Usage statistics are sent to Google by default (`privacy.usageStatisticsEnabled: true`). | A **private config home** with usage statistics and telemetry **off**, separate from your interactive Gemini CLI setup. |
| Nothing stops a run in your home folder or in a folder holding private documents. | A **workspace deny list** refuses `$HOME`, `/`, secret folders and any path you list. |
| You pick approval flags by hand each time. | Three named **modes**: read-only, edit files (default), or full auto-approve. |
| No record of what ran. | A **run log** (time, folder, model, mode, exit code, duration), without the task text. |

## How a run works

```
gemini-run run --workspace ./repo "task"
  1. read ~/.config/gemini-run/env                       (project, location, key source, model ids)
  2. resolve ./repo, refuse it if it is $HOME, / or under the deny list
  3. make a private temp dir (mode 700)
  4. run GEMINI_RUN_KEY_COMMAND with {out}=<tmp>/sa.json  (key file, mode 600)
     (or use GEMINI_RUN_KEY_FILE in place, if it is mode 600)
  5. run gemini -p "task" --approval-mode <mode> --skip-trust -o text|json [-m <model>] [-w <name>]
       cwd  = ./repo
       env  = PATH HOME LANG TERM=dumb NO_COLOR
              GEMINI_CLI_HOME=~/.local/state/gemini-run/home   (private config, telemetry off)
              GOOGLE_GENAI_USE_VERTEXAI=true
              GOOGLE_CLOUD_PROJECT / GOOGLE_CLOUD_LOCATION
              GOOGLE_APPLICATION_CREDENTIALS=<tmp>/sa.json
       stdin closed, own process group, killed after --timeout
  6. delete the temp dir, append one line to the run log, exit with Gemini CLI's exit code
```

The agent's answer is printed to stdout exactly as Gemini CLI prints it (text, or JSON with `--json`).

## Requirements

- **Linux or macOS** with **Python 3.8+** (standard library only).
- **Gemini CLI**: `npm install -g @google/gemini-cli` (Node.js 20+). Developed and tested with 0.74.1.
- A way to hand over the service-account key: either a **secret manager with a CLI** that can write
  one secret to a file (most can), or a **key file** on disk readable only by you.
- A **Google Cloud project** with the **Vertex AI API** enabled and a **billing account** attached.
- A **service account** with the **Vertex AI User** role (`roles/aiplatform.user`) and a JSON key.

## Installation

```sh
git clone https://github.com/fperdigon/gemini-delegate.git
cd gemini-delegate
chmod +x gemini-run
ln -s "$PWD/gemini-run" ~/.local/bin/gemini-run     # or anywhere on PATH
npm install -g @google/gemini-cli
gemini-run status
```

To use it as a Claude Code skill, clone it into `~/.claude/skills/` instead: `SKILL.md` is the
skill definition Claude reads.

## Google Cloud setup

1. In the Google Cloud console, pick (or create) a project and note its **project ID**.
2. **APIs & Services > Enable APIs**: enable **Vertex AI API**.
3. **IAM & Admin > Service accounts > Create**: name it `gemini-run`, grant only **Vertex AI User**.
4. Open the service account, **Keys > Add key > Create new key > JSON**. The key file downloads.
5. Store the key in your secret manager and **delete the downloaded copy** (recommended), or keep
   it as a file with `chmod 600` outside any repository.

If your organization enforces `iam.disableServiceAccountKeyCreation` (Google's "secure by default"
for new organizations), step 4 is blocked. Use an API key instead:

**API key (express mode).** Vertex AI accepts API keys bound to a service account. Set
`GEMINI_RUN_AUTH=api-key` and point the key command (or key file) at the API key instead of a JSON
key; `GOOGLE_CLOUD_PROJECT`/`LOCATION` are then not needed. To create one: APIs & Services >
Credentials > Create credentials > API key, restrict it to the **Agent Platform API** (formerly
Vertex AI API) and bind it to the service account. If the org enforces
`iam.managed.disableServiceAccountApiKeyCreation`, set a project-level override of that policy with
the parameter `allowedServices = aiplatform.googleapis.com` (it stays enforced for anything else).
Changing the policy needs the Organization Policy Administrator role at organization level.

**Credits and billing:** usage is billed to the project's billing account as Vertex AI usage.
Promotional credits only cover the services their terms allow: Google's free-trial credit, for
example, does not pay for the Gemini API in AI Studio. Check your billing report after the first
`gemini-run ping` to confirm what pays for Vertex AI Gemini on your account.

## Configuration

`~/.config/gemini-run/env`, plain `KEY=value` lines, no secret values (keep it mode 600 anyway):

```sh
GOOGLE_CLOUD_PROJECT=my-project-id
GOOGLE_CLOUD_LOCATION=global            # or a region such as us-central1
# Key source: exactly one of the two lines below
GEMINI_RUN_KEY_COMMAND=my-secrets-cli get "gemini-run key" --output {out}
# GEMINI_RUN_KEY_FILE=~/.secrets/gemini-run-sa.json
GEMINI_RUN_MODEL_PRO=                   # model id used by --model pro
GEMINI_RUN_MODEL_FLASH=                 # model id used by --model flash (the default tier)
```

| Key | Required | Meaning |
|---|---|---|
| `GEMINI_RUN_AUTH` | no | `service-account` (default, JSON key) or `api-key` (see below). |
| `GOOGLE_CLOUD_PROJECT` | service-account | Project with the Vertex AI API enabled. |
| `GOOGLE_CLOUD_LOCATION` | service-account | Vertex AI location. `global` works for current Gemini models; use a region if you need data residency. |
| `GEMINI_RUN_KEY_COMMAND` | one of | Command that writes the JSON key to `{out}`. Split like a shell command line (quotes allowed) but run **without** a shell; `{out}` is replaced by a file in a private temp folder, deleted after the run. Its stdout is discarded. |
| `GEMINI_RUN_KEY_FILE` | one of | Path to an existing JSON key file. Refused if group or others can read it. Used in place, never deleted. |
| `GEMINI_RUN_MODEL_PRO` | no | Model for `--model pro`. Fill it from `gemini-run models`. |
| `GEMINI_RUN_MODEL_FLASH` | no | Model for `--model flash`. Empty means Gemini CLI's own default. |

Optional: `~/.config/gemini-run/deny-paths`, one folder per line (`~` allowed, `#` comments), see
[Workspace deny list](#workspace-deny-list).

Check it with `gemini-run status`: it prints every setting (never secret values) and ends with
`READY` or `NOT READY: <what is missing>`.

## Usage

```sh
gemini-run status                     # configuration and readiness
gemini-run ping [--model pro]         # one tiny read-only request: proves auth, model and billing
gemini-run models                     # models Gemini CLI can use with this configuration
gemini-run run [options] "<task>"     # delegate one task
gemini-run run [options] -            # read the task from stdin
```

`run` options:

| Option | Default | Effect |
|---|---|---|
| `--workspace DIR` | current directory | Folder the agent works in. Everything in it may be read and sent to Google. |
| `--model pro\|flash\|ID` | `flash` | `pro`/`flash` map to the configured ids; anything else is passed through as a model id. |
| `--readonly` | off | Plan mode: the agent reads and answers, no edits, no commands. |
| `--yolo` | off | Auto-approve shell commands as well as edits (see [Modes](#modes-what-the-agent-is-allowed-to-do)). |
| `--worktree [NAME]` | off | Let Gemini CLI create a new git worktree for the run, so the main checkout stays clean. |
| `--timeout SECONDS` | `1800` | Kill the run (whole process group) after this time; exit code 124. |
| `--json` | off | Print Gemini CLI's JSON output (answer plus token and tool statistics) instead of text. |

Examples:

```sh
# Ask a question about a codebase without changing anything
gemini-run run --workspace ~/src/api --readonly "Where is the retry logic for outgoing HTTP calls, and is it bounded?"

# A mechanical change, on the bigger model, in a separate worktree
gemini-run run --workspace ~/src/api --model pro --worktree rename-client \
  "Rename HttpClient to ApiClient across the package and update imports and tests."

# A long task from a file, machine-readable output
gemini-run run --workspace ~/src/api --json - < task.md > result.json
jq -r '.response' result.json

# Review what it changed before keeping it
git -C ~/src/api diff
```

## Modes: what the agent is allowed to do

| Mode | Flag | Gemini CLI setting | Files | Shell commands |
|---|---|---|---|---|
| Read-only | `--readonly` | `--approval-mode plan` | read | no |
| Edit (default) | none | `--approval-mode auto_edit` | read and write | not auto-approved |
| Full auto | `--yolo` | `--approval-mode yolo` | read and write | **auto-approved** |

In headless mode nobody is there to approve an action, so in the default mode shell commands the
agent asks to run are not executed. Use `--yolo` only when the task needs commands (running tests, a
build) and only in a folder you are prepared to have changed; prefer it together with `--worktree`.

## Models

`gemini-run` has no built-in model list: model ids change too often. Run `gemini-run models`, pick
one id for each tier and write them to `GEMINI_RUN_MODEL_PRO` / `GEMINI_RUN_MODEL_FLASH`. An explicit
id always works: `--model <id>`.

## Workspace deny list

A run is refused (exit 3) when the resolved workspace is `$HOME`, `/`, or inside any of:

- built in: `~/.config`, `~/.ssh`, `~/.claude`, `~/.gnupg`, `~/.kube`, `~/.aws`, `~/.docker`, `~/.password-store`;
- every path in `~/.config/gemini-run/deny-paths`.

Put there the folders that hold documents you must not send to a third-party model: client files,
personal data, exports, notes. Symlinks are resolved before the check. The list is a safety net
against mistakes, not a sandbox: see the next sections.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success. |
| 1 | Bad input (workspace is not a directory, empty task) or a Gemini CLI error. |
| 2 | Not configured: a required key is missing in the env file. |
| 3 | Workspace refused (home, `/`, or deny list). |
| 4 | The key could not be obtained (key command failed or wrote nothing, key file missing or too open). |
| 124 | Timed out. |
| other | Gemini CLI's own exit code. |

## Files it creates

| Path | Content |
|---|---|
| `~/.config/gemini-run/env` | Your configuration (you create it). |
| `~/.config/gemini-run/deny-paths` | Your deny list (optional). |
| `~/.local/state/gemini-run/home/.gemini/settings.json` | Private Gemini CLI settings: usage statistics off, telemetry off, auth `vertex-ai`. Rewritten if changed. |
| `~/.local/state/gemini-run/home/.gemini/…` | Gemini CLI's own state for these runs (sessions, caches). |
| `~/.local/state/gemini-run/runs.log` | One JSON line per run: time, workspace, model, mode, exit code, seconds. No task text. |
| `$TMPDIR/gemini-run-*/sa.json` | The key, only during a run. |

Override the two base folders with `GEMINI_RUN_CONFIG_DIR` and `GEMINI_RUN_STATE_DIR`.

## Security model and limits

What it protects against:

- **Credential leakage to the agent.** Keys exported in the calling shell are not passed on; the only
  credential the agent's process holds is the Vertex AI service-account key, scoped to Vertex AI.
- **A key left on disk.** It exists only in a mode-700 temp folder for the length of one run.
- **Running in the wrong folder by accident.** Home, root, secret folders and your deny list are refused.
- **Usage statistics** from these runs going to Google.

What it does not do:

- **It is not a sandbox.** In edit and full-auto modes the agent can change any file it can reach
  with your user's permissions, and in full-auto mode it can run commands. Gemini CLI's own sandbox
  (`--sandbox`, which needs Docker or Podman) is not used.
- **The workspace content goes to Google.** Whatever the agent reads is sent to Vertex AI as prompt
  context. Only delegate work on code you are allowed to share with Google Cloud under your
  organization's rules and the applicable privacy law.
- **The task text goes to Google** too. Do not paste secrets or personal data into it.
- The service-account key is readable by the agent process while it runs (it has to be).

## Using it from a coding agent

`SKILL.md` is a [Claude Code skill](https://docs.anthropic.com/en/docs/claude-code) describing when
and how to delegate. The same rules apply to any orchestrating agent:

1. Delegate self-contained **code** tasks with a clear definition of done.
2. Say which model and mode were used.
3. Run long tasks in the background and wait for the exit, rather than polling.
4. Treat the result like any delegated work: read the diff and run the tests yourself before keeping it.

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `NOT READY: GOOGLE_CLOUD_PROJECT` | Fill the env file; `gemini-run status` lists what is missing. |
| Exit 4, `the key command did not write the key` | Your secret manager is locked or the item name is wrong; run the command by hand with a test path for `{out}`. |
| Exit 4, `readable by other users` | `chmod 600` the key file. |
| `The file at …/sa.json does not exist` | The secret reference returned nothing; same fix as above. |
| `PERMISSION_DENIED` / 403 | The Vertex AI API is not enabled in that project, or the service account lacks Vertex AI User. |
| Model not found / 404 | The id is not available in `GOOGLE_CLOUD_LOCATION`; run `gemini-run models` or try `global`. |
| Exit 124 | The task took longer than `--timeout`; raise it or split the task. |
| Exit 3 | The workspace is home, `/` or on the deny list; point `--workspace` at the project folder. |

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The tests are offline: a fake `gemini` executable (`GEMINI_RUN_GEMINI_CMD`), a fake key command
and temporary config and state folders. They check the arguments passed to
Gemini CLI, the minimal environment (a variable from the calling shell must not reach the agent),
key file permissions and removal, the private settings, the deny list, both key sources, the key-command failure path, invalid configurations
and the timeout.

## Design notes

**Why Gemini CLI and not Antigravity CLI.** Since June 2026 Google points free and Google AI plan
users, and Gemini 4+ users, to Antigravity CLI (`agy`), and maintains Gemini CLI for Code Assist
organizations and paid API / Vertex AI keys. Gemini CLI remains the documented way to run unattended
with a **service account on Vertex AI**, billed to a Cloud project, which is what this tool is for.
`agy` has a headless mode but relies on an interactive sign-in. The engine is behind
`GEMINI_RUN_GEMINI_CMD` and one argument-mapping function, so switching later is a small change.

**Why a key command and a temp file.** Gemini CLI reads Vertex AI credentials from a file named by
`GOOGLE_APPLICATION_CREDENTIALS`. Fetching the key per run from a secret manager keeps a permanent
copy off the disk and lets the key be rotated in one place, and leaving the manager to a configured
command keeps the tool independent of any one product.

**Why no task text in the log.** Tasks can quote code or context you would not want in a plain-text
log; the log records only enough to audit usage and cost.

---

## About the author

Created by Francisco Perdigon Romero (https://github.com/fperdigon), founder of Core AI (https://core-ai.net), a company specializing in privacy-focused enterprise AI solutions.
