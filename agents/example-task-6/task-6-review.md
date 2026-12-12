# Task 6 review: app backend and the agent

**Spec verdict: compliant.** The diff meets the brief and the contract, with two items I could not verify: the Docker
build and the 3.12 runtime. I found no Critical issues. There are two Important robustness gaps (one is contract-level),
listed below.

### Spec Compliance

- ✅ `GET /api/findings` (`src/ghost/app.py`, `findings()`): returns `app/findings.json` byte for byte, or 503 if the
  file is missing.
- ✅ `GET /api/config` (`app.py:35-40`, `deck_origins()`): origins are trimmed and empty entries dropped. There are 4
  cards with ids 1..4.
  - Minor deviation: cards 1 and 4 ask about live data and feed health, so they are not "drawn from the findings". The
    contract allows any card answerable from Atlas, so this is a nit.
- ✅ `GET /api/live` (`app.py:132`, `build_live`, `read_live`): matches the contract field by field.
  - `service_date` is today in America/Chicago. I checked that this matches `collector.py:81`.
  - `updated_ts` is the max of `computed_at`. I checked that `live.py:152` writes `computed_at` as epoch seconds.
  - `feed` comes from the latest `feed_health` doc; `fetch_ts` is indexed (`store.py:124`).
  - `by_line` follows the Red..Y order. `cells` keeps only `ghosts > 0`, newest hour first, at most 12.
  - The body is cached 30 s. If Atlas fails, the response is 503 `{"error":"live data unavailable"}`.
- ✅ `POST /api/ask`:
  - Checks run in the order 401 → 422 → 429.
  - The token is compared with `hmac.compare_digest`. It is also refused when `ASK_TOKEN` is unset.
  - The question must be 1..500 characters. Invalid JSON gives 422.
  - The rolling-hour cap is per instance, and a refused token does not count against it.
  - The response is SSE `data: <json>\n\n`.
- ✅ `run_agent(question, *, client=None, mcp_session=None)` (`agent.py`):
  - Uses stdio MCP: the pinned `npx -y mongodb-mcp-server@3.5.0 --readOnly`, or the binary pre-installed in the image.
  - The connection string goes only into the child's environment. I checked that `mcp/client/stdio.py:129` merges
    `get_default_environment() | server.env`, so PATH survives.
  - Listed tools become Claude tools. `connectionId` is injected as `"preconfigured"` and removed from the schema
    Claude sees.
  - Model `claude-haiku-5-5`, adaptive thinking, `output_config.effort: "xhigh"`.
  - At most 8 tool rounds, then a final round with `tool_choice: none`. Tool results are truncated at 20 000 chars.
  - Extra, and a good one: connection, logs, export and knowledge tools are hidden.
- ✅ System prompt:
  - Field names match the code. I checked them against `store.py` (feed_health, observed_trips), `load_atlas.py:34-44`
    (scheduled_trips), `live.py:75` and `live.py:152` (live_ghosts), and `stream.py:55-74`.
  - The count-based definition is stated faithfully: per-cell `max(0, scheduled − ran)`, never from totals. "Placed by
    the hour of their start_time, each trip once" is the same rule as the first-sighting rule, because
    `observed_trips.start_time` is the first sighting's value (`$setOnInsert`).
  - The 120-word answer limit and "numbers first" are both there.
  - Small omission (`agent.py:68`): the prompt names the outage exclusion but not the rule that a cell touching the
    edge of the polled period is also excluded (`docs/ghost-definition.md`, D10 coverage).
- ✅ Errors are calm one-sentence messages, and logs carry the exception class only. Both the 401 test and the
  error-event test exist and assert real behavior.
- ✅ `.dockerignore` and `.env.example`: the new entries are names only, with no values.
- ✅ Dependencies: anthropic, fastapi, uvicorn and mcp in main; httpx in dev. The MCP field names used (`input_schema`,
  `is_error`, `structured_content`) match the installed mcp 2.3.0 types; I checked `model_fields`.
- ⚠️ **Dockerfile (Step 6) was not built.** It depends on Task 7's `app/web/package-lock.json` and on `npm run build`
  producing `dist`. The orchestrator must run `docker build` once Task 7 lands. On reading it looks correct (see Minor
  notes).
- ⚠️ The local venv is Python 3.14 and the image is 3.12. The suite has never run on 3.12. The lock is universal, so
  the risk is low.
- ⚠️ Step 5 (the paid real check) cannot be verified from the diff. The reported answer, 69/328 = 0.210366, matches
  the stated findings value.

### Strengths

- **The SSE and agent task design is sound.** The agent runs inside one `produce()` task, so the anyio cancel scopes of
  `stdio_client` and `ClientSession` are entered and exited in the same task.
  - `queue.put` on an unbounded queue never suspends, so cancellation always lands inside the generator, where the MCP
    child is cleaned up.
  - When the client disconnects, the `finally` block cancels the task.
- **Defense in depth on writes:** the `--readOnly` flag, `MDB_MCP_READ_ONLY`, the read-only Atlas user, hidden
  connection tools, and an `is_error` result for any tool that was not offered.
- **Leak hygiene:** the URI and host scrub runs before truncation. Logs carry the class name only. `/api/ask` checks the
  token before it reads the body. OpenAPI is off.
- **The tests assert real behavior.** The agent tests pin the event order, the summary, connectionId injection and
  hiding, `connect` not being offered, model, thinking and effort, and truncation. Removing any of these features would
  fail a test, which partly makes up for the missing RED run.
  - `build_live` is a pure function and is tested against the contract's exact shape and the empty state.
- `build_live` and `read_live` are split, so the 503 path is testable without Atlas.

### Issues

**Critical:** none.

**Important**

1. **No deadline on an agent run** (`agent.py:204` `session.call_tool(...)` with no `read_timeout_seconds`;
   `agent.py:220` `AsyncAnthropic()` with the SDK default of a 600 s timeout and 2 retries).
   - What happens: mcp 2.3.0's session read timeout defaults to `None` (`mcp/client/session.py:408`). A slow or hung
     Atlas query, or an MCP child that stalls, keeps the stream open with no event until Cloud Run cuts the request. The
     front end then sees neither `done` nor `error`.
   - Why it matters: review focus 4 requires the stream to end with `error` when the MCP server is down. During a
     recorded demo this shows up as a silent spinner.
   - Fix:
     - pass `read_timeout_seconds=60` to `call_tool`, which raises an exception that the existing `except` turns into
       an error event;
     - construct `AsyncAnthropic(timeout=120, max_retries=1)`;
     - optionally, put an overall `asyncio.timeout(...)` in `_sse.produce` that emits a calm error.
2. **Contract-level, for the orchestrator, not a code defect in this diff: the `?token=` rehearsal path logs the
   token.** The contract has the app read `?token=` from its own URL. That `GET /?token=…` request line is written in
   full to uvicorn's default access log (the Dockerfile CMD keeps access logs on) and to Cloud Run's request log. This
   breaks the "tokens never logged" decision.
   - Fix: change the contract to a fragment, `#token=…`. A fragment is never sent to the server, so neither log sees
     it. Task 7 reads `location.hash`, and the backend needs no change. Adding `--no-access-log` alone does not help,
     because Cloud Run still logs the URL.

**Minor**

1. **The "busy" message never fires in production** (`agent.py:209-210`, `agent.py:225`).
   - An Anthropic error raised inside `open_mcp_session` reaches the handler wrapped in an `ExceptionGroup`:
     `stdio_client` uses an anyio task group, and anyio 4 always wraps. I verified the wrapping with a one-line anyio
     check.
   - So `isinstance(ex, RateLimitError)` fails, and the user gets the generic message instead. It is still calm. The
     tests miss this because they inject `mcp_session`.
   - Fix: unwrap with `ex.exceptions` when `isinstance(ex, BaseExceptionGroup)`.
2. **`error` can follow `done`** (`agent.py:189`, `agent.py:225-228`). `done` is yielded inside
   `async with open_mcp_session()`. If tearing down the MCP child raises, `except Exception` emits an `error` after
   `done`, which breaks "done always last".
   - Fix: track a `finished` flag, and suppress or only log the teardown error once a terminal event has been sent.
3. **An Anthropic error is not tested.** Review focus 4 names "Anthropic error". It takes the same `except` path as the
   MCP failure that is tested, but one test with a fake client raising `anthropic.APIConnectionError` would pin the
   calm message. Together with Minor 1 it would also have caught the ExceptionGroup wrapping. The max-rounds path
   (`tool_choice: none`) is also untested.
4. **The prompt omits the coverage-edge exclusion** (`agent.py:68`; see Spec Compliance).
5. **`.dockerignore` patterns are root-anchored** (`.dockerignore:2-4`). `.env`, `.env.*` and `*.env` match only at the
   context root. An `app/web/.env.local` would enter stage 1, and Vite would inline any `VITE_*` values into `dist`.
   - Fix: use `**/.env` and `**/.env.*`.
6. **A new `AsyncAnthropic()` is created on every ask and never closed** (`agent.py:220`). Its httpx pool is left to
   garbage collection. The 30/h cap keeps this harmless; a module-level client or `async with` would be tidier.
7. **Cards 1 and 4 are about live data, not the findings** (`app.py:36`, `app.py:39`). See Spec Compliance.
8. **Deploy note for Task 8.** Each concurrent ask spawns its own Node MCP child, so Cloud Run memory and concurrency
   should be sized for it. Whitespace-only questions pass validation (trivial).
9. **Dockerfile, read but not built.**
   - Copying the Node binary from bookworm into `python:3.12-slim` works: the newer glibc is compatible, and
     libstdc++/libgcc are present because apt depends on them.
   - The npm and npx symlinks resolve correctly.
   - The editable install gives `REPO_ROOT=/app`, so `app/findings.json` and `app/web/dist` resolve.
   - The non-root user has a HOME directory for the MCP server.
   - Nothing blocks the build on paper; confirm with a real build.

### Assessment

**Task quality: Approved with fixes recommended before Task 8.** The contract, the agent loop, the leak hygiene and the
tests are solid. Fix the missing timeouts (Important 1) before the demo. The `?token=` logging (Important 2) needs a
one-line contract change by the orchestrator and Task 7, not a backend rewrite. The Minor items are cheap polish.
