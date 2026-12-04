# Agent-free scheduled PM2.5 updates

The runner is an ordinary Python process. It makes HTTP requests, supplies fresh
weather, asks the hosted frozen TCN to infer, and verifies saved outputs. It has
no LLM/API dependency and does not train or republish the website.

## Schedule and temporal contract

- Measurements: hourly at minute15 UTC, except07UTC when the forecast job runs.
- Forecast preparation:07:15UTC. Collect inputs and prepare the08UTC reference;
  outputs remain hidden until08UTC and cover09UTC through08UTC next day.
- No new preissue requests after07:55UTC. The hosted backend independently
  refuses source receipts or completed processing at/after08UTC. A delayed or
  failed job stays explicit; it never becomes a backdated daily forecast.
- Preserve the two paused legacy agent tasks. They are not dependencies.

The preissue policy uses only information captured before08UTC. The final history
hour can therefore be missing; original masks/readiness gates remain in force.
Live weather remains source-shifted. Successful scheduled execution is not proof
of forecast skill or exact scheduler delivery time.

## Hosting requirement and activation state

The current Sites tool surface exposes agent tasks, not ordinary cron triggers.
The local session is not an always-on server. This repository therefore contains
a standard GitHub Actions workflow at `.github/workflows/pm25-update.yml`.
**A workflow file on this local disk is not an enabled cloud schedule.** Activation
requires a connected GitHub account, a repository default branch containing the
runner/workflow, enabled Actions and the updater secret. Until those are verified,
the agent-free schedule must not be reported as operational.

On2026-12-04 the owner pushed main and configured the updater secret. GitHub
reports the public workflow active; manual run47385565660 succeeded. Site
readback confirmed one recent Cottbus observation and one new rolling forecast.
The first unattended hourly and preissue runs remain unverified. See
[activation evidence](github_actions_activation_20261204.json).

## Free-only GitHub configuration

User authorization is conditional on no additional GitHub Actions charge. Use a
**public repository**, with the standard
`ubuntu-latest` runner. The job-level guard accepts only the literal boolean
`repository.private == false` (serialized via toJSON); private, unknown and
malformed visibility flags skip the job before a runner is allocated. Do not
remove this guard, switch to larger/custom runners or create a private runner
repository as a fallback.

There are no artifact uploads, Actions caches, packages, LFS or paid actions.
Execution counts appear in the normal run log and job summary; temporary files
disappear with the runner. Standard public-runner compute is free under the
current GitHub rules. Logs and job summaries do not consume artifact storage:
https://docs.github.com/en/billing/concepts/product-billing/github-actions
This covers this workflow's GitHub usage, not unrelated account spending or
changes to existing website/data-provider plans and limits.

GitHub documents that scheduled jobs may be delayed or dropped during load and
that public-repository schedules can be disabled after60days without activity:
https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule
The strict input cutoff is enforced even when that happens. Monitor failed runs
and expired forecasts; no scheduler's registration should be reported as proof
of successful execution. Activation must verify public visibility, the standard
runner and a successful manually dispatched smoke run before relying on cron.

## Repository source

The owner selected the full tracked project repository:
https://github.com/balazsvigh/pm25_forecasting . Its existing main branch contains
the workflow. Bulk arrays, checkpoints and credentials remain ignored.

For a separate runner-only deployment, the optional source exporter is available:

```bash
python3 operational/export_scheduler.py --output /tmp/pm25-scheduler-source
```

The export contains the workflow, two standard-library scripts, isolated tests,
this guide and a provenance manifest. It contains no credentials or model weights;
inference remains on the existing Site.

Push the selected project (or optional export) to its public default branch. Configure repository
Actions secret **PM25_UPDATE_KEY** using the same native secret as the Site, via
the owner's authorized secret-management process. Do not commit or log it. No
PM25_SITE_SERVICE_TOKEN, OpenAI key or short-lived authoring credential is needed.
See https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets

Dispatch `smoke` with station `DEBB044` first and inspect the run log/job summary and
the saved Site run. This deliberately uses rolling mode for a manual test; it is
not a retrospective08UTC forecast. Then verify scheduled `measurements` and the
first real `preissue` execution. Schedules use UTC, including across daylight saving.

## Run on any ordinary Linux runner

Supply PM25_UPDATE_KEY through its secret environment, then:

```bash
python3 operational/scheduled_update.py --task measurements
python3 operational/scheduled_update.py --task preissue  # only07:00–07:55UTC
python3 operational/scheduled_update.py --task smoke --station DEBB044
```

An existing always-on cron/systemd runner can invoke `--task auto` hourly; at07UTC
it prepares forecasts, otherwise it collects measurements. Installing a timer on
a laptop/container does not guarantee updates while that machine is off, and no
local background daemon is presented as an always-on cloud scheduler.

The runner limits concurrency to3, guards against process overlap, saves unique
reports and fails on timeout, no useful outputs, closed windows or request errors.
Unavailable feeds and withheld forecasts remain distinct from request failures.
The child updater retains partial reports on processing exceptions. Retries reuse
immutable station/reference runs and update actual map-index coverage.

Local reports live under ignored `operational/runner_logs/` or a supplied
--output-dir. GitHub publishes only the ordinary log/job summary, with no
artifact storage. Do not put credentials in logs or source. Forecast inputs and
outputs remain archived by the existing Site. A plan is not execution evidence.
