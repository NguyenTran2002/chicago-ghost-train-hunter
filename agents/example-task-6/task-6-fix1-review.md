1. ADDRESSED. agent.py:213 call_tool(..., read_timeout_seconds=TOOL_TIMEOUT_SECONDS=60) (installed mcp signature takes float, OK); :240 AsyncAnthropic(timeout=120, max_retries=1), created once (:232-241); overall deadline 150 s via queue + wait_for (:278-290) ending in ERR_TIMEOUT. Test test_run_deadline_gives_error.
2. ADDRESSED. _root() unwraps BaseExceptionGroup (:219-223) and _user_message uses it (:227). Test test_anthropic_error_inside_mcp_task_group_is_unwrapped (real anyio task group) gives ERR_BUSY.
3. ADDRESSED. `finished` flag (:280-302); items after the terminal event are only logged (:316-319). Test test_no_error_after_done.
4. ADDRESSED. tests/test_agent.py:124-136 (APIConnectionError -> exactly one error), :151-158 (final round tool_choice none), :161-165 (hanging MCP, deadline_s=0.2 -> error). All 13 tests in test_agent/test_app pass.
5. ADDRESSED. .dockerignore:2-4 use **/.env, **/.env.*, **/*.env.
6. ADDRESSED. agent.py:76-79 states cells not wholly inside the polled period (edge cells) are dropped alongside outages.
7. ADDRESSED. app.py:44-51 validator rejects whitespace-only; tests/test_app.py:46 asserts 422.

New breakage: none Critical/Important. The work task owns the MCP task group (entered and exited in one task), so cancel on deadline is safe; cancelled task is awaited, so no subprocess leak. Shared client is used on uvicorn's single loop, fine.
Deferred minor: a tool timeout (McpError) surfaces as the generic error, not the timeout message; 10 s teardown wait delays generator close after `done`; _root takes only the first leaf of a group.

Round verdict: all addressed
