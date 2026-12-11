"""The agent loop with a fake Claude client and a fake MCP session (no network, no paid call)."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace as NS

import anthropic
import anyio
import httpx2

import ghost.agent as agent_mod
from ghost.agent import (CONNECTION_ID, ERR_BUSY, ERR_TIMEOUT, MAX_RESULT_CHARS, MAX_TOOL_ROUNDS,
                         TOOL_TIMEOUT_SECONDS, run_agent)


class FakeStream:
    def __init__(self, texts, final):
        self._events = [NS(type="text", text=t) for t in texts]
        self._final = final

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for e in self._events:
            yield e

    async def get_final_message(self):
        return self._final


class FakeClient:
    """Returns one scripted (texts, final message) per messages.stream call and records the params."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []
        self.messages = self

    def stream(self, **params):
        self.calls.append(params)
        texts, final = self.turns.pop(0)
        return FakeStream(texts, final)


class FakeMCP:
    def __init__(self, result=None, raises=None, hang=False):
        self.result, self.raises, self.hang, self.calls = result, raises, hang, []

    async def list_tools(self):
        schema = {"type": "object", "properties": {"connectionId": {"type": "string"}, "database": {"type": "string"},
                                                   "collection": {"type": "string"}, "pipeline": {"type": "array"}},
                  "required": ["connectionId", "database", "collection", "pipeline"]}
        return NS(tools=[NS(name="aggregate", description="Run an aggregation", input_schema=schema),
                         NS(name="connect", description="Connect", input_schema={"type": "object"})])

    async def call_tool(self, name, args, read_timeout_seconds=None):
        self.calls.append((name, args, read_timeout_seconds))
        if self.hang:
            await asyncio.sleep(3600)
        if self.raises:
            raise self.raises
        return self.result


def _tool_turn():
    block = NS(type="tool_use", id="tu_1", name="aggregate",
               input={"database": "ghost_train", "collection": "observed_trips", "pipeline": [{"$count": "n"}]})
    return [], NS(stop_reason="tool_use", content=[block])


def _text_turn(text):
    return [text], NS(stop_reason="end_turn", content=[NS(type="text", text=text)])


def _collect(gen):
    async def go():
        return [e async for e in gen]
    return asyncio.run(go())


def test_agent_loop_with_fakes():
    client = FakeClient([_tool_turn(), _text_turn("42 trips ran.")])
    mcp = FakeMCP(result=NS(content=[NS(type="text", text="x" * (MAX_RESULT_CHARS + 500))], is_error=False))
    events = _collect(run_agent("How many trips ran?", client=client, mcp_session=mcp))
    assert [e["type"] for e in events] == ["tool", "text", "done"]
    assert events[0] == {"type": "tool", "name": "aggregate", "summary": "aggregate on observed_trips"}
    assert events[1]["delta"] == "42 trips ran."
    # connectionId is injected by the loop and hidden from Claude; connection tools are not offered
    assert mcp.calls[0][1]["connectionId"] == CONNECTION_ID
    assert mcp.calls[0][2] == TOOL_TIMEOUT_SECONDS
    tools = client.calls[0]["tools"]
    assert [t["name"] for t in tools] == ["aggregate"]
    assert "connectionId" not in tools[0]["input_schema"]["properties"]
    assert "connectionId" not in tools[0]["input_schema"]["required"]
    # the request shape: Haiku 5.5, adaptive thinking, effort xhigh
    first = client.calls[0]
    assert first["model"] == "claude-haiku-5-5"
    assert first["thinking"] == {"type": "adaptive"}
    assert first["output_config"] == {"effort": "xhigh"}
    # the tool result went back truncated
    result = client.calls[1]["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "tu_1"
    assert len(result["content"]) < MAX_RESULT_CHARS + 100


def test_agent_error_event():
    secret = "mongodb+srv://<user>:<password>@<cluster-host>"
    client = FakeClient([_tool_turn(), _text_turn("never reached")])
    mcp = FakeMCP(raises=RuntimeError(f"connection failed: {secret}"))
    events = _collect(run_agent("How many trips ran?", client=client, mcp_session=mcp))
    errors = [e for e in events if e["type"] == "error"]
    assert len(errors) == 1 and events[-1] is errors[0]
    assert "done" not in [e["type"] for e in events]
    text = str(events)
    assert "Traceback" not in text and "RuntimeError" not in text and "mongodb" not in text and "<password>" not in text


class RaisingClient:
    """messages.stream raises a connection error, as the SDK does when the API cannot be reached."""

    def __init__(self):
        self.messages = self

    def stream(self, **params):
        raise anthropic.APIConnectionError(request=httpx2.Request("POST", "https://example.invalid/v1/messages"))


def test_anthropic_error_is_one_calm_event():
    events = _collect(run_agent("How many trips ran?", client=RaisingClient(), mcp_session=FakeMCP()))
    assert events == [{"type": "error", "message": ERR_BUSY}]


def test_anthropic_error_inside_mcp_task_group_is_unwrapped(monkeypatch):
    # The real MCP session lives inside anyio task groups, which wrap what the body raises in an ExceptionGroup.
    @asynccontextmanager
    async def fake_open():
        async with anyio.create_task_group():
            yield FakeMCP()

    monkeypatch.setattr(agent_mod, "open_mcp_session", fake_open)
    events = _collect(run_agent("How many trips ran?", client=RaisingClient()))
    assert events == [{"type": "error", "message": ERR_BUSY}]


def test_final_round_has_tools_off():
    client = FakeClient([_tool_turn() for _ in range(MAX_TOOL_ROUNDS)] + [_text_turn("Best I can say: 42.")])
    mcp = FakeMCP(result=NS(content=[NS(type="text", text="ok")], is_error=False))
    events = _collect(run_agent("How many trips ran?", client=client, mcp_session=mcp))
    assert [e["type"] for e in events] == ["tool"] * MAX_TOOL_ROUNDS + ["text", "done"]
    assert len(client.calls) == MAX_TOOL_ROUNDS + 1
    assert all("tool_choice" not in c for c in client.calls[:-1])
    assert client.calls[-1]["tool_choice"] == {"type": "none"}


def test_run_deadline_gives_error():
    client = FakeClient([_tool_turn(), _text_turn("never reached")])
    events = _collect(run_agent("How many trips ran?", client=client, mcp_session=FakeMCP(hang=True), deadline_s=0.2))
    assert [e["type"] for e in events] == ["tool", "error"]
    assert events[-1]["message"] == ERR_TIMEOUT


def test_no_error_after_done(monkeypatch):
    # a failure while the MCP child shuts down, after the answer is complete, is logged and never sent
    @asynccontextmanager
    async def fake_open():
        yield FakeMCP()
        raise RuntimeError("teardown failed")

    monkeypatch.setattr(agent_mod, "open_mcp_session", fake_open)
    events = _collect(run_agent("Hi?", client=FakeClient([_text_turn("Hello.")])))
    assert [e["type"] for e in events] == ["text", "done"]
