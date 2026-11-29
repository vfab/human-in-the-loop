---
title: Local Development Guide
description: Set up, configure, run, and troubleshoot the HITL dashboard locally
---

## Quick Start

1. Create a virtual environment and install the project dependencies:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and set the Azure OpenAI endpoint and deployment
   name. For Azure CLI authentication, run `az login`. See
   [Configuration](#configuration) for the supported variables.
3. In VS Code, select **HITL Dashboard** in **Run and Debug** and press **F5**
   to debug or **Ctrl+F5** to run without debugging.
4. Open <http://127.0.0.1:8000/>. Press **Shift+F5** to stop the server.

The VS Code launch configuration uses `.venv\Scripts\python.exe`, starts Uvicorn
with reload enabled, and opens the integrated browser after the server is ready.
The Microsoft Python and Python Debugger extensions are required.

To run without VS Code:

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

## Configuration

Use `.env.example` as the template for a root-level `.env` file. The application
requires `AZURE_OPENAI_ENDPOINT` and either `AZURE_OPENAI_CHAT_DEPLOYMENT_NAME`
or `AZURE_OPENAI_CHAT_MODEL`.

* `AZURE_OPENAI_API_KEY`: optional for local use; if omitted, workflows use
  `AzureCliCredential` and require `az login`
* `APP_ENV`: optional application mode. Set to `production` in deployed
  environments to disable `/debug/config`; local development defaults to
  development behavior.
* `AZURE_OPENAI_API_VERSION`: optional; the application default is
  `2024-10-21`
* `MODEL_MAX_RETRIES`: optional retry count for transient model call failures;
  default `2`.
* `MODEL_TIMEOUT_SECONDS`: optional per-call timeout; default `60`.
* `MODEL_MAX_CONCURRENT_CALLS`: optional shared model-call concurrency limit;
  default `4`.
* `MODEL_MAX_TOKENS`: optional maximum generated tokens per agent response;
  default `2048`.
* `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, and `EMAIL_RECIPIENT`:
  optional settings for the email workflow and dashboard notifications; the
  default SMTP host is `smtp.gmail.com` and port is `465`. If
  `EMAIL_RECIPIENT` is unset, the SMTP user is used as the recipient.

The `.env.example` file may explicitly set an API version; that value overrides
the application default. Keep `.env` out of source control and never commit
credentials. Container authentication and the current managed-identity
limitation are documented in [CONTAINER_AUTH.md](CONTAINER_AUTH.md).

## Run and Test Workflows

The dashboard provides these workflows:

| Workflow ID | Purpose |
| --- | --- |
| `concurrent` | Analyze a topic from multiple perspectives |
| `group_chat` | Facilitate a team discussion |
| `sequential` | Review a document through a sequence of agents |
| `approval` | Demonstrate an approval-enabled email workflow |
| `game` | Play an interactive guessing game |
| `handoff` | Route a support conversation between agents |
| `magentic` | Coordinate specialist agents on an analysis task |

The dashboard API includes `GET /workflows`, `GET /health`, and `GET /docs`.
Workflow updates are streamed over WebSockets.

Select **Email me when my input or approval is needed** before starting a
Sequential, Concurrent, or Group Chat workflow to receive an email for each human
interaction. Email notifications require an SMTP account and recipient. They
include the workflow output so far, the review prompt, and associated context
such as topics, messages, and drafts. Output timestamps and the temporary
working indicator are not included. Select this option only when sending that
content to the configured recipient is appropriate. The dashboard reports
whether the mail server accepted the notification; this does not guarantee
delivery. Notifications are unavailable for Handoff, Magentic, and Guessing
Game. The approval workflow also supports notifications through the API.
Respond in the dashboard, not by email. Keep the page open: requests time out
after five minutes, and closing or refreshing the page cancels the interaction.
The approval workflow can also send its generated email after approval,
regardless of the notification checkbox.

Run the test suite from the activated project environment:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Live Azure workflow tests are opt-in. Set
`RUN_LIVE_WORKFLOW_TESTS=1` before running pytest only when valid Azure OpenAI
configuration is available and a live provider call is intended.

To run the live workflow smoke suites through the repository script:

```powershell
.\scripts\Invoke-LiveWorkflowSmoke.ps1
```

The script does not send email by default. To perform one SMTP connectivity
test, pass `-SendSmtpTest`; the script requires the exact `SEND` confirmation
before calling SMTP.

Server acceptance of an SMTP message confirms that the mail server accepted
the request. It does not confirm delivery to the recipient mailbox. For
delivery verification, confirm the test subject in the recipient mailbox and
check spam or quarantine folders without storing message bodies or secrets in
test artifacts.

The `/health` endpoint reports privacy-safe operational aggregates: run starts,
completed/error/cancelled/disconnected counts, human intervention count,
active runs, and average terminal duration. It does not return prompts,
workflow output, recipients, or credentials.

Live smoke baselines are appended as JSONL records to
`test-artifacts/live-workflow-baseline.jsonl` by local runs. The script records
counts, elapsed time, commit, source, outcome, and SMTP state only. JUnit XML
is transient and is not retained in the baseline record.

The live smoke recorder compares each run with up to five prior records from
the same source (`local` or `ci`). It reports duration and failure-rate
regression trends and fails the smoke gate when duration exceeds the prior
passed-run median by more than 20 percent or the failure rate increases by more
than 10 percentage points. Thresholds can be changed with
`--max-duration-increase-percent`,
`--max-failure-rate-increase-percent`, and `--trend-history-limit`.

GitHub Actions also provides a weekly live smoke schedule at 06:00 UTC on
Sunday. It requires the Azure OpenAI secrets and can be started manually.
The workflow never sends SMTP email and retains only the privacy-safe CI trend
history in a GitHub Actions cache and upload artifact.

The test suite requires `pytest` and `pytest-asyncio`, which are not included in
the runtime dependencies in `requirements.txt`. Install them in the virtual
environment if needed.

Compile the top-level Python modules if you only need a syntax check:

```powershell
.\.venv\Scripts\python.exe -m py_compile main.py app_server.py diagnostic.py
```

## Troubleshooting

### A Python dependency is missing

Confirm VS Code selected the project virtual environment, then install
dependencies with `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`.

### Port 8000 is already in use

Stop the other server or change the port in `.vscode/launch.json`.

### Workflow execution fails

Check `AZURE_OPENAI_ENDPOINT` and the deployment name in `.env`. For Azure CLI
authentication, run `az login` and confirm the signed-in identity can access
the Azure OpenAI resource. Inspect the integrated terminal for the application
error.

### WebSocket connection fails

Confirm the server is running and open <http://127.0.0.1:8000/health>. Check the
browser console and the integrated terminal for connection or server errors.
