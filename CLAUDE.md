# Ghost Train Hunter

A pipeline that streams live CTA train positions, compares them with the published GTFS schedule and
measures "ghost" service (scheduled trains that never run) by line, direction and hour. Final project
for ADSP 32030 (Scalable Data Systems & AI Pipelines), University of Chicago.

**This repository is public.** Everything committed here can be read by anyone.

**Start here:** `ARCHITECTURE.md`, the single source of truth for the design and every decision
(decision log in its last sections). `README.md` is the public face: the problem, the architecture
diagram, the data sources and how to run the pipeline.

## Rules

- **No secrets, ever:** no keys, passwords, tokens, connection strings, account emails, cloud project
  ids or numbers, service-account emails or private hostnames, in code, notebooks, outputs, docs or
  commit messages. Values live in the git-ignored `.env`; `.env.example` holds names only. Scan the
  staged diff before every commit, and check notebook outputs and saved query results too:
  `explain` output, error messages and cloud CLI output often carry hosts and project ids.
- **The CTA key travels in the query string** (`?key=…`). Call the API over HTTPS only, and never
  log or raise a request URL: HTTP client errors (for example `requests` exceptions) include the full
  URL, so catch them and log the endpoint name and status code without the URL.
- **No raw CTA data in the repo.** The README says where the data comes from and how to fetch it.
  The CTA's credit line ("Data provided by Chicago Transit Authority") stays on anything that shows
  the data.
- **Decisions go in the decision log** in `ARCHITECTURE.md`. Changing a locked decision needs a new
  entry that says why.
- **Work directly on `main`.** Pull with `--ff-only` before you start, and push after every commit.
- **Run all Python through `uv run`.**
- **Check cloud and API details against current documentation, not memory.**
- **Free tiers only.** Never upgrade a cloud account to billing or add a payment method. Shut down
  what is no longer needed.
- **Test what a change can affect, nothing more.** Doc and comment edits need no test run.
- **Check the numbers.** Every headline figure is checked against the source, and at least one key
  number is computed two independent ways that must agree.
