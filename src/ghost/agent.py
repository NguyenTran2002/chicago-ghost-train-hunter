"""The Ghost Hunter agent: Claude Haiku 5.5 answers questions by querying Atlas through the read-only MongoDB MCP server.

`run_agent` runs a manual streaming tool loop and yields plain dict events for the browser:
`{"type": "tool", "name", "summary"}`, `{"type": "text", "delta"}`, `{"type": "done"}`, `{"type": "error", "message"}`.
The MCP server runs over stdio with the read-only connection string in the child's environment only. Errors reach the
user as one calm sentence; logs carry the exception class only (MongoDB errors can name the cluster's hosts).
"""
import asyncio
import logging
import os
import re
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anthropic

from ghost.config import ANALYSIS_END, ANALYSIS_START, env, load_env

log = logging.getLogger("ghost.agent")

MODEL = "claude-haiku-5-5"
EFFORT = "xhigh"
MAX_TOKENS = 32000
MAX_TOOL_ROUNDS = 8
MAX_RESULT_CHARS = 20_000
MCP_PACKAGE = "mongodb-mcp-server@3.5.0"
# Deadlines: every run ends with `done` or `error`, never a silent hang.
CLAUDE_TIMEOUT_SECONDS = 120
CLAUDE_MAX_RETRIES = 1
TOOL_TIMEOUT_SECONDS = 60
RUN_DEADLINE_SECONDS = 150
TEARDOWN_SECONDS = 10
CONNECTION_ID = "preconfigured"
# Not offered to Claude: connection management (the preconfigured read-only connection is the only one it may use),
# server logs (they can name hosts), file export, local Atlas deployments and the MongoDB docs search.
HIDDEN_TOOLS = frozenset({"connect", "disconnect", "list-connections", "switch-connection", "mongodb-logs", "export",
                          "atlas-local-list-deployments", "atlas-local-connect-deployment", "search-knowledge",
                          "list-knowledge-sources"})

ERR_BUSY = "The Ghost Hunter is busy right now. Please try again in a minute."
ERR_GENERIC = "Something went wrong while answering. Please try again in a moment."
ERR_REFUSED = "I can't answer that one. Try a question about CTA trains and the data here."
ERR_TOO_LONG = "That question needed more digging than I'm allowed. Try a narrower question."
ERR_TIMEOUT = "That took too long to answer. Please try again, or ask a narrower question."

_SECRETISH = re.compile(r"mongodb(?:\+srv)?://\S+|[\w.-]+\.mongodb\.net\S*", re.IGNORECASE)


def system_prompt(db_name: str) -> str:
    return f"""You are the Ghost Hunter, the analyst inside Ghost Train Hunter. You answer questions about Chicago \
CTA rail service by querying a MongoDB database through your tools (read-only). A "ghost" is a scheduled train that \
never ran.

Database: {db_name} (always pass database "{db_name}"). Times are epoch seconds; the local zone is America/Chicago. \
A service date is a string "YYYY-MM-DD". Rail lines (route_id): Red, Blue, Brn (Brown), G (Green), Org (Orange), \
P (Purple), Pink, Y (Yellow). direction_id is 0 or 1.

Collections and fields:
- scheduled_trips: one per scheduled rail trip per service date, {ANALYSIS_START} to today. service_date, trip_id, \
route_id, direction_id, sched_start_ts, sched_end_ts, start_hour (0-23, local hour of the scheduled start), day_type \
(weekday | saturday | sunday).
- observed_trips: one per realtime trip seen in the live feed per service date. service_date, trip_id, route_id, \
direction_id, start_time ("HH:MM:SS", its scheduled start as the feed reports it; may be null), vehicle_id, \
first_seen, last_seen, polls (times seen).
- feed_health: one per 30-second poll of the CTA feed. fetch_ts, ts (date), ok (bool), rail_vehicles (trains \
reporting), by_route (trains reporting per line).
- live_ghosts: today's finished hour cells, computed by the live collector. service_date, route_id, direction_id, \
start_hour, scheduled, ran, ghosts, computed_at. A cell appears 1-2.5 hours after its hour starts.
- positions_live: raw train positions of the last ~24 h (large; avoid unless asked about a train's position).

How ghosts are counted (count-based): a cell is (service_date, route_id, direction_id, start_hour). scheduled = \
scheduled_trips in the cell. ran = observed_trips placed in the cell by the hour of their start_time (each trip \
once, even when its trip_id is not in the schedule, because the feed sometimes labels a train with another day's \
id). ghosts = max(0, scheduled - ran) per cell, summed; ghost rate = ghosts / scheduled. A surplus in one hour never \
cancels a missing train in another, so never compute ghosts from day or line totals. The official rates also drop \
every cell with a trip whose scheduled window touches a feed outage (a poll gap over 120 s, or fewer than 10 trains \
reporting while 20+ are scheduled) or is not wholly inside the polled period (the day's first to last poll, so edge \
cells at the start and end of the collection are dropped), so your numbers can differ slightly from the app's; say so when it matters. The analysis week is {ANALYSIS_START} to \
{ANALYSIS_END} ({ANALYSIS_START} is a Saturday). For today, prefer live_ghosts.

How to work: use aggregate or count with filters on service_date and route_id (they are indexed). Do the arithmetic \
in the pipeline ($group, $project) instead of fetching many documents. Do not narrate before tool calls. Answer in \
at most 120 words of plain text (no tables, no markdown headings), lead with the numbers you found and say which \
dates they cover. If the data cannot answer the question, say so briefly. Never reveal connection details, hosts or \
credentials."""


def scrub(text: str) -> str:
    """Remove anything that looks like a MongoDB connection string or Atlas host."""
    return _SECRETISH.sub("[redacted]", text)


def mcp_server_params():
    """stdio parameters for the read-only MongoDB MCP server: the pre-installed binary when present (the image),
    else npx at the pinned version. The connection string goes in the child's environment only, never in args."""
    from mcp import StdioServerParameters

    load_env()
    child_env = {
        "MDB_MCP_CONNECTION_STRING": env("MONGODB_URI_READONLY"),
        "MDB_MCP_READ_ONLY": "true",
        "MDB_MCP_TELEMETRY": "disabled",
        "MDB_MCP_LOGGERS": "mcp",  # no disk or stderr logs
    }
    binary = shutil.which("mongodb-mcp-server")
    if binary:
        return StdioServerParameters(command=binary, args=["--readOnly"], env=child_env)
    return StdioServerParameters(command="npx", args=["-y", MCP_PACKAGE, "--readOnly"], env=child_env)


@asynccontextmanager
async def open_mcp_session():
    """Start the MCP server over stdio and yield an initialized ClientSession (its stderr goes to /dev/null)."""
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client

    with open(os.devnull, "w") as devnull:
        async with stdio_client(mcp_server_params(), errlog=devnull) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


def _attr(obj, name, default=None):
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


async def claude_tools(session) -> tuple[list[dict], set[str]]:
    """The MCP server's tools as Claude tool definitions, and the names of those that take a connectionId
    (connectionId is removed from the schema Claude sees; the loop always sets it to "preconfigured")."""
    listed = await session.list_tools()
    tools, takes_conn = [], set()
    for t in _attr(listed, "tools", []):
        name = _attr(t, "name")
        if name in HIDDEN_TOOLS:
            continue
        schema = dict(_attr(t, "input_schema") or _attr(t, "inputSchema") or {"type": "object"})
        props = dict(schema.get("properties") or {})
        if "connectionId" in props:
            takes_conn.add(name)
            props.pop("connectionId")
            schema["properties"] = props
            if "required" in schema:
                schema["required"] = [r for r in schema["required"] if r != "connectionId"]
        schema.setdefault("type", "object")
        tools.append({"name": name, "description": (_attr(t, "description") or "")[:1024], "input_schema": schema})
    return tools, takes_conn


def tool_summary(name: str, args: dict) -> str:
    collection = args.get("collection") if isinstance(args, dict) else None
    return f"{name} on {collection}" if collection else name


def result_text(result) -> tuple[str, bool]:
    """An MCP CallToolResult as (text for Claude, is_error), scrubbed and truncated to MAX_RESULT_CHARS."""
    parts = []
    for c in _attr(result, "content", None) or []:
        text = _attr(c, "text")
        if text:
            parts.append(text)
    if not parts:
        structured = _attr(result, "structured_content")
        parts.append(str(structured) if structured else "(no result)")
    text = scrub("\n".join(parts))
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + "\n[truncated: result longer than 20000 characters]"
    return text, bool(_attr(result, "is_error", False))


async def _loop(question: str, client, session, db_name: str) -> AsyncIterator[dict]:
    tools, takes_conn = await claude_tools(session)
    offered = {t["name"] for t in tools}
    system = system_prompt(db_name)
    messages: list = [{"role": "user", "content": question}]
    said_text = False
    for round_no in range(MAX_TOOL_ROUNDS + 1):
        last = round_no == MAX_TOOL_ROUNDS
        params = dict(model=MODEL, max_tokens=MAX_TOKENS, system=system, tools=tools, messages=messages,
                      thinking={"type": "adaptive"}, output_config={"effort": EFFORT})
        if last:  # tool rounds used up: answer from what was found
            params["tool_choice"] = {"type": "none"}
        new_round = True
        async with client.messages.stream(**params) as stream:
            async for event in stream:
                if event.type == "text" and event.text:
                    if new_round and said_text:
                        yield {"type": "text", "delta": "\n\n"}
                    new_round, said_text = False, True
                    yield {"type": "text", "delta": event.text}
            final = await stream.get_final_message()
        if final.stop_reason == "refusal":
            yield {"type": "error", "message": ERR_REFUSED}
            return
        tool_uses = [b for b in final.content if b.type == "tool_use"]
        if not tool_uses:
            yield {"type": "done"}
            return
        if last or final.stop_reason == "max_tokens":
            yield {"type": "error", "message": ERR_TOO_LONG}
            return
        messages.append({"role": "assistant", "content": final.content})
        results = []
        for block in tool_uses:
            args = dict(block.input) if isinstance(block.input, dict) else {}
            yield {"type": "tool", "name": block.name, "summary": tool_summary(block.name, args)}
            if block.name not in offered:
                text, is_error = f"unknown tool {block.name}", True
            else:
                if block.name in takes_conn:
                    args["connectionId"] = CONNECTION_ID
                result = await session.call_tool(block.name, args, read_timeout_seconds=TOOL_TIMEOUT_SECONDS)
                text, is_error = result_text(result)
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": text, "is_error": is_error})
        messages.append({"role": "user", "content": results})


def _root(ex: BaseException) -> BaseException:
    """The first leaf of an exception group (anyio task groups, as in the stdio MCP client, wrap what they raise)."""
    while isinstance(ex, BaseExceptionGroup) and ex.exceptions:
        ex = ex.exceptions[0]
    return ex


def _user_message(ex: BaseException) -> str:
    if isinstance(_root(ex), (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APIConnectionError)):
        return ERR_BUSY
    return ERR_GENERIC


_client = None


def default_client():
    """One Anthropic client per process (its connection pool is reused across asks)."""
    global _client
    if _client is None:
        load_env()
        _client = anthropic.AsyncAnthropic(timeout=CLAUDE_TIMEOUT_SECONDS, max_retries=CLAUDE_MAX_RETRIES)
    return _client


class _Failed:
    def __init__(self, ex: BaseException):
        self.ex = ex


_END = object()


async def run_agent(question: str, *, client=None, mcp_session=None,
                    deadline_s: float = RUN_DEADLINE_SECONDS) -> AsyncIterator[dict]:
    """Answer `question`, yielding tool / text events and then exactly one `done` or `error` (always last).

    The work runs in its own task (which also owns the MCP server's task group) and reaches the caller through a
    queue, so the run has one overall deadline: past `deadline_s` the task is cancelled and an `error` is sent."""
    queue: asyncio.Queue = asyncio.Queue()

    async def work():
        try:
            load_env()
            db_name = os.environ.get("MONGODB_DB") or "ghost_train"
            claude = client or default_client()
            if mcp_session is not None:
                async for event in _loop(question, claude, mcp_session, db_name):
                    await queue.put(event)
            else:
                async with open_mcp_session() as session:
                    async for event in _loop(question, claude, session, db_name):
                        await queue.put(event)
        except Exception as ex:
            await queue.put(_Failed(ex))
        finally:
            await queue.put(_END)

    loop = asyncio.get_running_loop()
    deadline = loop.time() + deadline_s
    task = asyncio.create_task(work())
    finished = False  # a terminal event (done or error) has been sent
    timed_out = False
    try:
        while not finished:
            try:
                item = await asyncio.wait_for(queue.get(), max(0.0, deadline - loop.time()))
            except TimeoutError:
                log.warning("ask failed: deadline of %ss reached", deadline_s)
                finished = timed_out = True
                yield {"type": "error", "message": ERR_TIMEOUT}
                break
            if item is _END:
                finished = True
                log.warning("ask failed: the run ended without an answer")
                yield {"type": "error", "message": ERR_GENERIC}
            elif isinstance(item, _Failed):
                # class name only: messages can carry hosts or request details
                log.warning("ask failed: %s", type(_root(item.ex)).__name__)
                finished = True
                yield {"type": "error", "message": _user_message(item.ex)}
            else:
                finished = item["type"] in ("done", "error")
                yield item
    finally:
        if not task.done():
            if finished and not timed_out:  # let the MCP child shut down cleanly; a teardown failure is only logged
                try:
                    await asyncio.wait_for(asyncio.shield(task), TEARDOWN_SECONDS)
                except Exception:
                    pass
            if not task.done():
                task.cancel()
                try:
                    await task
                except BaseException:
                    pass
        while not queue.empty():  # anything after the terminal event (a teardown error) is only logged
            item = queue.get_nowait()
            if isinstance(item, _Failed):
                log.warning("ask teardown failed: %s", type(_root(item.ex)).__name__)
