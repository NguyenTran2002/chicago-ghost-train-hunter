### Task 6: App backend and the agent — Opus

**Files:**
- Create: `src/ghost/agent.py`, `src/ghost/app.py`, `Dockerfile`, `.dockerignore`
- Test: `tests/test_app.py`, `tests/test_agent.py`
- Modify: `pyproject.toml` (fastapi, uvicorn, anthropic, mcp, httpx for tests)

**Interfaces:**
- Consumes: `app/findings.json` (Task 3), Atlas read-only (`MONGODB_URI_READONLY`), `live_ghosts` (Task 5).
- Produces (HTTP, used by Task 7):
  - `GET /api/findings` → `findings.json`
  - `GET /api/live` → `{service_date, now_ts, by_line: [{route_id, scheduled_so_far, observed, candidates}], updated_ts}` (cached 30 s)
  - `GET /api/config` → `{deck_origins: [...], cards: [{id, question}]}` (`DECK_ORIGINS` env, comma-separated; cards fixed in code, 3–4, drawn from the findings)
  - `POST /api/ask` body `{question: str}` header `X-Ask-Token` (env `ASK_TOKEN`) → `text/event-stream` of JSON events `{"type":"tool","name":str,"summary":str}`, `{"type":"text","delta":str}`, `{"type":"done"}`, `{"type":"error","message":str}`; 401 without/with wrong token; 429 above `ASK_CAP_PER_HOUR` (default 30) per instance
  - `/` and assets: the built front end from `app/web/dist`
  - `run_agent(question: str, *, client=None, mcp_session=None) -> AsyncIterator[dict]` in `agent.py`: stdio MCP client to `npx -y mongodb-mcp-server@3.5.0 --readOnly` with `MDB_MCP_CONNECTION_STRING` from `MONGODB_URI_READONLY` in the child env only; tools listed from the server become Claude tools; manual streaming tool loop, `claude-haiku-5-5`, effort `xhigh`, at most 8 tool rounds, tool results truncated to 20 000 chars; every tool call gets `connectionId: "preconfigured"` if the tool takes one; system prompt names the database, the collections and their fields, and the ghost definition (spec §7), and tells it to answer in ≤ 120 words with the numbers it found.
- [ ] **Step 1: Failing tests:** `test_ask_requires_token` (401), `test_ask_rate_cap` (429 after cap), `test_findings_served`, `test_config_lists_origins`, `test_agent_loop_with_fakes` (fake client returns one tool_use then text; fake MCP session returns a result; events are tool → text → done), `test_agent_error_event` (fake MCP raises → one `error` event, no traceback text).
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5:** Local real check (one question, < 1 cent): `uv run uvicorn ghost.app:app` and `curl -N` `/api/ask` with the token; report the event sequence (no secrets).
- [ ] **Step 6:** `Dockerfile`: Python 3.12 slim + Node 20 (for `npx`), pre-install `mongodb-mcp-server@3.5.0`, `uv sync --frozen --no-dev`, copy `app/web/dist` and `app/findings.json`, run uvicorn on `$PORT`. `docker build` succeeds locally (if Docker is available; otherwise Cloud Build in Task 8).
- [ ] **Step 7: Commit** (orchestrator).

---

