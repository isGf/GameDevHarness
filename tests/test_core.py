from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.core.context import ContextManager
from harness.core.loop import AgentLoop
from harness.core.provider import ModelProvider, StreamCallback
from harness.core.types import (
    Message,
    ModelResponse,
    RunCompleteEvent,
    TextDeltaEvent,
    ToolCall,
    ToolCallEvent,
    ToolResult,
    ToolResultEvent,
    ToolSchema,
    Usage,
)
from harness.observability.trace import TraceLogger
from harness.safety.policy import SafetyPolicy
from harness.tools.fs import register_fs_tools
from harness.tools.registry import ToolRegistry


class MockProvider(ModelProvider):
    def __init__(self, responses: list[ModelResponse]) -> None:
        super().__init__(model="mock-model")
        self._responses = list(responses)
        self.calls: list[list[Message]] = []

    async def generate(
        self,
        messages: list[Message],
        tools: list[ToolSchema] | None = None,
        system_prompt: str = "",
        stream_callback: StreamCallback | None = None,
    ) -> ModelResponse:
        self.calls.append(list(messages))
        resp = self._responses.pop(0)
        if stream_callback and resp.content:
            res = stream_callback(resp.content)
            if hasattr(res, "__await__"):
                await res
        return resp


def test_safety_policy_workspace_containment(tmp_path: Path) -> None:
    policy = SafetyPolicy(workspace_root=tmp_path)
    inside = policy.resolve_path("sub/file.txt")
    assert inside == (tmp_path / "sub" / "file.txt").resolve()

    with pytest.raises(PermissionError):
        policy.resolve_path("../outside.txt")

    assert not policy.requires_approval("read")
    assert policy.requires_approval("write")
    assert policy.requires_approval("exec")


def test_context_truncation_and_spill(tmp_path: Path) -> None:
    ctx = ContextManager(max_tool_output_chars=2500, spill_dir=tmp_path / "spill")
    long_text = "A" * 5000
    ctx.add_tool_result(
        ToolResult(tool_call_id="tc_1", name="read_file", content=long_text)
    )
    stored = ctx.messages[0].content
    assert "TRUNCATED" in stored
    assert (tmp_path / "spill" / "tc_1.txt").read_text(encoding="utf-8") == long_text


@pytest.mark.asyncio
async def test_fs_tools_and_registry(tmp_path: Path) -> None:
    policy = SafetyPolicy(workspace_root=tmp_path, auto_approve_write=True)
    registry = ToolRegistry()
    register_fs_tools(registry, policy)

    res_write = await registry.execute(
        ToolCall(id="1", name="write_file", arguments={"path": "hello.py", "content": "x = 1\ny = 2\n"})
    )
    assert not res_write.is_error

    res_edit = await registry.execute(
        ToolCall(id="2", name="edit_file", arguments={"path": "hello.py", "target": "x = 1", "replacement": "x = 42"})
    )
    assert not res_edit.is_error

    res_read = await registry.execute(
        ToolCall(id="3", name="read_file", arguments={"path": "hello.py"})
    )
    assert "1: x = 42" in res_read.content

    res_bad = await registry.execute(
        ToolCall(id="4", name="read_file", arguments={})
    )
    assert res_bad.is_error
    assert "validation error" in res_bad.content.lower()


@pytest.mark.asyncio
async def test_agent_loop_tool_call_and_trace(tmp_path: Path) -> None:
    policy = SafetyPolicy(workspace_root=tmp_path, auto_approve_write=True)
    registry = ToolRegistry()
    register_fs_tools(registry, policy)
    context = ContextManager(system_prompt="test")
    trace = TraceLogger(trace_dir=tmp_path / "traces", session_id="test_sess")

    provider = MockProvider(
        responses=[
            ModelResponse(
                content="",
                tool_calls=[
                    ToolCall(
                        id="call_1",
                        name="write_file",
                        arguments={"path": "note.txt", "content": "hello harness"},
                    )
                ],
                usage=Usage(input_tokens=10, output_tokens=5, total_tokens=15, cached_input_tokens=4),
            ),
            ModelResponse(
                content="Done writing note.txt.",
                tool_calls=[],
                usage=Usage(input_tokens=20, output_tokens=8, total_tokens=28),
            ),
        ]
    )

    loop = AgentLoop(
        provider=provider,
        context=context,
        registry=registry,
        policy=policy,
        trace=trace,
    )

    events = [ev async for ev in loop.run("Create note.txt")]
    assert any(isinstance(e, ToolCallEvent) for e in events)
    assert any(isinstance(e, ToolResultEvent) and not e.tool_result.is_error for e in events)
    assert any(isinstance(e, TextDeltaEvent) and "Done" in e.text for e in events)
    complete = [e for e in events if isinstance(e, RunCompleteEvent)]
    assert len(complete) == 1
    assert complete[0].turns == 2
    assert complete[0].total_usage.total_tokens == 43
    assert complete[0].total_usage.cached_input_tokens == 4
    assert complete[0].total_usage.cache_reported_input_tokens == 10
    assert complete[0].total_usage.reported_calls == 2
    assert (tmp_path / "note.txt").read_text(encoding="utf-8") == "hello harness"

    trace_lines = [json.loads(line) for line in trace.file_path.read_text(encoding="utf-8").splitlines()]
    event_names = [r["event"] for r in trace_lines]
    assert "run_start" in event_names
    assert "tool_call" in event_names
    assert "tool_result" in event_names
    assert "run_complete" in event_names


def test_desktop_server_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import WebSocketDisconnect
    from fastapi.testclient import TestClient
    from harness.desktop.server import create_app

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    app = create_app(
        default_workspace=tmp_path,
        default_provider="openai",
        default_model="gpt-4.1",
    )
    client = TestClient(app)

    res_health = client.get("/api/health")
    assert res_health.status_code == 200
    assert res_health.json()["status"] == "ok"

    res_index = client.get("/")
    assert res_index.status_code == 200
    assert "GameDevHarness" in res_index.text

    with pytest.raises(WebSocketDisconnect) as rejected:
        with client.websocket_connect("/ws", headers={"origin": "https://example.com"}):
            pytest.fail("An unrelated browser origin opened the desktop WebSocket")
    assert rejected.value.code == 1008

    with client.websocket_connect(
        "ws://127.0.0.1:9999/ws", headers={"origin": "http://127.0.0.1:9999"}
    ) as ws:
        info = ws.receive_json()
        assert info["type"] == "session_info"
        assert info["model"] == "gpt-4.1"
        ws.send_json({"type": "clear"})
        cleared = ws.receive_json()
        assert cleared["type"] == "cleared"


def test_desktop_restores_session_and_continues_in_saved_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop import server

    workspace = tmp_path / "project"
    workspace.mkdir()
    first = MockProvider([
        ModelResponse(tool_calls=[
            ToolCall(id="write", name="write_file", arguments={"path": "note.txt", "content": "hello"})
        ]),
        ModelResponse(content="已创建 note.txt。"),
    ])
    resumed = MockProvider([
        ModelResponse(tool_calls=[
            ToolCall(id="read", name="read_file", arguments={"path": "note.txt"})
        ]),
        ModelResponse(content="已验证 note.txt。"),
    ])
    providers = iter([first, resumed])
    monkeypatch.setattr(server, "create_provider", lambda **_: next(providers))

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["sessions"] == []
            ws.send_json({
                "type": "update_config", "workspace": str(workspace), "model": "saved-model",
            })
            assert ws.receive_json()["workspace"] == str(workspace)
            ws.send_json({"type": "user_message", "text": "创建 note.txt"})
            assert ws.receive_json()["type"] == "tool_call"
            assert ws.receive_json()["type"] == "approval_request"
            ws.send_json({"type": "approval_response", "id": "write", "approved": True})
            assert ws.receive_json()["is_error"] is False
            assert ws.receive_json()["text"] == "已创建 note.txt。"
            completed = ws.receive_json()
            session_id = completed["id"]
            assert completed["sessions"][0]["title"] == "创建 note.txt"
            ws.send_json({"type": "new_session"})
            new = ws.receive_json()
            assert new["id"] is None
            assert new["transcript"] == []
            assert new["sessions"][0]["id"] == session_id

    assert (workspace / "note.txt").read_text(encoding="utf-8") == "hello"
    assert not (tmp_path / "note.txt").exists()
    assert (tmp_path / ".gamedevharness" / "sessions.sqlite3").is_file()

    with TestClient(server.create_app(default_workspace=tmp_path, default_model="other")) as client:
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["sessions"][0]["id"] == session_id
            ws.send_json({"type": "open_session", "id": session_id})
            restored = ws.receive_json()
            assert restored["workspace"] == str(workspace)
            assert restored["model"] == "saved-model"
            assert restored["auto_approve"] is False
            assert [event["type"] for event in restored["transcript"]] == [
                "user_message", "tool_call", "tool_result", "text_delta", "run_complete",
            ]
            assert restored["transcript"][2]["id"] == "write"
            ws.send_json({"type": "user_message", "text": "继续验证"})
            assert ws.receive_json()["type"] == "tool_call"
            assert "hello" in ws.receive_json()["content"]
            assert ws.receive_json()["text"] == "已验证 note.txt。"
            assert ws.receive_json()["id"] == session_id

    restored_messages = resumed.calls[0]
    assert [message.role for message in restored_messages] == [
        "user", "assistant", "tool", "assistant", "user",
    ]
    assert restored_messages[2].tool_result.tool_call_id == "write"
    assert restored_messages[-1].content == "继续验证"


def test_desktop_config_feedback_and_defaults_survive_restart(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop.server import create_app

    with TestClient(create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            initial = ws.receive_json()
            assert Path(initial["data_path"]) == tmp_path / ".gamedevharness" / "sessions.sqlite3"
            ws.send_json({"type": "update_config", "provider": "gemini", "model": " "})
            assert ws.receive_json()["type"] == "session_error"
            ws.send_json({
                "type": "update_config", "provider": "gemini", "model": "custom-model",
                "auto_approve": True,
            })
            applied = ws.receive_json()
            assert applied["config_applied"] is True
            assert applied["model"] == "custom-model"
            assert applied["auto_approve"] is True
            assert applied["sessions"] == []

    with TestClient(create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            restored = ws.receive_json()
            assert restored["provider"] == "gemini"
            assert restored["model"] == "custom-model"
            assert restored["auto_approve"] is False


def test_desktop_permission_changes_apply_to_current_session_only(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop.server import create_app

    with TestClient(create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            initial = ws.receive_json()
            assert initial["auto_approve"] is False
            for enabled in (True, False, True):
                ws.send_json({"type": "update_permissions", "auto_approve": enabled})
                assert ws.receive_json() == {"type": "permissions_updated", "auto_approve": enabled}
            ws.send_json({"type": "new_session"})
            new = ws.receive_json()
            assert new["auto_approve"] is False
            assert new["profiles"] == initial["profiles"]
            assert new["model"] == initial["model"]


def test_desktop_can_stop_waiting_for_model_and_send_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    from threading import Event

    from fastapi.testclient import TestClient
    from harness.desktop import server

    started = Event()
    cancelled = Event()

    class SlowProvider(MockProvider):
        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            started.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

    slow = SlowProvider([])
    quick = MockProvider([ModelResponse(content="已重新开始。")])
    providers = iter([slow, quick])
    monkeypatch.setattr(server, "create_provider", lambda **_: next(providers))
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "user_message", "text": "等很久的消息"})
            assert started.wait(3)
            ws.send_json({"type": "stop_run"})
            assert ws.receive_json()["type"] == "run_stopped"
            assert cancelled.is_set()
            ws.send_json({"type": "user_message", "text": "新消息"})
            assert ws.receive_json()["text"] == "已重新开始。"
            assert ws.receive_json()["type"] == "run_complete"
            assert [message.content for message in quick.calls[0]] == ["新消息"]


def test_checkpoint_resumes_pending_tool_without_replaying_completed_write(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    workspace = tmp_path / "project"
    workspace.mkdir()
    first = MockProvider([ModelResponse(tool_calls=[
        ToolCall(id="first", name="write_file", arguments={"path": "first.txt", "content": "first"}),
        ToolCall(id="second", name="write_file", arguments={"path": "second.txt", "content": "second"}),
    ], usage=Usage(total_tokens=10))])
    second = MockProvider([ModelResponse(content="完成", usage=Usage(total_tokens=5))])
    providers = iter([first, second])
    monkeypatch.setattr(server, "create_provider", lambda **_: next(providers))
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "set_workspace", "workspace": str(workspace)})
            ws.receive_json()
            ws.send_json({"type": "user_message", "text": "写两个文件", "checkpoint_updates": True})
            started = ws.receive_json()
            assert started["type"] == "checkpoint_started"
            ws.receive_json()
            assert ws.receive_json()["type"] == "approval_request"
            ws.send_json({"type": "approval_response", "id": "first", "approved": True})
            assert ws.receive_json()["type"] == "tool_result"
            assert ws.receive_json()["id"] == "second"
            assert ws.receive_json()["type"] == "approval_request"
            ws.send_json({"type": "stop_run"})
            stopped = ws.receive_json()
            assert stopped["id"] == started["id"] and stopped["can_resume"]
    (workspace / "first.txt").write_text("user edit", encoding="utf-8")
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "open_session", "id": started["id"]})
            assert ws.receive_json()["can_resume"]
            ws.send_json({"type": "resume_run"})
            assert ws.receive_json()["id"] == "second"
            assert ws.receive_json()["type"] == "approval_request"
            ws.send_json({"type": "approval_response", "id": "second", "approved": True})
            assert not ws.receive_json()["is_error"]
            assert ws.receive_json()["text"] == "完成"
            complete = ws.receive_json()
            assert complete["turns"] == 2 and complete["total_tokens"] == 15
            ws.send_json({"type": "file_review", "conversation_id": started["id"]})
            review = ws.receive_json()
            assert review["tasks"] == [{"id": 0, "title": "写两个文件", "count": 2}]
            assert [item["path"] for item in review["files"]] == [
                str(workspace / "first.txt"), str(workspace / "second.txt"),
            ]
            assert "+first" in review["segments"][0]["lines"]
    assert (workspace / "first.txt").read_text(encoding="utf-8") == "user edit"
    assert (workspace / "second.txt").read_text(encoding="utf-8") == "second"


async def test_resuming_uncertain_tool_does_not_execute_it(tmp_path):
    context = ContextManager()
    context.add_user("continue")
    context.add_assistant(tool_calls=[ToolCall(
        id="uncertain", name="write_file", arguments={"path": "out.txt", "content": "duplicate"},
    )])
    policy = SafetyPolicy(tmp_path, auto_approve_write=True)
    registry = ToolRegistry()
    register_fs_tools(registry, policy)
    loop = AgentLoop(MockProvider([ModelResponse(content="done")]), context, registry, policy)
    events = [event async for event in loop.run(None, interrupted_tool="uncertain")]
    result = next(event.tool_result for event in events if isinstance(event, ToolResultEvent))
    assert result.is_error and "Outcome unknown" in result.content
    assert not (tmp_path / "out.txt").exists()


def test_input_budget_preserves_tool_protocol_and_current_task():
    context = ContextManager(input_budget=1500)
    context.add_user("Retain this convention. " * 400)
    context.add_assistant(content="A decision was made.")
    context.add_user("Finish the current task")
    context.add_assistant(tool_calls=[ToolCall(id="result", name="read_file")])
    context.add_tool_result(ToolResult(tool_call_id="result", name="read_file", content="File evidence " * 500))
    messages, prompt = context.model_context([])
    assert [message.role for message in messages] == ["user", "assistant", "tool"]
    assert messages[0].content == "Finish the current task"
    assert "Earlier conversation excerpts" in prompt
    assert messages[-1].tool_result.tool_call_id == "result"
    assert "output compacted" in messages[-1].tool_result.content
    assert len(context.messages[-1].content) > len(messages[-1].content)


def test_long_current_task_compacts_finished_writes():
    context = ContextManager(input_budget=1500)
    context.add_user("Update both files")
    context.add_assistant(tool_calls=[ToolCall(
        id="large", name="write_file", arguments={"path": "first.txt", "content": "a" * 6000},
    )])
    context.add_tool_result(ToolResult(tool_call_id="large", name="write_file", content="File written"))
    context.add_assistant(tool_calls=[ToolCall(id="last", name="read_file")])
    context.add_tool_result(ToolResult(tool_call_id="last", name="read_file", content="Second file"))
    messages, prompt = context.model_context([])
    assert [message.role for message in messages] == ["user", "assistant", "tool"]
    assert messages[-1].tool_result.tool_call_id == "last"
    assert "Completed: write_file first.txt: File written" in prompt
    assert len(context.messages) == 5


def test_desktop_runs_across_agents_and_routes_approvals_by_session(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    workspace = tmp_path / "work"
    workspace.mkdir()

    def provider_factory(**kwargs):
        file = kwargs["model"]
        return MockProvider([
            ModelResponse(tool_calls=[ToolCall(
                id="same-id", name="write_file", arguments={"path": f"{file}.txt", "content": file},
            )]),
            ModelResponse(content=f"{file} complete"),
        ])

    monkeypatch.setattr(server, "create_provider", provider_factory)
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()

            def start(name):
                ws.send_json({"type": "create_agent", "name": name, "parent": str(tmp_path)})
                agent = ws.receive_json()
                ws.send_json({"type": "set_workspace", "workspace": str(workspace)})
                ws.receive_json()
                ws.send_json({"type": "update_config", "provider": "openai", "model": name})
                ws.receive_json()
                ws.send_json({"type": "user_message", "text": name, "checkpoint_updates": True})
                started = ws.receive_json()
                assert started["type"] == "checkpoint_started"
                assert ws.receive_json()["type"] == "tool_call"
                assert ws.receive_json()["type"] == "approval_request"
                return agent["agent_id"], started["id"]

            first_agent, first_id = start("First")
            second_agent, second_id = start("Second")

            ws.send_json({"type": "approval_response", "conversation_id": first_id, "id": "same-id", "approved": True})
            assert ws.receive_json()["conversation_id"] == first_id
            assert ws.receive_json()["text"] == "First complete"
            finished = ws.receive_json()
            assert finished["id"] == first_id
            assert finished["agent_activity"][second_agent]["approval"] == 1
            assert (workspace / "First.txt").is_file()
            assert not (workspace / "Second.txt").exists()

            ws.send_json({"type": "open_session", "id": second_id})
            info = ws.receive_json()
            assert info["running"]
            assert info["approval"]["id"] == "same-id"
            assert info["sessions"][0]["run_status"] == "approval"
            ws.send_json({"type": "stop_run", "conversation_id": second_id})
            stopped = ws.receive_json()
            assert stopped["type"] == "run_stopped" and stopped["can_resume"]
            assert stopped["sessions"][0]["run_status"] == "paused"

            ws.send_json({"type": "select_agent", "id": first_agent})
            assert ws.receive_json()["sessions"][0]["id"] == first_id
            ws.send_json({"type": "rename_session", "id": first_id, "title": "Renamed"})
            assert ws.receive_json()["sessions"][0]["title"] == "Renamed"
            ws.send_json({"type": "open_session", "id": first_id})
            opened = ws.receive_json()
            assert opened["transcript"][-2]["text"] == "First complete"
            ws.send_json({"type": "delete_session", "id": first_id})
            deleted = ws.receive_json()
            assert deleted["id"] is None and deleted["sessions"] == [] and deleted["transcript"] == []
            ws.send_json({"type": "open_session", "id": first_id})
            assert ws.receive_json()["type"] == "session_error"


def test_desktop_reasoning_effort_is_saved_per_model_and_applied(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    requests = []

    def provider_factory(**kwargs):
        requests.append(kwargs)
        return MockProvider([ModelResponse(content="OK")])

    monkeypatch.setattr(server, "create_provider", provider_factory)
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({
                "type": "save_profile", "name": "Gateway", "provider": "openai-compatible",
                "model": "a", "models": ["a", "b"], "model_reasoning": {"a": "high", "b": "low"},
                "make_default": True,
            })
            saved = ws.receive_json()
            assert saved["reasoning_effort"] == "high"
            ws.send_json({"type": "new_session"})
            assert ws.receive_json()["reasoning_effort"] == "high"
            ws.send_json({"type": "select_profile", "profile_id": saved["profile_id"], "model": "b"})
            assert ws.receive_json()["reasoning_effort"] == "low"
            ws.send_json({"type": "user_message", "text": "Check"})
            assert ws.receive_json()["text"] == "OK"
            assert ws.receive_json()["type"] == "run_complete"
    assert [(call["model"], call["reasoning_effort"]) for call in requests] == [("b", "low")]


def test_session_history_migrates_paused_flag_and_rejects_a_stale_save(tmp_path):
    import sqlite3
    from contextlib import closing
    from harness.desktop.sessions import RunCheckpoint, Session, SessionConflict, SessionStore

    path = tmp_path / "legacy-sessions.db"
    saved = Session(model="model", provider="openai", title="Old", revision=1, checkpoint=RunCheckpoint())
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT NOT NULL,
                   updated_at TEXT NOT NULL, revision INTEGER NOT NULL, snapshot TEXT NOT NULL)""")
        db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
                   (saved.id, saved.title, "2026-01-01", saved.revision, saved.model_dump_json()))
    store = SessionStore(path)
    store.initialize()
    assert store.list()[0]["run_status"] == "paused"
    store.delete(saved.id)
    with pytest.raises(SessionConflict):
        store.save(saved)
    assert store.list() == []


def test_desktop_batch_approval_expires_after_the_run(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    workspace = tmp_path / "work"
    workspace.mkdir()

    def write(file):
        return ModelResponse(tool_calls=[ToolCall(
            id=file, name="write_file", arguments={"path": file, "content": file},
        )])

    providers = iter([
        MockProvider([write("one"), write("two"), ModelResponse(content="**Complete**")]),
        MockProvider([write("three"), ModelResponse(content="Done")]),
    ])
    monkeypatch.setattr(server, "create_provider", lambda **_: next(providers))
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "set_workspace", "workspace": str(workspace)})
            ws.receive_json()
            ws.send_json({"type": "user_message", "text": "Write two files"})
            assert ws.receive_json()["type"] == "tool_call"
            assert ws.receive_json()["can_batch"]
            ws.send_json({"type": "approval_response", "id": "one", "approved": True, "batch": True})
            assert ws.receive_json()["type"] == "tool_result"
            assert ws.receive_json()["id"] == "two"
            assert ws.receive_json()["type"] == "tool_result"
            assert ws.receive_json()["text"] == "**Complete**"
            complete = ws.receive_json()
            assert "<strong>Complete</strong>" in complete["preceding_html"]
            ws.send_json({"type": "open_session", "id": complete["id"]})
            assert "<strong>Complete</strong>" in ws.receive_json()["transcript"][-2]["html"]
            ws.send_json({"type": "user_message", "text": "Write a third file"})
            assert ws.receive_json()["type"] == "tool_call"
            assert ws.receive_json()["type"] == "approval_request"
            ws.send_json({"type": "approval_response", "id": "three", "approved": False})
            assert ws.receive_json()["is_error"]
            assert ws.receive_json()["text"] == "Done"
            assert ws.receive_json()["type"] == "run_complete"
    assert sorted(file.name for file in workspace.iterdir()) == ["one", "two"]


def test_desktop_write_requires_fresh_approval_if_previewed_file_changes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    workspace = tmp_path / "work"
    workspace.mkdir()
    target = workspace / "example.txt"
    target.write_text("old\n", encoding="utf-8")
    provider = MockProvider([
        ModelResponse(tool_calls=[ToolCall(
            id="overwrite", name="write_file", arguments={"path": target.name, "content": "new\n"},
        )]),
        ModelResponse(content="```python\nprint('<script>')\n```"),
    ])
    monkeypatch.setattr(server, "create_provider", lambda **_: provider)
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "set_workspace", "workspace": str(workspace)})
            ws.receive_json()
            ws.send_json({"type": "user_message", "text": "更新文件"})
            assert ws.receive_json()["type"] == "tool_call"
            approval = ws.receive_json()
            assert approval["type"] == "approval_request"
            assert approval["preview"]["lines"][-2:] == ["-old", "+new"]
            target.write_text("external edit\n", encoding="utf-8")
            ws.send_json({"type": "approval_response", "id": "overwrite", "approved": True, "batch": True})
            renewed = ws.receive_json()
            assert renewed["type"] == "approval_request" and renewed["preview"]["changed"]
            assert renewed["preview"]["lines"][-2:] == ["-external edit", "+new"]
            assert target.read_text(encoding="utf-8") == "external edit\n"
            ws.send_json({"type": "approval_response", "id": "overwrite", "approved": True})
            assert not ws.receive_json()["is_error"]
            ws.receive_json()
            complete = ws.receive_json()
            assert 'class="nb">print</span>' in complete["preceding_html"]
            assert "&lt;script&gt;" in complete["preceding_html"]
    assert target.read_text(encoding="utf-8") == "new\n"


def test_file_review_uses_saved_versions_for_batched_edits(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    workspace = tmp_path / "work"
    workspace.mkdir()
    target = workspace / "example.txt"
    target.write_text("original\n", encoding="utf-8")

    def edit(id, before, after):
        return ToolCall(id=id, name="edit_file", arguments={
            "path": target.name, "target": before, "replacement": after,
        })

    provider = MockProvider([ModelResponse(tool_calls=[
        edit("first", "original", "intermediate"),
        edit("second", "intermediate", "agent edit"),
        ToolCall(id="create", name="write_file", arguments={"path": "new.txt", "content": ""}),
    ]), ModelResponse(content="Done")])
    monkeypatch.setattr(server, "create_provider", lambda **_: provider)
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "set_workspace", "workspace": str(workspace)})
            session_id = ws.receive_json()["conversation_id"]
            ws.send_json({"type": "user_message", "text": "Edit existing and create empty file"})
            assert ws.receive_json()["type"] == "tool_call"
            assert ws.receive_json()["type"] == "approval_request"
            ws.send_json({"type": "approval_response", "id": "first", "approved": True, "batch": True})
            for call_id in ("first", "second", "create"):
                if call_id != "first":
                    assert ws.receive_json()["id"] == call_id
                result = ws.receive_json()
                assert result["id"] == call_id and not result["is_error"]
                assert "file_change" not in result
            ws.receive_json()
            assert ws.receive_json()["type"] == "run_complete"

        target.write_text("later user edit\n", encoding="utf-8")
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "open_session", "id": session_id})
            assert all("file_change" not in event for event in ws.receive_json()["transcript"])
            ws.send_json({"type": "file_review", "conversation_id": session_id, "request_id": 1})
            review = ws.receive_json()
            assert review["request_id"] == 1
            assert review["tasks"][0]["count"] == 2
            assert review["files"] == [
                {"path": str(target), "creating": False},
                {"path": str(workspace / "new.txt"), "creating": True},
            ]
            assert len(review["segments"]) == 1
            assert review["segments"][0]["lines"][-2:] == ["-original", "+agent edit"]
            ws.send_json({"type": "file_review", "conversation_id": session_id, "task": review["task"], "file": 1})
            selected = ws.receive_json()
            assert selected["file"] == 1 and selected["segments"] == [{"note": "新建了空文件。"}]
    assert target.read_text(encoding="utf-8") == "later user edit\n"


def test_file_review_does_not_attribute_edits_between_agent_writes_to_agent(tmp_path):
    from harness.desktop.file_review import file_review, record_file_change
    from harness.tools.fs import FileVersion

    target = tmp_path / "example.txt"

    def version(content):
        target.write_text(content + "\n", encoding="utf-8")
        return FileVersion.read(target)

    transcript = [
        {"type": "user_message", "text": "First task"},
        {"type": "tool_result", "file_change": record_file_change(version("original"), version("first edit"))},
        {"type": "tool_result", "file_change": record_file_change(version("user edit"), version("second edit"))},
        {"type": "user_message", "text": "Second task"},
        {"type": "tool_result", "file_change": record_file_change(version("second edit"), version("third edit"))},
    ]
    assert file_review(transcript, None, None)["task"] == 3
    first_task = file_review(transcript, 0, None)
    assert first_task["tasks"][1]["count"] == 1
    assert [part["lines"][-2:] for part in first_task["segments"]] == [
        ["-original", "+first edit"],
        ["-user edit", "+second edit"],
    ]


def test_desktop_context_error_survives_reopen(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    provider = MockProvider([ModelResponse(content="Recovered")])
    provider.context_window = 5400
    monkeypatch.setattr(server, "create_provider", lambda **_: provider)
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "create_agent", "name": "Budget", "parent": str(tmp_path)})
            assert ws.receive_json()["agent"]["name"] == "Budget"
            task = "x" * 15000
            ws.send_json({"type": "user_message", "text": task})
            error = ws.receive_json()
            assert error["type"] == "error" and error["can_resume"]
            assert error["required_input_budget"] > 4096
            assert provider.calls == []
            ws.send_json({"type": "open_session", "id": error["id"]})
            assert ws.receive_json()["required_input_budget"] == error["required_input_budget"]
            provider.context_window = 14000
            ws.send_json({"type": "resume_run"})
            assert ws.receive_json()["text"] == "Recovered"
            assert ws.receive_json()["type"] == "run_complete"
    assert [message.content for message in provider.calls[0]] == [task]


def test_desktop_task_limit_counts_across_reopen_and_stops_pending_writes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    workspace = tmp_path / "project"
    workspace.mkdir()
    call = ToolCall(id="write", name="write_file", arguments={"path": "out.txt", "content": "done"})
    provider = MockProvider([
        ModelResponse(tool_calls=[call], usage=Usage(input_tokens=75, output_tokens=25)),
        ModelResponse(content="Done", usage=Usage(total_tokens=10)),
    ])
    monkeypatch.setattr(server, "create_provider", lambda **_: provider)
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "create_agent", "name": "Limited", "parent": str(tmp_path)})
            assert ws.receive_json()["agent"]["task_token_limit"] is None
            ws.send_json({"type": "set_workspace", "workspace": str(workspace)})
            ws.receive_json()
            ws.send_json({"type": "save_agent", "task_token_limit": 100})
            assert ws.receive_json()["agent"]["task_token_limit"] == 100
            ws.send_json({"type": "user_message", "text": "Write a file"})
            error = ws.receive_json()
            assert error["task_limit_reached"] and error["can_resume"]
            ws.send_json({"type": "open_session", "id": error["id"]})
            assert ws.receive_json()["task_limit_reached"]
            ws.send_json({"type": "resume_run"})
            assert ws.receive_json()["task_limit_reached"]
            assert len(provider.calls) == 1
            assert not (workspace / "out.txt").exists()
            ws.send_json({"type": "save_agent", "task_token_limit": 200})
            adjusted = ws.receive_json()
            assert adjusted["agent"]["task_token_limit"] == 200
            assert adjusted["can_resume"] and not adjusted["task_limit_reached"]
            ws.send_json({"type": "resume_run"})
            assert ws.receive_json()["type"] == "tool_call"
            assert ws.receive_json()["type"] == "approval_request"
            ws.send_json({"type": "approval_response", "id": "write", "approved": True})
            assert not ws.receive_json()["is_error"]
            assert ws.receive_json()["text"] == "Done"
            assert ws.receive_json()["type"] == "run_complete"
    assert (workspace / "out.txt").read_text() == "done"


async def test_unlimited_loop_runs_past_twenty_turns_but_pauses_on_repetition(tmp_path):
    policy = SafetyPolicy(tmp_path)
    registry = ToolRegistry()
    register_fs_tools(registry, policy)
    for repeat, limit in [(False, 22), (True, 3)]:
        responses = [
            ModelResponse(tool_calls=[ToolCall(
                id=f"call-{index}", name="read_file",
                arguments={"path": "same.txt" if repeat else f"{index}.txt"},
            )])
            for index in range(22)
        ] + [ModelResponse(content="Done")]
        loop = AgentLoop(MockProvider(responses), ContextManager(), registry, policy, max_turns=None)
        events = [event async for event in loop.run("Read files")]
        assert sum(isinstance(event, ToolResultEvent) for event in events) == limit
        assert events[-1].type == ("error" if repeat else "run_complete")


def test_agent_runtime_permissions_apply_independently(tmp_path, monkeypatch):
    from harness.desktop import server
    from harness.desktop.agents import AgentLibrary, AgentPermissions
    from harness.desktop.sessions import Session

    library = AgentLibrary(tmp_path / "agents.sqlite3")
    workspace = tmp_path / "project"
    workspace.mkdir()
    first = library.create("First", tmp_path)
    second = library.create("Second", tmp_path)
    first.permissions = AgentPermissions(read_files=False, write_files="deny", shell="ask")
    first.write_text("agent.json", first.model_dump_json())
    first = library.load(first.id)
    monkeypatch.setattr(server, "create_provider", lambda **_: MockProvider([]))

    def runtime(agent):
        return server.build_session_loop(
            Session(provider="openai", model="mock", workspace=workspace), True, None,
            data_dir=tmp_path, agent=agent, private_roots=(first.folder, second.folder),
        )

    restricted = runtime(first)
    assert restricted.registry.get("read_file") is None
    assert restricted.registry.get("write_file") is None
    shell = restricted.registry.get("run_command")
    assert shell is not None and restricted.policy.requires_approval(shell.risk_level)
    defaults = runtime(second)
    assert defaults.registry.get("read_file") is not None
    assert defaults.registry.get("run_command") is None
    assert defaults.policy.requires_approval("write")


def test_unity_project_detection_and_skill_respect_agent_permissions(tmp_path, monkeypatch):
    from harness.desktop import server
    from harness.desktop.agents import AgentLibrary, AgentPermissions, copy_skill
    from harness.desktop.sessions import Session

    workspace = tmp_path / "game"
    for directory in ("Assets", "Packages", "ProjectSettings"):
        (workspace / directory).mkdir(parents=True)
    (workspace / "ProjectSettings" / "ProjectVersion.txt").write_text(
        "m_EditorVersion: 2022.3.62f3\nm_EditorVersionWithRevision: ignored\n", encoding="utf-8",
    )
    library = AgentLibrary(tmp_path / "agents.sqlite3")
    agent = library.create("Unity", tmp_path)
    monkeypatch.setattr(server, "create_provider", lambda **_: MockProvider([]))

    def prompt(folder=workspace, attached=None):
        return server.build_session_loop(
            Session(provider="openai", model="mock", workspace=folder), False, None,
            data_dir=tmp_path, agent=agent, private_roots=(agent.folder,), attached_skills=attached,
        ).context.system_prompt

    assert "Editor version: 2022.3.62f3." in prompt()
    assert "load unity-development" not in prompt()
    copy_skill(server.BUILTIN_UNITY_SKILL, agent.file("skills"), "duplicate")
    assert "load unity-development" in prompt()
    assert "load unity-development" not in prompt(attached={"unity-development": "already loaded"})
    assert "selected workspace is a Unity project" not in prompt(tmp_path)
    assets_prompt = prompt(workspace / "Assets")
    assert "select the Unity project root" in assets_prompt
    assert "Editor version:" not in assets_prompt
    assert "load unity-development" in assets_prompt
    agent.permissions = AgentPermissions(read_files=False)
    assert "Editor version:" not in prompt()


def test_desktop_model_profiles_switch_endpoint_and_keep_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop import server

    monkeypatch.setenv("WORK_MODEL_KEY", "test-profile-secret")
    monkeypatch.setenv("OPENAI_API_KEY", "test-existing-provider-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://gateway.example.test/v1?token=private-value")
    factory_calls = []

    def provider_factory(**settings):
        provider = MockProvider([ModelResponse(
            content="收到。",
            usage=Usage(input_tokens=40, output_tokens=8, total_tokens=48, cached_input_tokens=15),
        )])
        factory_calls.append((settings, provider))
        return provider

    monkeypatch.setattr(server, "create_provider", provider_factory)
    with TestClient(server.create_app(default_workspace=tmp_path, default_provider="openai")) as client:
        with client.websocket_connect("/ws") as ws:
            initial = ws.receive_json()
            assert initial["profiles"] == []
            assert initial["api_base_url"] == "https://gateway.example.test/v1"
            assert "private-value" not in json.dumps(initial)
            ws.send_json({
                "type": "save_profile", "name": "网关", "provider": "openai",
                "model": "model-a", "models": ["model-other", "model-a", " model-a "],
                "base_url": "http://localhost:9900/v1",
                "api_key_env": "WORK_MODEL_KEY", "make_default": True,
            })
            saved = ws.receive_json()
            assert saved["config_applied"] is True
            first_id = saved["profile_id"]
            assert first_id == saved["default_profile_id"]
            assert saved["api_base_url"] == "http://localhost:9900/v1"
            assert saved["profiles"][0]["api_key_env"] == "WORK_MODEL_KEY"
            assert saved["profiles"][0]["models"] == ["model-other", "model-a"]
            assert saved["default_model"] == "model-a"
            assert "test-profile-secret" not in json.dumps(saved)
            ws.send_json({"type": "select_profile", "profile_id": first_id, "model": "unknown"})
            assert ws.receive_json()["type"] == "session_error"
            ws.send_json({"type": "select_profile", "profile_id": first_id, "model": "model-other"})
            switched = ws.receive_json()
            assert switched["model"] == "model-other"
            assert switched["profile_current"] is True
            assert switched["default_model"] == "model-a"
            ws.send_json({"type": "user_message", "text": "第一轮"})
            assert ws.receive_json()["text"] == "收到。"
            completed = ws.receive_json()
            session_id = completed["id"]
            assert completed["usage"] == {
                "input_tokens": 40, "output_tokens": 8, "total_tokens": 48,
                "cached_input_tokens": 15, "cache_reported_input_tokens": 40, "reported_calls": 1,
            }

            ws.send_json({
                "type": "save_profile", "name": "本地", "provider": "openai",
                "model": "model-b", "base_url": "http://localhost:11434/v1",
            })
            local = ws.receive_json()
            second_id = local["profile_id"]
            assert local["id"] == session_id
            assert local["default_profile_id"] == first_id
            ws.send_json({"type": "user_message", "text": "第二轮"})
            assert ws.receive_json()["text"] == "收到。"
            assert ws.receive_json()["id"] == session_id
            ws.send_json({"type": "select_profile", "profile_id": first_id})
            assert ws.receive_json()["profile_id"] == first_id
            ws.send_json({"type": "select_profile", "profile_id": second_id})
            assert ws.receive_json()["profile_id"] == second_id

            ws.send_json({
                "type": "save_profile", "name": "错误地址", "provider": "openai",
                "model": "model-b", "base_url": "http://user:sample@localhost:11434/v1",
            })
            assert ws.receive_json()["type"] == "session_error"

    assert factory_calls[0][0] == {
        "provider_name": "openai", "model": "model-other",
        "base_url": "http://localhost:9900/v1", "api_key": "test-profile-secret",
    }
    assert factory_calls[1][0]["api_key"] == "not-required"
    assert factory_calls[1][0]["base_url"] == "http://localhost:11434/v1"
    assert [message.content for message in factory_calls[1][1].calls[0]] == ["第一轮", "收到。", "第二轮"]
    assert b"test-profile-secret" not in (tmp_path / ".gamedevharness" / "sessions.sqlite3").read_bytes()

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            restored = ws.receive_json()
            assert restored["profile_id"] == first_id
            assert restored["profile_current"] is True
            assert restored["model"] == "model-a"
            assert restored["api_base_url"] == "http://localhost:9900/v1"
            assert len(restored["profiles"]) == 2
            ws.send_json({"type": "open_session", "id": session_id})
            reopened = ws.receive_json()
            assert reopened["profile_id"] == second_id
            assert reopened["base_url"] == "http://localhost:11434/v1"
            assert reopened["api_base_url"] == "http://localhost:11434/v1"
            assert reopened["transcript"][-1]["usage"] == completed["usage"]


def test_desktop_model_profiles_migrate_existing_database(tmp_path: Path) -> None:
    import sqlite3
    from contextlib import closing

    from fastapi.testclient import TestClient
    from harness.desktop.server import create_app

    data_dir = tmp_path / ".harness"
    data_dir.mkdir()
    with closing(sqlite3.connect(data_dir / "sessions.sqlite3")) as db, db:
        db.execute("CREATE TABLE model_defaults (id INTEGER PRIMARY KEY, provider TEXT, model TEXT)")
        db.execute("INSERT INTO model_defaults VALUES (1, 'anthropic', 'legacy-model')")

    with TestClient(create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            info = ws.receive_json()
            assert info["provider"] == "anthropic"
            assert info["model"] == "legacy-model"
            assert info["profiles"] == []
            assert Path(info["data_path"]) == tmp_path / ".gamedevharness" / "sessions.sqlite3"
    assert not data_dir.exists()


def test_model_catalog_and_saved_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    import httpx
    from fastapi.testclient import TestClient
    from harness.desktop import server
    from harness.desktop import model_catalog

    if os.name != "nt":
        pytest.skip("Direct key persistence uses Windows DPAPI")

    def model_endpoint(request):
        assert request.headers["Authorization"] == "Bearer test-catalog-key"
        if request.url.path == "/v1/chat/completions":
            return httpx.Response(200, json={"choices": [{"message": {"content": "Hello"}}]})
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json={"data": [{"id": "z-model"}, {"id": "a-model"}, {"id": "a-model"}]})

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        model_catalog.httpx, "AsyncClient",
        lambda **kwargs: async_client(transport=httpx.MockTransport(model_endpoint), **kwargs),
    )
    connection = {"provider": "openai", "base_url": "http://localhost:9090/v1"}
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        response = client.post("/api/models", json={**connection, "api_key": "test-catalog-key"})
        assert response.json() == {"models": ["a-model", "z-model"]}
        rejected = client.post("/api/models", json=connection, headers={"Origin": "https://example.com"})
        assert rejected.status_code == 403
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({
                "type": "save_profile", "name": "Catalog", "model": "a-model",
                "api_key": "test-catalog-key", **connection,
            })
            saved = ws.receive_json()
            assert saved["has_saved_key"] is True
            assert saved["saved_key_hint"] == "tes••••-key"
            assert saved["profiles"][0]["saved_key_hint"] == "tes••••-key"
            assert "test-catalog-key" not in str(saved)
            assert "encrypted_key" not in saved
            assert "encrypted_key" not in saved["profiles"][0]
            profile_id = saved["profile_id"]

    assert b"test-catalog-key" not in (tmp_path / ".gamedevharness" / "sessions.sqlite3").read_bytes()
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        response = client.post("/api/models", json={**connection, "profile_id": profile_id})
        assert response.json() == {"models": ["a-model", "z-model"]}
        response = client.post("/api/models/check", json={
            **connection, "profile_id": profile_id, "kind": "connectivity", "model": "a-model",
        })
        assert response.json()["passed"] is True
        response = client.post("/api/models", json={
            **connection, "profile_id": profile_id, "base_url": "http://localhost:9091/v1",
        })
        assert response.status_code == 400
        assert "已变更" in response.json()["error"]


@pytest.mark.parametrize(("provider", "path", "header", "key"), [
    ("openai", "/v1/chat/completions", "Authorization", "Bearer test-key"),
    ("anthropic", "/v1/messages", "x-api-key", "test-key"),
    ("gemini", "/v1beta/models/test-model:generateContent", "x-goog-api-key", "test-key"),
])
def test_desktop_model_checks(tmp_path, monkeypatch, provider, path, header, key):
    import json
    from base64 import b64decode

    import httpx
    from fastapi.testclient import TestClient
    from harness.desktop import model_checks, server

    monkeypatch.setattr(model_checks.secrets, "randbelow", lambda limit: 1345)
    replies = iter(["Hello", "2345", "4321", "", httpx.Response(401, text="test-key"), None])

    def model_endpoint(request):
        assert request.method == "POST"
        assert request.url.path == path
        assert request.headers[header] == key
        assert request.headers["content-type"] == "application/json"
        body = json.loads(request.content)
        reply = next(replies)
        if reply is None:
            raise httpx.ReadTimeout("timed out", request=request)
        if isinstance(reply, httpx.Response):
            return reply

        if provider == "openai":
            assert body["model"] == "test-model"
            assert body["reasoning_effort"] == "high"
            parts = body["messages"][0]["content"]
            if isinstance(parts, list):
                assert parts[1]["type"] == "image_url"
                prefix, image = parts[1]["image_url"]["url"].split(",", 1)
                assert prefix == "data:image/png;base64"
                prompt = parts[0]["text"]
            else:
                prompt, image = parts, ""
            response = {"choices": [{"message": {"content": reply}}]}
        elif provider == "anthropic":
            assert body["model"] == "test-model"
            assert request.headers["anthropic-version"]
            parts = body["messages"][0]["content"]
            prompt = parts[0]["text"]
            image = parts[1]["source"]["data"] if len(parts) > 1 else ""
            response = {"content": [{"type": "text", "text": reply}]}
        else:
            parts = body["contents"][0]["parts"]
            prompt = parts[0]["text"]
            image = parts[1]["inlineData"]["data"] if len(parts) > 1 else ""
            response = {"candidates": [{"content": {"parts": [{"text": reply}]}}]}

        if reply in ("2345", "4321"):
            assert b64decode(image).startswith(b"\x89PNG\r\n\x1a\n")
            assert "2345" not in prompt
        else:
            assert not image
        return httpx.Response(200, json=response)

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        model_checks.httpx, "AsyncClient",
        lambda **kwargs: async_client(transport=httpx.MockTransport(model_endpoint), **kwargs),
    )
    url = "/api/models/check"
    base_url = "http://localhost:9090/v1" if provider == "openai" else "http://localhost:9090"
    payload = {"provider": provider, "base_url": base_url, "api_key": "test-key", "model": "test-model"}
    if provider == "openai":
        payload["reasoning_effort"] = "high"
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        assert client.post(url, json=payload).status_code == 400
        assert client.post(url, json={**payload, "kind": "vision", "model": " "}).status_code == 400
        denied = client.post(url, json={**payload, "kind": "vision"}, headers={"Origin": "https://example.com"})
        assert denied.status_code == 403
        for kind, passed, message in (
            ("connectivity", True, "已返回文本"),
            ("vision", True, "正确读出"),
            ("vision", False, "未正确读出"),
            ("connectivity", False, "未给出文本"),
        ):
            response = client.post(url, json={**payload, "kind": kind})
            assert response.status_code == 200
            assert response.json()["passed"] is passed
            assert message in response.json()["message"]
        rejected = client.post(url, json={**payload, "kind": "connectivity"})
        assert rejected.status_code == 400
        assert "HTTP 401" in rejected.json()["error"]
        assert "test-key" not in rejected.text
        timeout = client.post(url, json={**payload, "kind": "connectivity"})
        assert timeout.status_code == 504
        assert "超时" in timeout.json()["error"]


def test_desktop_vision_badges_follow_the_tested_connection_and_model(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    passed = True

    async def check_model(connection, model, *, vision, entered_key, reasoning_effort=None):
        return {"passed": passed, "message": "mock"}

    monkeypatch.setattr(server, "check_model", check_model)
    connection = {"provider": "openai", "base_url": "http://localhost:9900/v1"}
    draft = {**connection, "type": "save_profile", "name": "网关", "model": "a", "models": ["a", "b"]}
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        def check(model, *, kind="vision", **fields):
            response = client.post("/api/models/check", json={**connection, "model": model, "kind": kind, **fields})
            assert response.status_code == 200
            return response.json()

        proof = check("a")["vision_proof"]
        assert "vision_proof" not in check("b", kind="connectivity")
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({**draft, "vision_proofs": {"a": proof, "b": proof}})
            profile = ws.receive_json()["profiles"][0]
            assert profile["vision_models"] == ["a"]
            profile_id = profile["id"]

            assert check("b", profile_id=profile_id)["vision_saved"] is True
            ws.send_json({"type": "new_session"})
            assert ws.receive_json()["profiles"][0]["vision_models"] == ["a", "b"]

            passed = False
            assert check("a", profile_id=profile_id)["vision_saved"] is True
            ws.send_json({**draft, "profile_id": profile_id, "name": "改名"})
            assert ws.receive_json()["profiles"][0]["vision_models"] == ["b"]

            ws.send_json({**draft, "profile_id": profile_id, "base_url": "http://localhost:9910/v1",
                          "vision_proofs": {"a": proof}})
            assert ws.receive_json()["profiles"][0]["vision_models"] == []

            passed = True
            assert check("a", profile_id=profile_id, base_url="http://localhost:9910/v1")["vision_saved"] is True

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["profiles"][0]["vision_models"] == ["a"]


def test_desktop_attachments_survive_checkpoint_and_model_switch(tmp_path, monkeypatch):
    from base64 import b64encode
    from io import BytesIO

    from fastapi.testclient import TestClient
    from PIL import Image
    from harness.core.provider import AnthropicProvider, OpenAIProvider
    from harness.desktop import server

    provider = MockProvider([])
    monkeypatch.setattr(server, "create_provider", lambda **_: provider)

    async def check_model(*args, **kwargs):
        return {"passed": True, "message": "mock"}

    monkeypatch.setattr(server, "check_model", check_model)
    image_bytes = BytesIO()
    Image.new("RGB", (2, 2)).save(image_bytes, format="PNG")
    image = {"name": "截图.png", "media_type": "image/png", "data": b64encode(image_bytes.getvalue()).decode()}
    log = {"name": "运行.log", "media_type": "text/plain", "data": "错误 <script>alert(1)</script>"}
    connection = {"provider": "openai", "base_url": "http://localhost:9900/v1"}
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        proof = client.post("/api/models/check", json={**connection, "model": "vision", "kind": "vision"}).json()
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({
                **connection, "type": "save_profile", "name": "网关", "model": "vision",
                "models": ["vision", "text"], "vision_proofs": {"vision": proof["vision_proof"]},
            })
            config = ws.receive_json()
            assert config["vision_enabled"]
            ws.send_json({"type": "user_message", "attachments": [{**image, "data": b64encode(b"fake").decode()}]})
            assert ws.receive_json()["type"] == "error"
            assert not provider.calls

            ws.send_json({"type": "user_message", "attachments": [image, log], "checkpoint_updates": True})
            checkpoint = ws.receive_json()
            assert checkpoint["type"] == "checkpoint_started"
            assert checkpoint["message"]["text"] == ""
            assert checkpoint["message"]["attachments"][0]["data"] == image["data"]
            assert ws.receive_json()["can_resume"]
            session_id = checkpoint["id"]

        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "open_session", "id": session_id})
            history = ws.receive_json()
            assert history["transcript"][0]["attachments"][1]["data"] == log["data"]
            assert history["can_resume"]
            provider._responses.append(ModelResponse(content="已读取附件"))
            ws.send_json({"type": "resume_run"})
            assert ws.receive_json()["type"] == "text_delta"
            assert ws.receive_json()["type"] == "run_complete"
            request = provider.calls[-1]
            parts = OpenAIProvider._to_openai_messages(request, "")[-1]["content"]
            assert parts[0]["image_url"]["url"] == "data:image/png;base64," + image["data"]
            assert log["data"] in parts[1]["text"]
            blocks = AnthropicProvider._to_anthropic_messages(request)[-1]["content"]
            assert blocks[0]["source"]["data"] == image["data"]
            assert log["data"] in blocks[1]["text"]

            ws.send_json({"type": "select_profile", "profile_id": config["profile_id"], "model": "text"})
            assert not ws.receive_json()["vision_enabled"]
            ws.send_json({"type": "user_message", "attachments": [image]})
            assert "测试识图" in ws.receive_json()["error"]
            provider._responses.append(ModelResponse(content="收到"))
            ws.send_json({"type": "user_message", "text": "继续分析"})
            assert ws.receive_json()["type"] == "text_delta"
            assert ws.receive_json()["type"] == "run_complete"
            earlier = next(message for message in provider.calls[-1] if message.role == "user")
            assert "截图.png" in earlier.content
            assert [part.data for part in earlier.attachments] == [log["data"]]

            ws.send_json({"type": "open_session", "id": session_id})
            assert ws.receive_json()["transcript"][0]["attachments"][0]["data"] == image["data"]


def test_desktop_agents_isolate_runtime_and_restore_local_sessions(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    requests = []
    opened_directories = []
    monkeypatch.setattr(server, "open_directory", opened_directories.append)

    class RecordingProvider(ModelProvider):
        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            requests.append((self.model, messages[-1].content, system_prompt, {tool.name for tool in tools}))
            if messages[-1].content == "读取私有 Skill":
                return ModelResponse(tool_calls=[
                    ToolCall(id="skill", name="read_agent_skill", arguments={"name": "agent-only"}),
                ])
            return ModelResponse(content="完成")

    monkeypatch.setattr(server, "create_provider", lambda **kwargs: RecordingProvider(kwargs["model"]))
    work = tmp_path / "shared work"
    work.mkdir()

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            initial = ws.receive_json()
            assert initial["agent_id"] == ""
            assert initial["workspace"] == ""
            assert initial["skill_pool"] == ["blender-modeling", "gamedevharness-support", "unity-development"]
            blender_description = initial["skill_pool_descriptions"]["blender-modeling"]
            assert "Blender" in blender_description
            support_description = initial["skill_pool_descriptions"]["gamedevharness-support"]
            assert "GameDevHarness" in support_description
            unity_description = initial["skill_pool_descriptions"]["unity-development"]
            assert "Unity" in unity_description
            pool_names = ["agent-only", "blender-modeling", "gamedevharness-support", "unity-development"]
            pool_descriptions = {
                "agent-only": "A private skill for this Agent.",
                "blender-modeling": blender_description,
                "gamedevharness-support": support_description,
                "unity-development": unity_description,
            }
            ws.send_json({"type": "open_skill_directory", "target": "pool"})
            assert ws.receive_json()["type"] == "skill_directory_opened"
            assert opened_directories[-1] == Path(initial["data_path"]).parent / "skill-pool"
            assert opened_directories[-1].is_dir()
            ws.send_json({"type": "open_skill_directory", "target": str(work)})
            assert ws.receive_json()["type"] == "session_error"

            ws.send_json({"type": "install_pool_skill", "source": str(work)})
            assert "SKILL.md" in ws.receive_json()["error"]
            skill_folder = work / "agent-only"
            skill_folder.mkdir()
            manifest = "---\nname: agent-only\ndescription: >-\n  A private skill\n  for this Agent.\n---\nA-only skill body"
            (skill_folder / "SKILL.md").write_text(manifest, encoding="utf-8-sig")
            (skill_folder / "references").mkdir()
            (skill_folder / "references" / "notes.md").write_text("Supporting file", encoding="utf-8")
            ws.send_json({"type": "install_pool_skill", "source": str(skill_folder)})
            assert ws.receive_json() == {
                "type": "skill_pool_updated", "skills": pool_names,
                "descriptions": pool_descriptions,
            }
            ws.send_json({"type": "install_pool_skill", "source": str(skill_folder)})
            assert "同名技能" in ws.receive_json()["error"]
            (skill_folder / "SKILL.md").write_text("Source changed", encoding="utf-8")

            ws.send_json({"type": "save_profile", "name": "渠道", "provider": "openai",
                          "model": "general", "models": ["general", "specialist"], "make_default": True})
            profile_id = ws.receive_json()["profile_id"]
            ws.send_json({"type": "create_agent", "name": "研发", "parent": str(tmp_path)})
            first = ws.receive_json()
            first_id = first["agent_id"]
            folder = Path(first["agent"]["folder"])
            assert Path(first["data_path"]) == folder / "sessions.sqlite3"
            assert first["sessions"] == [] and first["workspace"] == ""
            assert Path(first["agent"]["memory_directory"]) == folder / "memory"
            assert first["skill_pool"] == pool_names
            assert first["skill_pool_descriptions"] == pool_descriptions
            assert first["agent"]["skills"] == []
            for kind, expected in (("agent", folder), ("agent_skills", folder / "skills")):
                ws.send_json({"type": "open_skill_directory", "target": kind})
                assert ws.receive_json()["type"] == "skill_directory_opened"
                assert opened_directories[-1] == expected
            ws.send_json({"type": "user_message", "text": "试用", "skills": ["agent-only"]})
            assert ws.receive_json()["type"] == "error"
            assert not requests
            ws.send_json({"type": "import_agent_skill", "name": str(work)})
            assert "从技能池选择" in ws.receive_json()["error"]
            ws.send_json({"type": "import_agent_skill", "name": "agent-only"})
            installed_agent = ws.receive_json()["agent"]
            assert installed_agent["skills"] == ["agent-only"]
            assert installed_agent["skill_descriptions"] == {"agent-only": "A private skill for this Agent."}
            copied = folder / "skills" / "agent-only"
            assert (copied / "references" / "notes.md").read_text(encoding="utf-8") == "Supporting file"
            ws.send_json({"type": "import_agent_skill", "name": "agent-only"})
            assert "同名技能" in ws.receive_json()["error"]
            ws.send_json({"type": "save_agent", "instructions": "A-only instructions",
                          "default": [profile_id, "specialist"]})
            assert ws.receive_json()["agent"]["memory"] == ""
            ws.send_json({"type": "save_agent", "memory": "A-only memory"})
            saved = ws.receive_json()["agent"]
            assert saved["instructions"] == "A-only instructions"
            assert saved["default_model"] == "specialist"
            ws.send_json({"type": "new_session"})
            assert ws.receive_json()["model"] == "specialist"

            ws.send_json({"type": "user_message", "text": "读取私有 Skill", "skills": ["agent-only"]})
            assert ws.receive_json()["type"] == "tool_call"
            assert ws.receive_json()["content"] == manifest
            assert ws.receive_json()["text"] == "完成"
            first_session = ws.receive_json()["id"]
            assert "read_agent_skill" in requests[0][3]
            assert "read_file" not in requests[0][3]
            assert "A-only skill body" in requests[0][2]

            ws.send_json({"type": "user_message", "text": f'在 "{work}" 里继续'})
            changed = ws.receive_json()
            assert changed["type"] == "workspace_updated" and changed["workspace"] == str(work)
            assert changed["conversation_id"] == first_session
            assert ws.receive_json()["text"] == "完成"
            assert ws.receive_json()["id"] == first_session
            assert "read_file" in requests[-1][3]
            assert "A-only skill body" not in requests[-1][2]
            assert "A-only instructions" in requests[-1][2] and "A-only memory" in requests[-1][2]
            ws.send_json({"type": "set_workspace", "workspace": str(folder)})
            assert ws.receive_json()["type"] == "session_error"

            ws.send_json({"type": "create_agent", "name": "策划", "parent": str(tmp_path)})
            second = ws.receive_json()
            assert second["agent_id"] != first_id
            assert second["sessions"] == []
            assert second["model"] == "general"
            assert second["agent"]["skills"] == []
            assert second["skill_pool"] == pool_names
            ws.send_json({"type": "open_session", "id": first_session})
            assert ws.receive_json()["type"] == "session_error"
            ws.send_json({"type": "user_message", "text": "聊产品"})
            assert ws.receive_json()["text"] == "完成"
            assert ws.receive_json()["type"] == "run_complete"
            assert "A-only" not in requests[-1][2] and "agent-only" not in requests[-1][2]
            assert requests[-1][3] == set()

            ws.send_json({"type": "import_agent_skill", "name": "agent-only"})
            assert ws.receive_json()["agent"]["skills"] == ["agent-only"]
            second_skill = Path(second["agent"]["folder"]) / "skills" / "agent-only"
            ws.send_json({"type": "remove_agent_skill", "name": "../" + folder.name})
            assert ws.receive_json()["type"] == "session_error"
            assert second_skill.is_dir()
            ws.send_json({"type": "remove_agent_skill", "name": "agent-only"})
            after_removal = ws.receive_json()
            assert after_removal["agent"]["skills"] == []
            assert after_removal["skill_pool"] == pool_names
            assert not second_skill.exists()
            assert copied.is_dir()

            ws.send_json({"type": "select_agent", "id": ""})
            assert ws.receive_json()["sessions"] == []
            ws.send_json({"type": "select_agent", "id": first_id})
            assert ws.receive_json()["agent_id"] == first_id

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            returned = ws.receive_json()
            assert returned["agent_id"] == first_id
            assert returned["skill_pool"] == pool_names
            assert returned["sessions"][0]["id"] == first_session
            ws.send_json({"type": "open_session", "id": first_session})
            restored = ws.receive_json()
            assert restored["workspace"] == str(work)
            assert restored["transcript"][0]["skills"] == ["agent-only"]
            assert restored["transcript"][-1]["type"] == "run_complete"
            ws.send_json({"type": "new_session"})
            assert ws.receive_json()["workspace"] == ""


def test_desktop_builtin_support_skill_installs_and_loads_its_guide(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    class SupportProvider(ModelProvider):
        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            tool_names = {tool.name for tool in tools}
            if "read_gamedevharness_support" in tool_names:
                assert tool_names == {"read_gamedevharness_support"}
                assert "For questions about using or troubleshooting the GameDevHarness desktop app" in system_prompt
                if messages[-1].content == "你好":
                    return ModelResponse(content="你好")
                if messages[-1].role == "user":
                    return ModelResponse(tool_calls=[ToolCall(
                        id="builtin-guide", name="read_gamedevharness_support", arguments={},
                    )])
                assert "# GameDevHarness 产品客服" in messages[-1].content
                assert "添加所选模型" in messages[-1].content
                return ModelResponse(content="一个配置档案可以保存多个模型。")

            assert tool_names == {"read_agent_skill"}
            assert "# GameDevHarness 产品客服" in system_prompt
            if messages[-1].role == "user":
                return ModelResponse(tool_calls=[ToolCall(
                    id="guide", name="read_agent_skill",
                    arguments={"name": "gamedevharness-support", "file": "references/desktop-guide.md"},
                )])
            return ModelResponse(content="一个配置档案可以保存多个模型。")

    monkeypatch.setattr(server, "create_provider", lambda **kwargs: SupportProvider(kwargs["model"]))
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            initial = ws.receive_json()
            assert initial["agents"][0] == {"id": "", "name": "默认 Agent"}
            ws.send_json({"type": "user_message", "text": "你好"})
            assert ws.receive_json()["text"] == "你好"
            assert ws.receive_json()["type"] == "run_complete"
            ws.send_json({"type": "user_message", "text": "怎么配置多个模型？"})
            assert ws.receive_json()["type"] == "tool_call"
            guide = ws.receive_json()["content"]
            assert "添加所选模型" in guide
            assert "**默认 Agent** 使用会话权限" in guide
            assert "「设置 → 权限」" in guide
            assert "**自建 Agent** 可从侧栏的「配置 → 运行权限」" in guide
            assert "多个模型" in ws.receive_json()["text"]
            assert ws.receive_json()["type"] == "run_complete"
            pooled = Path(initial["data_path"]).parent / "skill-pool" / "gamedevharness-support"
            ws.send_json({"type": "create_agent", "name": "客服", "parent": str(tmp_path)})
            agent = ws.receive_json()["agent"]
            assert agent["skills"] == []
            ws.send_json({"type": "import_agent_skill", "name": "gamedevharness-support"})
            assert ws.receive_json()["agent"]["skills"] == ["gamedevharness-support"]
            ws.send_json({"type": "user_message", "text": "怎么配置多个模型？", "skills": ["gamedevharness-support"]})
            assert ws.receive_json()["type"] == "tool_call"
            assert "添加所选模型" in ws.receive_json()["content"]
            assert "多个模型" in ws.receive_json()["text"]
            assert ws.receive_json()["type"] == "run_complete"

    manifest = pooled / "SKILL.md"
    manifest.write_text("用户自己的客服技能", encoding="utf-8")
    server.create_app(default_workspace=tmp_path)
    assert manifest.read_text(encoding="utf-8") == "用户自己的客服技能"
    agent_manifest = Path(agent["folder"]) / "skills" / "gamedevharness-support" / "SKILL.md"
    assert "# GameDevHarness 产品客服" in agent_manifest.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_desktop_memory_skill_appends_notes_for_the_current_agent(tmp_path, monkeypatch):
    from harness.desktop import server
    from harness.desktop.agents import AgentLibrary
    from harness.desktop.sessions import Session

    library = AgentLibrary(tmp_path / "agents.sqlite3")
    active = library.create("Unity", tmp_path.resolve())
    other = library.create("Writer", tmp_path.resolve())
    active.write_text("memory/notes.md", "Manually entered note")
    active.write_text("skills/agent-memory/SKILL.md", "Memory skill fixture")
    monkeypatch.setattr(server, "create_provider", lambda **kwargs: MockProvider([]))

    def build(agent):
        return server.build_session_loop(
            Session(provider="openai", model="test"), False, None,
            data_dir=tmp_path, agent=agent, private_roots=(active.folder, other.folder),
        )

    loop = build(active)
    tool = loop.registry.get("remember_agent_note")
    assert tool is not None
    assert loop.policy.requires_approval(tool.risk_level)
    note = "Add Chinese comments to key C# methods."
    call = ToolCall(id="memory", name="remember_agent_note", arguments={"note": note})
    assert not (await loop.registry.execute(call)).is_error
    assert not (await loop.registry.execute(call)).is_error
    assert active.read_text("memory/notes.md") == f"Manually entered note\n- {note}\n"
    bad_call = call.model_copy(update={"arguments": {"note": note, "path": str(other.folder)}})
    assert (await loop.registry.execute(bad_call)).is_error
    assert note in build(active).context.system_prompt
    other_loop = build(other)
    assert other_loop.registry.get("remember_agent_note") is None
    assert note not in other_loop.context.system_prompt
    assert other.read_text("memory/notes.md") == ""


def test_desktop_storage_rename_restores_nested_and_external_agents(tmp_path):
    from fastapi.testclient import TestClient
    from harness.desktop.agents import AgentLibrary
    from harness.desktop.server import create_app
    from harness.desktop.sessions import Session, SessionStore

    legacy = tmp_path / ".harness"
    store = SessionStore(legacy / "sessions.sqlite3")
    store.initialize()
    library = AgentLibrary(store.path)
    nested_parent = legacy / "agents"
    nested_parent.mkdir()
    nested = library.create("Nested", nested_parent)
    external = library.create("External", tmp_path)
    library.activate(nested.id)
    saved = nested.session_store.save(Session(provider="openai", model="legacy", title="saved"))
    nested.write_text("memory/notes.md", "keep this memory")
    renamed = tmp_path / ".gamedevharness"

    for _ in range(2):
        with TestClient(create_app(default_workspace=tmp_path)) as client:
            with client.websocket_connect("/ws") as ws:
                info = ws.receive_json()
                assert info["agent_id"] == nested.id
                assert info["agent"]["memory"] == "keep this memory"
                assert Path(info["agent"]["folder"]) == renamed / "agents" / "Nested"
                assert info["sessions"][0]["id"] == saved.id
                ws.send_json({"type": "select_agent", "id": external.id})
                assert Path(ws.receive_json()["agent"]["folder"]) == external.folder
                ws.send_json({"type": "select_agent", "id": nested.id})
                assert ws.receive_json()["agent_id"] == nested.id

    assert not legacy.exists()
    assert (renamed / "sessions.sqlite3").is_file()


def test_windowed_upgrade_from_harnesswk_localappdata_migrates_cleanly(tmp_path, monkeypatch):
    import sys

    from fastapi.testclient import TestClient
    from harness.desktop import app as desktop_app
    from harness.desktop.agents import AgentLibrary
    from harness.desktop.server import create_app
    from harness.desktop.sessions import Session, SessionStore

    fake_local = tmp_path / "localappdata"
    legacy_root = fake_local / "HarnessWK" / ".harnesswk"
    legacy_root.mkdir(parents=True)
    store = SessionStore(legacy_root / "sessions.sqlite3")
    store.initialize()
    library = AgentLibrary(store.path)
    nested_parent = legacy_root / "agents"
    nested_parent.mkdir()
    unity_agent = library.create("UnityAgent", nested_parent)
    library.activate(unity_agent.id)
    saved = unity_agent.session_store.save(Session(provider="openai", model="gpt-5", title="old-session"))

    # Case 1: Fresh windowed launch (sys.stdout/stderr are None like PyInstaller console=False)
    fake_exe_dir = tmp_path / "dist"
    fake_exe_dir.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe_dir / "GameDevHarness.exe"))
    monkeypatch.setenv("LOCALAPPDATA", str(fake_local))
    monkeypatch.delenv("GAMEDEVHARNESS_DATA_DIR", raising=False)
    monkeypatch.delenv("HARNESSWK_DATA_DIR", raising=False)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    workspace_root = desktop_app.resolve_default_workspace(None)
    assert workspace_root == (fake_local / "GameDevHarness").resolve()
    desktop_app._configure_windowed_streams(workspace_root)
    try:
        with TestClient(create_app(default_workspace=workspace_root)) as client:
            with client.websocket_connect("/ws") as ws:
                info = ws.receive_json()
                assert info["agent_id"] == unity_agent.id
                assert Path(info["agent"]["folder"]) == workspace_root / ".gamedevharness" / "agents" / "UnityAgent"
                assert info["sessions"][0]["id"] == saved.id
    finally:
        if sys.stdout is not None:
            sys.stdout.close()

    assert (workspace_root / ".gamedevharness" / "desktop.log").is_file()
    assert not (workspace_root / ".harnesswk").exists()

    # Case 2: Self-heal if a stray desktop.log-only .gamedevharness already exists beside .harnesswk
    broken_ws = tmp_path / "stray_ws"
    stray_legacy = broken_ws / ".harnesswk"
    stray_legacy.mkdir(parents=True)
    SessionStore(stray_legacy / "sessions.sqlite3").initialize()
    stray_new = broken_ws / ".gamedevharness"
    stray_new.mkdir()
    (stray_new / "desktop.log").write_text("earlier log\n", encoding="utf-8")

    with TestClient(create_app(default_workspace=broken_ws)) as client:
        assert client.get("/api/health").status_code == 200
    assert (broken_ws / ".gamedevharness" / "sessions.sqlite3").is_file()
    assert "earlier log" in (broken_ws / ".gamedevharness" / "desktop.log").read_text(encoding="utf-8")
    assert not stray_legacy.exists()


@pytest.mark.asyncio
async def test_trace_review_records_skills_approvals_latency_and_error(tmp_path: Path) -> None:
    from harness.desktop.trace_review import trace_review

    policy = SafetyPolicy(workspace_root=tmp_path, auto_approve_read=True, auto_approve_write=False)
    registry = ToolRegistry()
    register_fs_tools(registry, policy)
    context = ContextManager(system_prompt="test")
    trace = TraceLogger(trace_dir=tmp_path / "traces", session_id="trace_sess")

    decisions = {"write_file": False}

    def approve(tc: ToolCall, _risk: str) -> bool:
        return decisions.get(tc.name, True)

    provider = MockProvider(
        responses=[
            ModelResponse(
                content="",
                tool_calls=[
                    ToolCall(id="c_read", name="list_dir", arguments={"path": "."}),
                    ToolCall(id="c_write", name="write_file", arguments={"path": "a.txt", "content": "hi"}),
                ],
                usage=Usage(input_tokens=12, output_tokens=6, total_tokens=18),
            ),
            ModelResponse(
                content="Write was denied.",
                tool_calls=[],
                usage=Usage(input_tokens=20, output_tokens=5, total_tokens=25),
            ),
        ]
    )

    loop = AgentLoop(
        provider=provider,
        context=context,
        registry=registry,
        policy=policy,
        trace=trace,
        approval_callback=approve,
    )
    events = [ev async for ev in loop.run("Check dir and write file", skills=["unity-development"])]
    assert any(isinstance(ev, RunCompleteEvent) for ev in events)

    review = trace_review(trace.file_path)
    assert len(review["runs"]) == 1
    detail = review["detail"]
    assert detail["status"] == "completed"
    assert detail["skills"] == ["unity-development"]
    assert detail["total_tokens"] == 43
    assert len(detail["turns"]) == 2
    tools = detail["turns"][0]["tools"]
    assert [(t["name"], t["approval"], t["is_error"]) for t in tools] == [
        ("list_dir", "auto", False),
        ("write_file", "denied", True),
    ]


def test_desktop_trace_review_websocket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop import server

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(
        server,
        "create_provider",
        lambda **kwargs: MockProvider([ModelResponse(content="ok", usage=Usage(input_tokens=5, output_tokens=3, total_tokens=8))]),
    )
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            info = ws.receive_json()
            conv_id = info["conversation_id"]
            ws.send_json({"type": "user_message", "text": "hello trace"})
            while True:
                ev = ws.receive_json()
                if ev["type"] == "run_complete":
                    break
            ws.send_json({"type": "trace_review", "conversation_id": conv_id, "request_id": 7})
            tr = ws.receive_json()
            assert tr["type"] == "trace_review"
            assert tr["request_id"] == 7
            assert len(tr["runs"]) == 1
            assert tr["detail"]["title"] == "hello trace"
            assert tr["detail"]["status"] == "completed"
            assert tr["detail"]["total_tokens"] == 8


def test_memory_entries_crud_sync_and_relevance_search(tmp_path: Path) -> None:
    from harness.desktop.agents import AGENT_MEMORY_FILE, AgentLibrary
    from harness.desktop.memory import (
        add_memory_entry,
        delete_memory_entry,
        load_memory_entries,
        search_memory_entries,
        sync_memory_from_raw,
        update_memory_entry,
    )

    library = AgentLibrary(tmp_path / "agents.sqlite3")
    agent = library.create("UnityBot", tmp_path)

    e1, created1 = add_memory_entry(
        agent, "编写 C# 脚本时给公开方法加中文注释", source="agent", session_title="Unity 场景调整"
    )
    assert created1
    _, dup = add_memory_entry(agent, "编写 C# 脚本时给公开方法加中文注释", source="manual")
    assert not dup

    e2, _ = add_memory_entry(agent, "默认使用 pytest -q 运行单元测试", source="manual")
    assert "- 编写 C# 脚本时给公开方法加中文注释" in agent.read_text(AGENT_MEMORY_FILE)

    update_memory_entry(agent, e2.id, "默认使用 pytest -q 运行全部单元测试")
    entries = load_memory_entries(agent)
    assert len(entries) == 2
    assert any(e.source == "agent" and e.session_title == "Unity 场景调整" for e in entries)

    hits = search_memory_entries(entries, "C# 中文注释")
    assert hits and hits[0]["id"] == e1.id
    assert hits[0]["score"] > 0

    hits_en = search_memory_entries(entries, "pytest")
    assert hits_en and hits_en[0]["id"] == e2.id

    delete_memory_entry(agent, e1.id)
    assert len(load_memory_entries(agent)) == 1
    assert "中文注释" not in agent.read_text(AGENT_MEMORY_FILE)

    sync_memory_from_raw(agent, "- 默认使用 pytest -q 运行全部单元测试\n- 手工编辑新增条目\n")
    synced = load_memory_entries(agent)
    assert [e.text for e in synced] == ["默认使用 pytest -q 运行全部单元测试", "手工编辑新增条目"]
    assert synced[0].source == "manual"
    assert synced[1].source == "imported"


def test_desktop_memory_management_websocket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop import server

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "create_agent", "name": "记忆助手", "parent": str(tmp_path)})
            created = ws.receive_json()
            assert created["agent"]["memory_entries"] == []

            ws.send_json({"type": "add_memory_entry", "text": "回复尽量简洁，优先给可执行命令"})
            after_add = ws.receive_json()
            entries = after_add["agent"]["memory_entries"]
            assert len(entries) == 1
            entry_id = entries[0]["id"]
            assert entries[0]["source"] == "manual"

            ws.send_json({"type": "update_memory_entry", "id": entry_id, "text": "回复简洁并附可执行命令"})
            after_edit = ws.receive_json()
            assert after_edit["agent"]["memory_entries"][0]["text"] == "回复简洁并附可执行命令"

            ws.send_json({"type": "search_memory", "query": "可执行命令", "request_id": 3})
            search = ws.receive_json()
            assert search["type"] == "memory_search_results"
            assert search["request_id"] == 3
            assert len(search["entries"]) == 1
            assert search["entries"][0]["id"] == entry_id

            ws.send_json({"type": "delete_memory_entry", "id": entry_id})
            after_del = ws.receive_json()
            assert after_del["agent"]["memory_entries"] == []


def test_desktop_static_assets_and_agent_session_management(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop import server
    from harness.desktop.sessions import Session

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    revealed: list[Path] = []
    monkeypatch.setattr(server, "reveal_file", lambda path: revealed.append(path))
    monkeypatch.setattr(
        server,
        "create_provider",
        lambda **kwargs: MockProvider([ModelResponse(content="这里是导出内容", usage=Usage(input_tokens=4, output_tokens=4, total_tokens=8))]),
    )

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        assert client.get("/static/app.css").status_code == 200
        assert client.get("/static/app.js").status_code == 200

        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "create_agent", "name": "AlphaBot", "parent": str(tmp_path)})
            created = ws.receive_json()
            folder_a = Path(created["agent"]["folder"])
            assert folder_a.is_dir()

            ws.send_json({"type": "rename_agent", "name": "BetaBot"})
            renamed = ws.receive_json()
            assert renamed["agent"]["name"] == "BetaBot"

            ws.send_json({"type": "user_message", "text": "帮我查一下 Shader 编译报错"})
            while True:
                ev = ws.receive_json()
                if ev["type"] == "run_complete":
                    sid = ev["id"]
                    break

            ws.send_json({"type": "search_sessions", "query": "Shader", "request_id": 1})
            searched = ws.receive_json()
            assert searched["type"] == "session_search_results"
            assert [s["id"] for s in searched["sessions"]] == [sid]

            ws.send_json({"type": "search_sessions", "query": "不存在的关键词", "request_id": 2})
            empty_search = ws.receive_json()
            assert empty_search["sessions"] == []

            ws.send_json({"type": "export_session", "id": sid})
            exported = ws.receive_json()
            assert exported["type"] == "session_exported"
            assert exported["filename"].endswith(".md")
            exported_path = Path(exported["path"])
            assert exported_path.is_file()
            assert revealed == [exported_path]
            assert "Shader 编译报错" in exported_path.read_text(encoding="utf-8")
            assert "这里是导出内容" in exported["content"]

            # Remove from app only: disk folder must remain
            ws.send_json({"type": "remove_agent", "delete_files": False})
            after_keep = ws.receive_json()
            assert after_keep["agent_id"] == ""
            assert folder_a.is_dir()

            # Create another agent and remove with delete_files=True: disk folder must be deleted
            ws.send_json({"type": "create_agent", "name": "TempBot", "parent": str(tmp_path)})
            temp_created = ws.receive_json()
            folder_b = Path(temp_created["agent"]["folder"])
            assert folder_b.is_dir()
            ws.send_json({"type": "remove_agent", "delete_files": True})
            after_delete = ws.receive_json()
            assert after_delete["agent_id"] == ""
            assert not folder_b.exists()


def test_desktop_delete_model_profile_clears_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop import server

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({
                "type": "save_profile",
                "name": "TempProfile",
                "provider": "openai",
                "base_url": "https://api.example.com/v1",
                "api_key_env": "OPENAI_API_KEY",
                "models": ["gpt-test"],
                "model": "gpt-test",
                "make_default": True,
            })
            saved = ws.receive_json()
            profile_id = saved["profile_id"]
            assert any(p["id"] == profile_id for p in saved["profiles"])
            assert saved["default_profile_id"] == profile_id

            ws.send_json({"type": "create_agent", "name": "ProfileAgent", "parent": str(tmp_path)})
            ws.receive_json()
            ws.send_json({"type": "save_agent", "default": [profile_id, "gpt-test"]})
            with_agent_default = ws.receive_json()
            assert with_agent_default["agent"]["default_profile_id"] == profile_id

            ws.send_json({"type": "delete_profile", "profile_id": profile_id})
            after_del = ws.receive_json()
            assert all(p["id"] != profile_id for p in after_del["profiles"])
            assert after_del["default_profile_id"] is None
            assert after_del["agent"]["default_profile_id"] is None


def test_trace_review_collects_dynamically_loaded_skills(tmp_path: Path) -> None:
    from harness.desktop.trace_review import trace_review

    trace = TraceLogger(trace_dir=tmp_path / "traces", session_id="dyn_skills")
    trace.log("run_start", user_input="Check Unity", model="gpt-test", skills=[])
    trace.log("tool_call", turn=1, tool_call={"id": "c1", "name": "read_agent_skill", "arguments": {"name": "unity-development"}})
    trace.log("tool_call", turn=1, tool_call={"id": "c2", "name": "read_agent_skill", "arguments": {"name": "agent-memory"}})
    trace.log("tool_call", turn=2, tool_call={"id": "c3", "name": "read_agent_skill", "arguments": {"name": "unity-development"}})
    trace.log("run_complete", turns=2, total_usage={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15})

    review = trace_review(trace.file_path)
    assert review["detail"]["skills"] == ["unity-development", "agent-memory"]


def test_desktop_turn1_memory_records_fallback_session_title(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop import server
    from harness.desktop.memory import load_memory_entries

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    class MemoryProvider(ModelProvider):
        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            if messages[-1].role == "user":
                return ModelResponse(tool_calls=[ToolCall(
                    id="mem1", name="remember_agent_note", arguments={"note": "脚本统一放 Assets/Scripts/Demo"},
                )])
            return ModelResponse(content="记住了。")

    monkeypatch.setattr(server, "create_provider", lambda **kwargs: MemoryProvider(model="test"))
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "create_agent", "name": "MemTitleBot", "parent": str(tmp_path)})
            created = ws.receive_json()
            agent_folder = Path(created["agent"]["folder"])
            (agent_folder / "skills" / "agent-memory").mkdir(parents=True, exist_ok=True)
            (agent_folder / "skills" / "agent-memory" / "SKILL.md").write_text("# Memory skill\n", encoding="utf-8")
            ws.send_json({"type": "save_agent", "permissions": {"read_files": True, "write_files": "allow", "shell": "deny"}})
            ws.receive_json()
            ws.send_json({"type": "user_message", "text": "记住我们的脚本目录规范"})
            while True:
                ev = ws.receive_json()
                if ev["type"] == "run_complete":
                    break
            ws.send_json({"type": "inspect_agent"})
            inspected = ws.receive_json()
            entries = inspected["agent"]["memory_entries"]
            assert len(entries) == 1
            assert entries[0]["source"] == "agent"
            assert entries[0]["session_title"] == "记住我们的脚本目录规范"


def test_desktop_skill_version_detection_and_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop import server
    from harness.desktop.agents import skill_digest

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            initial = ws.receive_json()
            assert initial["skill_pool_updates"] == {}

            ws.send_json({"type": "create_agent", "name": "SkillSyncBot", "parent": str(tmp_path)})
            created = ws.receive_json()
            agent_folder = Path(created["agent"]["folder"])
            pool_dir = Path(initial["data_path"]).parent / "skill-pool"

            # Import builtin unity-development into Agent -> initially up to date
            ws.send_json({"type": "import_agent_skill", "name": "unity-development"})
            imported = ws.receive_json()
            assert imported["agent"]["skill_updates"] == {}

            # CRLF difference alone should NOT trigger false update
            agent_unity_md = agent_folder / "skills" / "unity-development" / "SKILL.md"
            original_text = agent_unity_md.read_text(encoding="utf-8")
            agent_unity_md.write_bytes(original_text.replace("\n", "\r\n").encode("utf-8"))
            assert skill_digest(agent_folder / "skills" / "unity-development") == skill_digest(server.BUILTIN_UNITY_SKILL)

            # Simulate both pool and Agent being on an older shipped version
            pool_unity_md = pool_dir / "unity-development" / "SKILL.md"
            pool_unity_md.write_text("# Old Unity Skill\n", encoding="utf-8")
            agent_unity_md.write_text("# Old Unity Skill\n", encoding="utf-8")

            ws.send_json({"type": "inspect_agent"})
            stale = ws.receive_json()
            assert stale["skill_pool_updates"] == {"unity-development": "builtin"}
            assert stale["agent"]["skill_updates"] == {"unity-development": "builtin"}

            # One-click update_agent_skill syncs builtin -> pool -> agent
            ws.send_json({"type": "update_agent_skill", "name": "unity-development"})
            synced = ws.receive_json()
            assert synced["skill_pool_updates"] == {}
            assert synced["agent"]["skill_updates"] == {}
            assert agent_unity_md.read_text(encoding="utf-8") == original_text
            assert pool_unity_md.read_text(encoding="utf-8") == original_text

            # Pool-only builtin update via update_pool_skill
            pool_support_md = pool_dir / "gamedevharness-support" / "SKILL.md"
            pool_support_md.write_text("# Old Support\n", encoding="utf-8")
            ws.send_json({"type": "inspect_agent"})
            assert ws.receive_json()["skill_pool_updates"] == {"gamedevharness-support": "builtin"}
            ws.send_json({"type": "update_pool_skill", "name": "gamedevharness-support"})
            after_pool_sync = ws.receive_json()
            assert after_pool_sync["skill_pool_updates"] == {}
            assert skill_digest(pool_dir / "gamedevharness-support") == skill_digest(server.BUILTIN_SUPPORT_SKILL)

            # Custom pool skill updated in pool -> Agent sees "pool" update and syncs from pool
            custom_src = tmp_path / "custom-skill"
            custom_src.mkdir()
            (custom_src / "SKILL.md").write_text("---\nname: custom-skill\ndescription: v1\n---\nbody v1\n", encoding="utf-8")
            ws.send_json({"type": "install_pool_skill", "source": str(custom_src)})
            assert ws.receive_json()["type"] == "skill_pool_updated"
            ws.send_json({"type": "import_agent_skill", "name": "custom-skill"})
            assert ws.receive_json()["agent"]["skill_updates"] == {}

            (pool_dir / "custom-skill" / "SKILL.md").write_text("---\nname: custom-skill\ndescription: v2\n---\nbody v2\n", encoding="utf-8")
            ws.send_json({"type": "inspect_agent"})
            custom_stale = ws.receive_json()
            assert custom_stale["skill_pool_updates"] == {}
            assert custom_stale["agent"]["skill_updates"] == {"custom-skill": "pool"}

            ws.send_json({"type": "update_agent_skill", "name": "custom-skill"})
            custom_synced = ws.receive_json()
            assert custom_synced["agent"]["skill_updates"] == {}
            assert "body v2" in (agent_folder / "skills" / "custom-skill" / "SKILL.md").read_text(encoding="utf-8")

            # Non-builtin skill cannot use update_pool_skill
            ws.send_json({"type": "update_pool_skill", "name": "custom-skill"})
            assert ws.receive_json()["type"] == "session_error"


def test_desktop_launcher_frozen_defaults_and_relay_args(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    from harness.desktop import app as desktop_app
    from harness.desktop.unity_mcp import unity_connection

    # Dev mode defaults to current directory
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert desktop_app.resolve_default_workspace(None) == Path(".").resolve()
    assert desktop_app.resolve_default_workspace(str(tmp_path)) == tmp_path.resolve()
    assert unity_connection().args != ["--unity-relay"]

    # Frozen mode: LOCALAPPDATA default, legacy HarnessWK data preservation, env overrides, portable mode
    fake_exe_dir = tmp_path / "app"
    fake_exe_dir.mkdir()
    fake_exe = fake_exe_dir / "GameDevHarness.exe"
    fake_local = tmp_path / "localappdata"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    monkeypatch.setenv("LOCALAPPDATA", str(fake_local))
    monkeypatch.delenv("GAMEDEVHARNESS_DATA_DIR", raising=False)
    monkeypatch.delenv("HARNESSWK_DATA_DIR", raising=False)

    assert unity_connection().args == ["--unity-relay"]
    assert desktop_app.resolve_default_workspace(None) == (fake_local / "GameDevHarness").resolve()
    assert (fake_local / "GameDevHarness").is_dir()

    # Upgrading user with existing %LOCALAPPDATA%\HarnessWK\.harnesswk migrates automatically to GameDevHarness
    legacy_local = tmp_path / "localappdata_legacy"
    (legacy_local / "HarnessWK" / ".harnesswk").mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(legacy_local))
    assert desktop_app.resolve_default_workspace(None) == (legacy_local / "GameDevHarness").resolve()
    assert (legacy_local / "GameDevHarness" / ".harnesswk").is_dir()
    assert not (legacy_local / "HarnessWK").exists()

    # Portable mode if .gamedevharness (or legacy .harnesswk) exists beside exe
    (fake_exe_dir / ".gamedevharness").mkdir()
    assert desktop_app.resolve_default_workspace(None) == fake_exe_dir.resolve()

    # Explicit env overrides (legacy HARNESSWK_DATA_DIR and new GAMEDEVHARNESS_DATA_DIR) win over portable/default
    override = tmp_path / "custom-data"
    monkeypatch.setenv("HARNESSWK_DATA_DIR", str(override))
    assert desktop_app.resolve_default_workspace(None) == override.resolve()
    override_new = tmp_path / "custom-data-new"
    monkeypatch.setenv("GAMEDEVHARNESS_DATA_DIR", str(override_new))
    assert desktop_app.resolve_default_workspace(None) == override_new.resolve()


def test_desktop_about_info_and_open_storage_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from harness import __version__
    from harness.desktop import server
    from harness.mcp import unity_relay

    opened: list[Path] = []
    monkeypatch.setattr(server, "open_directory", lambda path: opened.append(path))

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            info = ws.receive_json()
            app_info = info["app_info"]
            assert app_info["name"] == "GameDevHarness"
            assert app_info["version"] == __version__
            assert app_info["runtime"] == "源码模式"
            assert app_info["storage_root"] == str((tmp_path / ".gamedevharness").resolve())
            assert app_info["unity_tool_count"] == len(unity_relay.TOOLS)

            ws.send_json({"type": "open_skill_directory", "target": "storage"})
            reply = ws.receive_json()
            assert reply == {"type": "skill_directory_opened"}
            assert opened == [(tmp_path / ".gamedevharness").resolve()]


def test_desktop_cache_review_websocket_and_analytics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop import server

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    responses = [
        ModelResponse(
            content="",
            tool_calls=[ToolCall(id="c1", name="list_dir", arguments={"path": "."})],
            usage=Usage(input_tokens=1000, output_tokens=50, total_tokens=1050, cached_input_tokens=200),
        ),
        ModelResponse(
            content="first done",
            tool_calls=[],
            usage=Usage(input_tokens=2000, output_tokens=80, total_tokens=2080, cached_input_tokens=1600),
        ),
        ModelResponse(
            content="second done",
            tool_calls=[],
            usage=Usage(input_tokens=2000, output_tokens=60, total_tokens=2060, cached_input_tokens=400),
        ),
    ]
    provider = MockProvider(responses)
    monkeypatch.setattr(server, "create_provider", lambda **kwargs: provider)

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            info = ws.receive_json()
            conv_id = info["conversation_id"]

            ws.send_json({"type": "user_message", "text": "check cache run 1"})
            while ws.receive_json()["type"] != "run_complete":
                pass

            ws.send_json({"type": "user_message", "text": "check cache run 2"})
            while ws.receive_json()["type"] != "run_complete":
                pass

            ws.send_json({"type": "cache_review", "conversation_id": conv_id, "request_id": 11})
            cr = ws.receive_json()
            assert cr["type"] == "cache_review"
            assert cr["request_id"] == 11
            summary = cr["summary"]
            assert summary["total_calls"] == 3
            assert summary["reported_calls"] == 3
            assert summary["cached_tokens"] == 2200
            assert summary["cache_input_tokens"] == 5000
            assert summary["uncached_tokens"] == 2800
            assert summary["hit_rate"] == pytest.approx(0.44)
            assert summary["latest_hit_rate"] == pytest.approx(0.2)
            assert summary["best_hit_rate"] == pytest.approx(0.8)
            assert summary["cache_breaks"] == 1
            assert len(cr["calls"]) == 3
            assert [c["hit_rate"] for c in cr["calls"]] == [pytest.approx(0.2), pytest.approx(0.8), pytest.approx(0.2)]


@pytest.mark.asyncio
async def test_agent_loop_treats_blank_dropped_response_as_recoverable_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from harness.core import loop as loop_mod
    from harness.core.context import ContextManager
    from harness.core.loop import AgentLoop
    from harness.core.types import ErrorEvent, RunCompleteEvent, StatusEvent
    from harness.safety.policy import SafetyPolicy
    from harness.tools.fs import register_fs_tools
    from harness.tools.registry import ToolRegistry

    monkeypatch.setattr(loop_mod, "_TRANSIENT_RETRY_DELAYS", (0.0,))
    (tmp_path / "hello.txt").write_text("hi", encoding="utf-8")
    registry = ToolRegistry()
    policy = SafetyPolicy(tmp_path)
    register_fs_tools(registry, policy)
    context = ContextManager(system_prompt="test", spill_dir=tmp_path / "spill")
    provider = MockProvider([
        ModelResponse(
            content="",
            tool_calls=[ToolCall(id="c1", name="list_dir", arguments={"path": "."})],
            usage=Usage(input_tokens=100, output_tokens=20, total_tokens=120),
        ),
        ModelResponse(content="  ", tool_calls=[], usage=Usage(), stop_reason=""),
        ModelResponse(content="  ", tool_calls=[], usage=Usage(), stop_reason=""),
    ])

    loop = AgentLoop(provider=provider, context=context, registry=registry, policy=policy)
    events = [ev async for ev in loop.run("inspect workspace")]
    assert not any(isinstance(ev, RunCompleteEvent) for ev in events)
    assert any(isinstance(ev, StatusEvent) and "重试" in ev.message for ev in events)
    errors = [ev for ev in events if isinstance(ev, ErrorEvent)]
    assert len(errors) == 1
    assert "中断" in errors[0].error
    # Blank assistant reply must not pollute conversation context
    assert context.messages[-1].role == "tool"


@pytest.mark.asyncio
async def test_agent_loop_retries_transient_error_and_streams_thinking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from harness.core import loop as loop_mod
    from harness.core.context import ContextManager
    from harness.core.loop import AgentLoop
    from harness.core.types import RunCompleteEvent, StatusEvent, ThinkingDeltaEvent
    from harness.safety.policy import SafetyPolicy
    from harness.tools.registry import ToolRegistry

    monkeypatch.setattr(loop_mod, "_TRANSIENT_RETRY_DELAYS", (0.0,))

    class FlakyThinkingProvider(ModelProvider):
        def __init__(self) -> None:
            super().__init__(model="reasoning-mock")
            self.attempts = 0

        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None, thinking_callback=None):
            self.attempts += 1
            if self.attempts == 1:
                raise RuntimeError("The service is temporarily unavailable. Please retry later.")
            if thinking_callback:
                await thinking_callback("先核对上下文")
            if stream_callback:
                await stream_callback("最终回复")
            return ModelResponse(content="最终回复", usage=Usage(input_tokens=10, output_tokens=5, total_tokens=15), stop_reason="stop")

    provider = FlakyThinkingProvider()
    loop = AgentLoop(
        provider=provider,
        context=ContextManager(system_prompt="test", spill_dir=tmp_path / "spill"),
        registry=ToolRegistry(),
        policy=SafetyPolicy(tmp_path),
    )
    events = [ev async for ev in loop.run("hi")]
    assert provider.attempts == 2
    assert any(isinstance(ev, StatusEvent) and "重试" in ev.message for ev in events)
    assert any(isinstance(ev, ThinkingDeltaEvent) and ev.text == "先核对上下文" for ev in events)
    assert any(isinstance(ev, RunCompleteEvent) and ev.final_text == "最终回复" for ev in events)


def test_context_compaction_keeps_latest_read_and_skill_intact() -> None:
    context = ContextManager(input_budget=2600)
    context.add_user("Inspect and fix ScreenRecorder.cs")
    context.add_assistant(tool_calls=[ToolCall(id="c_old", name="read_file", arguments={"path": "OldFile.cs"})])
    context.add_tool_result(ToolResult(tool_call_id="c_old", name="read_file", content="OLD_LINE\n" * 600))
    context.add_assistant(tool_calls=[ToolCall(id="c_skill", name="read_agent_skill", arguments={"name": "unity-development"})])
    context.add_tool_result(ToolResult(tool_call_id="c_skill", name="read_agent_skill", content="SKILL_RULE\n" * 120))
    context.add_assistant(tool_calls=[ToolCall(id="c_new", name="read_file", arguments={"path": "ScreenRecorder.cs"})])
    context.add_tool_result(ToolResult(tool_call_id="c_new", name="read_file", content="NEW_IMPORTANT_CODE\n" * 120))

    messages, _prompt = context.model_context([])
    tool_msgs = {m.tool_result.tool_call_id: m.tool_result.content for m in messages if m.tool_result}
    assert "output compacted" in tool_msgs["c_old"]
    assert "output compacted" not in tool_msgs["c_skill"]
    assert "output compacted" not in tool_msgs["c_new"]


@pytest.mark.asyncio
async def test_agent_loop_breaks_readonly_amnesia_and_retries_http2_stream_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from harness.core import loop as loop_mod
    from harness.core.types import ErrorEvent, StatusEvent

    monkeypatch.setattr(loop_mod, "_TRANSIENT_RETRY_DELAYS", (0.0,))
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    (tmp_path / "b.txt").write_text("beta", encoding="utf-8")

    # 1. Verify HTTP/2 stream failure triggers auto-retry and recovers
    class Http2FlakyProvider(ModelProvider):
        def __init__(self) -> None:
            super().__init__(model="mock")
            self.calls = 0

        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("Upstream HTTP/2 stream failed")
            return ModelResponse(content="recovered", usage=Usage(input_tokens=10, output_tokens=5, total_tokens=15), stop_reason="stop")

    flaky = Http2FlakyProvider()
    loop_retry = AgentLoop(
        provider=flaky,
        context=ContextManager(system_prompt="test", spill_dir=tmp_path / "spill"),
        registry=ToolRegistry(),
        policy=SafetyPolicy(tmp_path),
    )
    retry_events = [ev async for ev in loop_retry.run("hi")]
    assert flaky.calls == 2
    assert any(isinstance(ev, StatusEvent) and "重试" in ev.message for ev in retry_events)
    assert any(isinstance(ev, RunCompleteEvent) and ev.final_text == "recovered" for ev in retry_events)

    # 2. Verify rotating read-only amnesia loop is caught by static repeat breaker
    registry = ToolRegistry()
    policy = SafetyPolicy(tmp_path)
    register_fs_tools(registry, policy)
    spinning_responses = []
    for i in range(4):
        spinning_responses.append(ModelResponse(tool_calls=[ToolCall(id=f"a{i}", name="read_file", arguments={"path": "a.txt"})]))
        spinning_responses.append(ModelResponse(tool_calls=[ToolCall(id=f"b{i}", name="read_file", arguments={"path": "b.txt"})]))
    loop_spin = AgentLoop(
        provider=MockProvider(spinning_responses),
        context=ContextManager(system_prompt="test", spill_dir=tmp_path / "spill"),
        registry=registry,
        policy=policy,
        max_turns=None,
    )
    spin_events = [ev async for ev in loop_spin.run("read forever")]
    errors = [ev for ev in spin_events if isinstance(ev, ErrorEvent)]
    assert len(errors) == 1
    assert "死循环" in errors[0].error


def test_desktop_custom_context_budget_and_manual_compaction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop import server

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    responses = [
        ModelResponse(content="第一轮详细回复 " * 120, usage=Usage(input_tokens=400, output_tokens=200, total_tokens=600)),
        ModelResponse(content="第二轮详细回复 " * 120, usage=Usage(input_tokens=800, output_tokens=200, total_tokens=1000)),
        ModelResponse(content="- 目标：修复录屏\n- 进展：已定位翻转原因", usage=Usage(input_tokens=500, output_tokens=40, total_tokens=540)),
        ModelResponse(content="收到，继续处理。", usage=Usage(input_tokens=300, output_tokens=20, total_tokens=320)),
    ]
    provider = MockProvider(responses)
    monkeypatch.setattr(server, "create_provider", lambda **kwargs: provider)

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            info = ws.receive_json()
            assert info["context_status"]["budget"] == 256_000
            assert info["context_status"]["custom_budget"] is None

            # Save a profile with per-model custom context budgets
            ws.send_json({
                "type": "save_profile",
                "name": "Local & Cloud",
                "provider": "openai",
                "api_key_env": "OPENAI_API_KEY",
                "models": ["local-32k", "cloud-200k"],
                "model": "local-32k",
                "model_context_budgets": {"local-32k": 24000, "cloud-200k": 160000},
                "make_default": True,
            })
            saved = ws.receive_json()
            assert saved["context_budget"] == 24000
            assert saved["context_status"]["budget"] == 24000
            assert saved["context_status"]["custom_budget"] == 24000
            profile_id = saved["profile_id"]

            # Switch to cloud-200k -> budget switches to 160000
            ws.send_json({"type": "select_profile", "profile_id": profile_id, "model": "cloud-200k"})
            switched = ws.receive_json()
            assert switched["context_budget"] == 160000
            assert switched["context_status"]["budget"] == 160000

            # Run 2 turns to build up history
            ws.send_json({"type": "user_message", "text": "第一轮问题 " * 80})
            while ws.receive_json()["type"] != "run_complete":
                pass
            ws.send_json({"type": "user_message", "text": "第二轮问题"})
            while ws.receive_json()["type"] != "run_complete":
                pass

            # Compact conversation manually (runs asynchronously without blocking WS loop)
            ws.send_json({"type": "compact_conversation"})
            compacted = None
            finished = None
            while finished is None:
                ev = ws.receive_json()
                if ev["type"] == "session_info":
                    compacted = ev
                elif ev["type"] == "compact_finished":
                    finished = ev
                else:
                    assert ev["type"] == "compact_progress"
            assert compacted is not None
            assert finished["before_tokens"] > finished["after_tokens"]
            notices = [e for e in compacted["transcript"] if e.get("type") == "context_compacted"]
            assert len(notices) == 1
            assert notices[0]["before_tokens"] > notices[0]["after_tokens"]
            assert "修复录屏" in notices[0]["summary"]
            assert compacted["context_status"]["used_tokens"] == notices[0]["after_tokens"]

            # Next turn receives the compacted summary prefix + preserved latest turn
            ws.send_json({"type": "user_message", "text": "继续下一步"})
            while ws.receive_json()["type"] != "run_complete":
                pass
            last_call_msgs = provider.calls[-1]
            assert "历史对话压缩摘要" in last_call_msgs[0].content
            assert "修复录屏" in last_call_msgs[0].content
            assert any("第二轮问题" in m.content for m in last_call_msgs)


def test_edit_file_batch_edits_and_approval_preview(tmp_path: Path) -> None:
    from harness.desktop.approval_preview import file_approval_preview
    from harness.tools.fs import EditFileArgs, replace_file_text

    target = tmp_path / "Demo.cs"
    target.write_text("int a = 1;\nint b = 2;\nint c = 3;\n", encoding="utf-8")
    policy = SafetyPolicy(tmp_path)
    registry = ToolRegistry()
    register_fs_tools(registry, policy)

    args = {
        "path": "Demo.cs",
        "edits": [
            {"target": "int a = 1;", "replacement": "int a = 10;"},
            {"target": "int c = 3;", "replacement": "int c = 30;"},
        ],
    }
    _version, preview = file_approval_preview(ToolCall(id="e1", name="edit_file", arguments=args), policy)
    assert any("+int a = 10;" in line for line in preview["lines"])
    assert any("+int c = 30;" in line for line in preview["lines"])

    # Atomic failure: second patch fails -> file untouched
    with pytest.raises(ValueError, match="Edit #2"):
        replace_file_text(
            target.read_text(encoding="utf-8"),
            EditFileArgs(path="Demo.cs", edits=[
                {"target": "int a = 1;", "replacement": "int a = 99;"},
                {"target": "nonexistent", "replacement": "x"},
            ]),
        )

    # Execute batch edit via registry
    result = registry.get("edit_file").handler(EditFileArgs.model_validate(args))
    assert "2 edits" in result
    assert target.read_text(encoding="utf-8") == "int a = 10;\nint b = 2;\nint c = 30;\n"


def test_desktop_fork_session_full_and_per_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from harness.desktop import server

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    provider = MockProvider([
        ModelResponse(content="第一轮回答", usage=Usage(input_tokens=100, output_tokens=20, total_tokens=120)),
        ModelResponse(content="第二轮回答", usage=Usage(input_tokens=200, output_tokens=20, total_tokens=220)),
        ModelResponse(content="分支新方向回答", usage=Usage(input_tokens=150, output_tokens=20, total_tokens=170)),
    ])
    monkeypatch.setattr(server, "create_provider", lambda **kwargs: provider)

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "user_message", "text": "主线第一问"})
            while ws.receive_json()["type"] != "run_complete":
                pass
            ws.send_json({"type": "user_message", "text": "主线第二问"})
            while ws.receive_json()["type"] != "run_complete":
                pass

            # Full fork of current session
            ws.send_json({"type": "fork_session"})
            full_fork = ws.receive_json()
            assert full_fork["type"] == "session_info"
            assert "分支" in full_fork["sessions"][0]["title"]
            user_texts = [e["text"] for e in full_fork["transcript"] if e.get("type") == "user_message"]
            assert user_texts == ["主线第一问", "主线第二问"]

            # Per-turn fork after run #0 (keeps only turn 1!)
            ws.send_json({"type": "fork_session", "after_run": 0})
            turn_fork = ws.receive_json()
            assert turn_fork["type"] == "session_info"
            turn_texts = [e["text"] for e in turn_fork["transcript"] if e.get("type") == "user_message"]
            assert turn_texts == ["主线第一问"]

            # Sending a new message in turn_fork only carries turn 1 context, not turn 2
            ws.send_json({"type": "user_message", "text": "分叉后的新问题"})
            while ws.receive_json()["type"] != "run_complete":
                pass
            sent = [m.content for m in provider.calls[-1]]
            assert "主线第一问" in sent and "第一轮回答" in sent and "分叉后的新问题" in sent
            assert "主线第二问" not in sent


def test_desktop_default_model_is_empty_when_unconfigured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from harness.desktop import server

    monkeypatch.setattr(server, "load_dotenv", lambda *a, **kw: False)
    monkeypatch.delenv("HARNESS_MODEL", raising=False)
    app = server.create_app(default_workspace=tmp_path)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            info = ws.receive_json()
            assert info["type"] == "session_info"
            assert info["model"] == ""
            ws.send_json({"type": "user_message", "text": "你好"})
            err = ws.receive_json()
            assert err["type"] == "error"
            assert "未配置模型" in err["error"]


def test_create_agent_unity_preset_installs_skill_and_mcp(tmp_path: Path) -> None:
    import os
    from fastapi.testclient import TestClient

    from harness.desktop import server
    from harness.desktop.unity_mcp import UNITY_MCP_ID
    from harness.mcp import unity_relay

    app = server.create_app(default_workspace=tmp_path, default_model="mock-model")
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            initial = ws.receive_json()
            assert initial["type"] == "session_info"
            ws.send_json({
                "type": "create_agent",
                "name": "UnityAgent",
                "parent": str(tmp_path),
                "preset": "unity",
            })
            created = ws.receive_json()
            assert created["type"] == "session_info"
            agent = created["agent"]
            assert agent["name"] == "UnityAgent"
            assert "unity-development" in agent["skills"]
            assert agent["permissions"] == {
                "read_files": True,
                "write_files": "allow",
                "shell": "allow",
                "unity_edits": "allow",
                "blender_edits": "ask",
            }
            if os.name == "nt":
                from harness.mcp.config import load_mcp_config

                assert sorted(agent["mcp_tools"].get(UNITY_MCP_ID, [])) == sorted(unity_relay.TOOLS.keys())
                configs = load_mcp_config(tmp_path / ".gamedevharness" / "mcp.json")
                assert UNITY_MCP_ID in configs


def test_updater_version_url_and_zip_validation(tmp_path: Path) -> None:
    import zipfile

    from harness.desktop.updater import (
        is_newer_version,
        parse_version,
        safe_extract_zip,
        select_windows_asset,
        validate_download_url,
    )

    assert parse_version("v0.1.10") == (0, 1, 10)
    assert is_newer_version("v0.1.10", "0.1.2") is True
    assert is_newer_version("0.1.0", "0.1.0") is False
    assert is_newer_version("0.0.9", "0.1.0") is False

    assert validate_download_url("https://github.com/isGf/GameDevHarness/releases/download/v0.1.6/app.zip").startswith("https://")
    with pytest.raises(ValueError):
        validate_download_url("http://github.com/isGf/GameDevHarness/releases/download/v0.1.6/app.zip")
    with pytest.raises(ValueError):
        validate_download_url("https://evil.example.com/app.zip")

    asset = select_windows_asset([
        {"name": "notes.txt", "browser_download_url": "https://github.com/a/b/notes.txt"},
        {"name": "GameDevHarness-v0.1.6-win64.zip", "browser_download_url": "https://github.com/a/b/app.zip", "size": 123},
    ])
    assert asset is not None and asset["name"] == "GameDevHarness-v0.1.6-win64.zip"

    good_zip = tmp_path / "good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("GameDevHarness/GameDevHarness.exe", b"MZ-fake")
        zf.writestr("GameDevHarness/_internal/base.dll", b"dll")
    payload = safe_extract_zip(good_zip, tmp_path / "out_good")
    assert (payload / "GameDevHarness.exe").is_file()

    legacy_zip = tmp_path / "legacy.zip"
    with zipfile.ZipFile(legacy_zip, "w") as zf:
        zf.writestr("HarnessWK/HarnessWK.exe", b"MZ-legacy")
        zf.writestr("HarnessWK/_internal/base.dll", b"dll")
    legacy_payload = safe_extract_zip(legacy_zip, tmp_path / "out_legacy")
    assert (legacy_payload / "HarnessWK.exe").is_file()

    bad_zip = tmp_path / "slip.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", b"oops")
    with pytest.raises(ValueError, match="非法路径"):
        safe_extract_zip(bad_zip, tmp_path / "out_bad")


@pytest.mark.asyncio
async def test_updater_api_check_and_download_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    import zipfile
    from fastapi.testclient import TestClient

    from harness.desktop import server, updater as updater_mod

    fake_install = tmp_path / "install"
    fake_install.mkdir()
    fake_exe = fake_install / "GameDevHarness.exe"
    fake_exe.write_bytes(b"old-exe")

    def fake_release():
        return {
            "tag_name": "v9.9.0",
            "html_url": "https://github.com/isGf/GameDevHarness/releases/tag/v9.9.0",
            "body": "Bug fixes and improvements",
            "assets": [
                {
                    "name": "GameDevHarness-v9.9.0-win64.zip",
                    "size": 1024,
                    "browser_download_url": "https://github.com/isGf/GameDevHarness/releases/download/v9.9.0/GameDevHarness-v9.9.0-win64.zip",
                }
            ],
        }

    def fake_download(_url: str, dest: Path, on_progress) -> None:
        with zipfile.ZipFile(dest, "w") as zf:
            zf.writestr("GameDevHarness/GameDevHarness.exe", b"new-exe")
            zf.writestr("GameDevHarness/_internal/mod.pyd", b"pyd")
        size = dest.stat().st_size
        on_progress(size, size)

    app = server.create_app(default_workspace=tmp_path, default_model="mock-model")
    app.state.updater._fetch_release_fn = fake_release
    app.state.updater._download_file_fn = fake_download

    monkeypatch.setattr(updater_mod, "can_self_update", lambda: (True, ""))
    monkeypatch.setattr(updater_mod.sys, "executable", str(fake_exe))

    with TestClient(app, base_url="http://127.0.0.1") as client:
        res = client.get("/api/update/check")
        assert res.status_code == 200
        data = res.json()
        assert data["has_update"] is True
        assert data["latest_version"] == "9.9.0"
        assert data["can_self_update"] is True

        # Cross-origin POST must be rejected
        bad_origin = client.post("/api/update/start", headers={"Origin": "https://evil.example"})
        assert bad_origin.status_code == 403

        start = client.post("/api/update/start", headers={"Origin": "http://127.0.0.1"})
        assert start.status_code == 200
        assert start.json()["state"] in {"downloading", "extracting", "ready_to_restart"}

        # Wait for staged extraction to finish
        final_state = {}
        for _ in range(40):
            final_state = client.get("/api/update/status").json()
            if final_state["state"] == "ready_to_restart":
                break
            await asyncio.sleep(0.05)
        assert final_state["state"] == "ready_to_restart"
        assert final_state["version"] == "9.9.0"


def test_updater_windows_powershell_swap_preserves_portable_data(tmp_path: Path) -> None:
    import json
    import os
    import subprocess
    import time

    if os.name != "nt":
        pytest.skip("Windows-only swap script test")

    from harness.desktop.updater import _apply_script_source

    # Simulate upgrading cleanly from legacy HarnessWK.exe to GameDevHarness.exe while keeping portable .gamedevharness / .harnesswk
    install_dir = tmp_path / "GameDevHarness"
    (install_dir / "_internal").mkdir(parents=True)
    (install_dir / "HarnessWK.exe").write_bytes(b"OLD_EXE_V015")
    (install_dir / "_internal" / "old.dll").write_bytes(b"OLD_DLL")
    (install_dir / ".gamedevharness").mkdir()
    (install_dir / ".gamedevharness" / "sessions.sqlite3").write_bytes(b"KEEP_ME")
    (install_dir / ".harnesswk").mkdir()
    (install_dir / ".harnesswk" / "legacy.txt").write_bytes(b"KEEP_LEGACY")

    temp_root = tmp_path / "staging"
    payload_dir = temp_root / "extracted" / "GameDevHarness"
    (payload_dir / "_internal").mkdir(parents=True)
    (payload_dir / "GameDevHarness.exe").write_bytes(b"NEW_EXE_V016")
    (payload_dir / "_internal" / "new.dll").write_bytes(b"NEW_DLL")

    log_file = tmp_path / "update.log"
    plan_path = temp_root / "update_plan.json"
    script_path = temp_root / "apply_update.ps1"
    plan_path.write_text(json.dumps({
        "old_pid": 0,
        "install_dir": str(install_dir),
        "payload_dir": str(payload_dir),
        "temp_root": str(temp_root),
        "log_file": str(log_file),
        "new_exe_name": "GameDevHarness.exe",
        "old_exe_name": "HarnessWK.exe",
        "skip_launch": True,
    }), encoding="utf-8")
    script_path.write_text(_apply_script_source(), encoding="utf-8-sig")

    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    proc = subprocess.Popen(
        [
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-WindowStyle", "Hidden", "-File", str(script_path), "-PlanPath", str(plan_path),
        ],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True, creationflags=flags,
    )
    assert proc.wait(timeout=20) == 0
    assert (install_dir / "GameDevHarness.exe").read_bytes() == b"NEW_EXE_V016"
    assert not (install_dir / "HarnessWK.exe").exists()
    assert (install_dir / "_internal" / "new.dll").read_bytes() == b"NEW_DLL"
    assert not (install_dir / "_internal" / "old.dll").exists()
    assert (install_dir / ".gamedevharness" / "sessions.sqlite3").read_bytes() == b"KEEP_ME"
    assert (install_dir / ".harnesswk" / "legacy.txt").read_bytes() == b"KEEP_LEGACY"
    assert "Update applied successfully." in log_file.read_text(encoding="utf-8")
    # Give cleanup a moment if needed
    for _ in range(10):
        if not temp_root.exists():
            break
        time.sleep(0.1)
    assert not temp_root.exists()


@pytest.mark.asyncio
async def test_show_image_emits_inline_media_and_serves_via_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from harness.desktop import server

    # Minimal valid 1x1 PNG
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00"
        b"\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    img_dir = tmp_path / "Assets" / "UI"
    img_dir.mkdir(parents=True)
    (img_dir / "banner.png").write_bytes(png_bytes)
    (img_dir / "not_an_image.txt").write_text("hello", encoding="utf-8")

    provider = MockProvider([
        ModelResponse(
            content="我把图发给你看。",
            tool_calls=[
                ToolCall(id="img1", name="show_image", arguments={"path": "Assets/UI/banner.png", "caption": "主界面横幅"}),
                ToolCall(id="img2", name="show_image", arguments={"path": "Assets/UI/not_an_image.txt"}),
            ],
        ),
        ModelResponse(content="已经展示在上面了。"),
    ])
    monkeypatch.setattr(server, "create_provider", lambda **kwargs: provider)

    app = server.create_app(default_workspace=tmp_path, default_model="mock-model")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        with client.websocket_connect("/ws") as ws:
            initial = ws.receive_json()
            assert initial["type"] == "session_info"
            ws.send_json({"type": "set_workspace", "workspace": str(tmp_path)})
            assert ws.receive_json()["type"] == "session_info"
            ws.send_json({"type": "user_message", "text": "把 banner.png 发我看看"})

            events = []
            while True:
                ev = ws.receive_json()
                events.append(ev)
                if ev["type"] == "run_complete":
                    break

            media_events = [e for e in events if e["type"] == "assistant_image"]
            assert len(media_events) == 1
            media = media_events[0]
            assert media["caption"] == "主界面横幅"
            assert media["source_path"] == "Assets/UI/banner.png"
            assert media["url"].startswith("/api/media/")

            # Bad file returned tool error cleanly without emitting assistant_image
            tool_results = {e["id"]: e for e in events if e["type"] == "tool_result"}
            assert tool_results["img1"]["is_error"] is False
            assert tool_results["img2"]["is_error"] is True

            # Serving stored image via HTTP works and rejects invalid filenames
            resp = client.get(media["url"])
            assert resp.status_code == 200
            assert resp.headers["content-type"] == "image/png"
            assert resp.content == png_bytes
            assert client.get("/api/media/..%2Fsecret.png").status_code in {400, 404}
            assert client.get("/api/media/not-a-valid-name.png").status_code == 400

            # Re-opening session replays assistant_image from saved transcript
            session_id = events[-1]["id"]
            ws.send_json({"type": "open_session", "id": session_id})
            reopened = ws.receive_json()
            assert any(e.get("type") == "assistant_image" and e.get("url") == media["url"] for e in reopened["transcript"])


@pytest.mark.asyncio
async def test_unity_capture_displays_to_user_even_without_vision(tmp_path: Path) -> None:
    import json

    from harness.desktop.unity_mcp import UnityMcp
    from harness.mcp.tools import McpArguments

    captures = tmp_path / "Temp" / "GameDevHarness_Captures"
    captures.mkdir(parents=True)
    jpg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
    (captures / "editor_test.jpg").write_bytes(jpg_bytes)

    class FakeClient:
        async def call_tool(self, name: str, arguments: dict) -> str:
            assert name == "unity_capture_view"
            return json.dumps({
                "view": arguments.get("view", "editor"),
                "window": "Unity Editor",
                "capture_mode": "window_capture",
                "path": "Temp/GameDevHarness_Captures/editor_test.jpg",
                "width": 1280,
                "height": 720,
            })

    displayed: list[dict] = []
    captured: list[str] = []
    unity = UnityMcp()
    handler = unity._capture_handler(
        FakeClient(),  # type: ignore[arg-type]
        tmp_path,
        on_capture=lambda text, _att: captured.append(text),
        on_display_image=lambda path, **kw: displayed.append({"path": path, **kw}) or {"shown": True},
        vision_enabled=False,
    )
    out = json.loads(await handler(McpArguments(view="editor")))
    assert out["shown_to_user"] is True
    assert out["vision_attached"] is False
    assert len(displayed) == 1
    assert "Unity 编辑器主窗口" in displayed[0]["caption"]
    assert captured == []


def test_chat_link_api_open_reveal_and_security(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from urllib.parse import quote
    from fastapi.testclient import TestClient

    from harness.desktop import http_routes, server

    docs = tmp_path / "Docs"
    docs.mkdir()
    plan = docs / "方案文档.md"
    plan.write_text("# 方案", encoding="utf-8")
    script = docs / "run.ps1"
    script.write_text("Write-Host hi", encoding="utf-8")

    opened: list[Path] = []
    revealed: list[Path] = []
    urls: list[str] = []
    monkeypatch.setattr(server, "open_file", lambda p: opened.append(p))
    monkeypatch.setattr(server, "reveal_file", lambda p: revealed.append(p))
    monkeypatch.setattr(http_routes.webbrowser, "open", lambda u: urls.append(u) or True)

    app = server.create_app(default_workspace=tmp_path, default_model="mock-model")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        headers = {"Origin": "http://127.0.0.1"}

        # Relative markdown link with Chinese + #L anchor
        r1 = client.post("/api/chat/link", headers=headers, json={
            "action": "open", "href": f"Docs/{quote('方案文档.md')}#L12", "workspace": str(tmp_path),
        })
        assert r1.status_code == 200
        assert opened == [plan.resolve()]

        # file:/// URI with :line suffix -> reveal in folder
        file_uri = plan.resolve().as_uri() + ":10"
        r2 = client.post("/api/chat/link", headers=headers, json={
            "action": "reveal", "href": file_uri, "workspace": str(tmp_path),
        })
        assert r2.status_code == 200
        assert revealed == [plan.resolve()]

        # Executable/script blocked on direct open, allowed on reveal
        r3 = client.post("/api/chat/link", headers=headers, json={
            "action": "open", "href": "Docs/run.ps1", "workspace": str(tmp_path),
        })
        assert r3.status_code == 400
        assert "可执行文件" in r3.json()["error"]
        r4 = client.post("/api/chat/link", headers=headers, json={
            "action": "reveal", "href": "Docs/run.ps1", "workspace": str(tmp_path),
        })
        assert r4.status_code == 200
        assert revealed[-1] == script.resolve()

        # Traversal outside workspace rejected
        r5 = client.post("/api/chat/link", headers=headers, json={
            "action": "open", "href": "../outside.md", "workspace": str(tmp_path),
        })
        assert r5.status_code == 400

        # External http/https link allowed, javascript: rejected
        r6 = client.post("/api/chat/link", headers=headers, json={
            "action": "external", "href": "https://github.com/isGf/GameDevHarness",
        })
        assert r6.status_code == 200
        assert urls == ["https://github.com/isGf/GameDevHarness"]
        r7 = client.post("/api/chat/link", headers=headers, json={
            "action": "external", "href": "javascript:alert(1)",
        })
        assert r7.status_code == 400


@pytest.mark.asyncio
async def test_ttft_and_output_tps_recorded_in_trace_and_analytics(tmp_path: Path) -> None:
    import asyncio

    from harness.desktop.trace_review import cache_analytics

    class StreamingTimedProvider(ModelProvider):
        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            await asyncio.sleep(0.06)
            if stream_callback is not None:
                await stream_callback("第一段")
            await asyncio.sleep(0.08)
            if stream_callback is not None:
                await stream_callback("第二段")
            return ModelResponse(
                content="第一段第二段",
                usage=Usage(input_tokens=100, output_tokens=40, total_tokens=140, cached_input_tokens=80),
            )

    policy = SafetyPolicy(workspace_root=tmp_path)
    registry = ToolRegistry()
    context = ContextManager(system_prompt="test")
    trace = TraceLogger(trace_dir=tmp_path / "traces", session_id="speed_sess")
    loop = AgentLoop(
        provider=StreamingTimedProvider("mock-speed"),
        context=context,
        registry=registry,
        policy=policy,
        trace=trace,
    )
    turn_events = []
    async for ev in loop.run("测速度"):
        if ev.type == "turn_complete":
            turn_events.append(ev)

    assert len(turn_events) == 1
    assert turn_events[0].ttft_ms is not None and turn_events[0].ttft_ms >= 30
    assert turn_events[0].output_tps is not None and turn_events[0].output_tps > 0

    analytics = cache_analytics(tmp_path / "traces" / "speed_sess.jsonl")
    summary = analytics["summary"]
    assert summary["latest_ttft_ms"] is not None and summary["latest_ttft_ms"] >= 30
    assert summary["avg_ttft_ms"] == summary["latest_ttft_ms"]
    assert summary["latest_tps"] is not None and summary["latest_tps"] > 0
    assert summary["avg_tps"] is not None and summary["avg_tps"] > 0
    assert analytics["calls"][0]["ttft_ms"] == summary["latest_ttft_ms"]
    assert analytics["calls"][0]["output_tps"] == summary["latest_tps"]


@pytest.mark.asyncio
async def test_save_attachment_writes_binary_image_and_enforces_safety(tmp_path):
    import base64
    from harness.core.types import Attachment, Message
    from harness.desktop.agents import Agent, AgentPermissions
    from harness.desktop.runtime import (
        build_session_loop,
        resolve_session_attachment,
        write_attachment_to_workspace,
    )
    from harness.desktop.sessions import Session
    from harness.safety.policy import SafetyPolicy

    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
        b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    img_att = Attachment(name="image.png", media_type="image/png", data=base64.b64encode(png_bytes).decode("ascii"))
    txt_att = Attachment(name="notes.txt", media_type="text/plain", data="hello world")

    workspace = tmp_path / "proj"
    workspace.mkdir()
    policy = SafetyPolicy(workspace)
    recorded: list[tuple] = []

    # Single attachment resolves automatically without attachment_name
    picked = resolve_session_attachment([Message(role="user", content="save it", attachments=[img_att])])
    assert picked.name == "image.png"

    meta = write_attachment_to_workspace(
        policy, picked, "Assets/AllAssets/g/screen.png",
        record_write=lambda b, a: recorded.append((b, a)),
    )
    saved = workspace / "Assets" / "AllAssets" / "g" / "screen.png"
    assert saved.read_bytes() == png_bytes
    assert meta["saved"] is True and meta["size_bytes"] == len(png_bytes)
    assert len(recorded) == 1

    # Refuses overwrite by default, allows when overwrite=True
    with pytest.raises(ValueError, match="已存在"):
        write_attachment_to_workspace(policy, picked, "Assets/AllAssets/g/screen.png")
    write_attachment_to_workspace(policy, txt_att, "Assets/AllAssets/g/screen.png", overwrite=True)
    assert saved.read_text(encoding="utf-8") == "hello world"

    # Blocks escaping workspace
    with pytest.raises(Exception):
        write_attachment_to_workspace(policy, picked, "../escape.png")

    # Multiple attachments require name or index
    multi_msgs = [Message(role="user", content="two", attachments=[img_att, txt_att])]
    with pytest.raises(ValueError, match="多个附件"):
        resolve_session_attachment(multi_msgs)
    assert resolve_session_attachment(multi_msgs, attachment_index=2).name == "notes.txt"
    assert resolve_session_attachment(multi_msgs, attachment_name="image.png").name == "image.png"

    # Registered in build_session_loop only when write_files != deny
    session = Session(provider="openai", model="gpt-test", workspace=workspace, messages=[
        Message(role="user", content="use it", attachments=[img_att]),
    ])
    fake_provider = MockProvider([ModelResponse(content="done")])
    loop = build_session_loop(
        session, True, lambda _tc, _r: asyncio.sleep(0, result=True),
        data_dir=tmp_path / ".gamedevharness", agent=None, private_roots=(),
        provider_factory=lambda **_kw: fake_provider,
    )
    assert loop.registry.get("save_attachment") is not None
    res = await loop.registry.execute(ToolCall(id="sa1", name="save_attachment", arguments={"path": "Assets/out.png"}))
    assert not res.is_error
    assert (workspace / "Assets" / "out.png").read_bytes() == png_bytes

    denied_agent = Agent(
        id="ro-agent", name="RO", folder=tmp_path / "agent_ro",
        permissions=AgentPermissions(read_files=True, write_files="deny", shell="deny"),
    )
    (tmp_path / "agent_ro").mkdir()
    loop_denied = build_session_loop(
        session, False, lambda _tc, _r: asyncio.sleep(0, result=False),
        data_dir=tmp_path / ".gamedevharness", agent=denied_agent, private_roots=(),
        provider_factory=lambda **_kw: fake_provider,
    )
    assert loop_denied.registry.get("save_attachment") is None


def test_auto_compaction_triggers_at_95_percent_threshold(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.core.types import Message
    from harness.desktop import server
    from harness.desktop.runtime import AUTO_COMPACT_THRESHOLD, should_auto_compact
    from harness.desktop.sessions import Session, SessionStore

    assert AUTO_COMPACT_THRESHOLD == 0.95
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    # Build a session whose estimated tokens cross 95% of a 4096-token budget
    big_chunk = "Unity Scene Architecture details and C# script notes. " * 220
    seeded_messages = [
        Message(role="user", content="第一轮：" + big_chunk),
        Message(role="assistant", content="第一轮回复：" + big_chunk),
        Message(role="user", content="第二轮：" + big_chunk),
        Message(role="assistant", content="第二轮回复：" + big_chunk),
    ]
    sess_low = Session(provider="openai", model="gpt-4o", context_budget=100_000, messages=seeded_messages)
    need_low, _ = should_auto_compact(sess_low, None, incoming_text="继续")
    assert need_low is False

    sess_high = Session(provider="openai", model="gpt-4o", context_budget=4096, messages=seeded_messages)
    need_high, status_high = should_auto_compact(sess_high, None, incoming_text="继续推进")
    assert need_high is True
    assert status_high["budget"] == 4096

    # End-to-end WebSocket turn verifies automatic compaction runs before answering
    store_dir = tmp_path / ".gamedevharness"
    store_dir.mkdir(parents=True)
    provider_calls = 0

    class CompactingFakeProvider(ModelProvider):
        def __init__(self, provider_name="openai", model="gpt-4o", **_kw):
            super().__init__(model=model)
            self.name = provider_name

        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None, thinking_callback=None):
            nonlocal provider_calls
            provider_calls += 1
            if tools is None:
                return ModelResponse(content="## 交接摘要\n已完成前期调研。", usage=Usage(input_tokens=500, output_tokens=40))
            if stream_callback:
                await stream_callback("收到，基于压缩摘要继续。")
            return ModelResponse(content="收到，基于压缩摘要继续。", usage=Usage(input_tokens=200, output_tokens=20))

    monkeypatch.setattr(server, "create_provider", CompactingFakeProvider)
    app = server.create_app(default_workspace=tmp_path)
    store = SessionStore(store_dir / "sessions.sqlite3")
    saved = store.save(Session(
        title="AutoCompactTest",
        provider="openai",
        model="gpt-4o",
        context_budget=4096,
        messages=seeded_messages,
        transcript=[{"type": "user_message", "text": "第一轮"}],
    ))
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "open_session", "id": saved.id})
            ws.receive_json()
            ws.send_json({"type": "user_message", "text": "继续下一步"})
            events = []
            while True:
                ev = ws.receive_json()
                events.append(ev)
                if ev["type"] in {"run_complete", "error"}:
                    break

    compacted_events = [e for e in events if e["type"] == "context_compacted"]
    assert len(compacted_events) == 1
    assert compacted_events[0]["auto"] is True
    assert "context_status" in compacted_events[0]
    assert compacted_events[0]["after_tokens"] < compacted_events[0]["before_tokens"]
    assert events[-1]["type"] == "run_complete"
    assert provider_calls >= 2


@pytest.mark.asyncio
async def test_read_agent_skill_deduplicates_within_active_session(tmp_path, monkeypatch):
    from harness.core.types import ToolResult
    from harness.desktop import server
    from harness.desktop.agents import SKILL_ALREADY_LOADED_PREFIX, AgentLibrary
    from harness.desktop.sessions import Session

    library = AgentLibrary(tmp_path / "agents.sqlite3")
    agent = library.create("UnityBot", tmp_path.resolve())
    skill_body = "# Unity Dev\n" + ("详细规范内容。" * 40)
    agent.write_text("skills/unity-development/SKILL.md", skill_body)
    monkeypatch.setattr(server, "create_provider", lambda **kwargs: MockProvider([]))

    # Fresh session: first read returns full skill text, system prompt asks to load once
    session = Session(provider="openai", model="test")
    loop = server.build_session_loop(
        session, False, None, data_dir=tmp_path, agent=agent, private_roots=(agent.folder,),
    )
    assert "load unity-development" in loop.context.system_prompt

    call1 = ToolCall(id="sk1", name="read_agent_skill", arguments={"name": "unity-development"})
    res1 = await loop.registry.execute(call1)
    assert not res1.is_error
    assert res1.content == skill_body

    # Simulate the call/result being recorded in context.messages
    loop.context.add_assistant("", tool_calls=[call1])
    loop.context.add_tool_result(ToolResult(tool_call_id="sk1", name="read_agent_skill", content=res1.content))

    # Second read in the same session returns compact stub instead of full skill text
    call2 = ToolCall(id="sk2", name="read_agent_skill", arguments={"name": "unity-development", "file": "SKILL.md"})
    res2 = await loop.registry.execute(call2)
    assert not res2.is_error
    assert res2.content.startswith(SKILL_ALREADY_LOADED_PREFIX)
    assert len(res2.content) < len(skill_body)

    # Rebuilding loop on the next turn with skill already in history stops nagging to load again
    session_next = Session(provider="openai", model="test", messages=list(loop.context.messages))
    loop_next = server.build_session_loop(
        session_next, False, None, data_dir=tmp_path, agent=agent, private_roots=(agent.folder,),
    )
    assert "load unity-development" not in loop_next.context.system_prompt
    assert "already loaded earlier" in loop_next.context.system_prompt

    # After compaction replaces older messages, skill can be loaded fresh again
    compacted_session = Session(
        provider="openai",
        model="test",
        messages=[
            Message(role="user", content="[历史对话压缩摘要] 概要"),
            Message(role="assistant", content="已了解。"),
        ],
    )
    loop_after = server.build_session_loop(
        compacted_session, False, None, data_dir=tmp_path, agent=agent, private_roots=(agent.folder,),
    )
    assert "load unity-development" in loop_after.context.system_prompt
    res3 = await loop_after.registry.execute(ToolCall(id="sk3", name="read_agent_skill", arguments={"name": "unity-development"}))
    assert res3.content == skill_body


@pytest.mark.asyncio
async def test_fs_tools_handle_gbk_files_and_single_file_search(tmp_path):
    from harness.safety.policy import SafetyPolicy
    from harness.tools.fs import register_fs_tools
    from harness.tools.registry import ToolRegistry

    gbk_script = tmp_path / "ChineseScript.cs"
    original_text = "// 中文注释：危险品表单\r\npublic class ChineseScript { public int count = 1; }\r\n"
    gbk_script.write_bytes(original_text.encode("gb18030"))

    registry = ToolRegistry()
    register_fs_tools(registry, SafetyPolicy(workspace_root=tmp_path, auto_approve_write=True))

    # read_file decodes GB18030 cleanly
    read_res = await registry.execute(ToolCall(id="r1", name="read_file", arguments={"path": "ChineseScript.cs"}))
    assert not read_res.is_error
    assert "危险品表单" in read_res.content

    # edit_file succeeds on GB18030 and preserves GB18030 encoding + CRLF line endings
    edit_res = await registry.execute(ToolCall(
        id="e1",
        name="edit_file",
        arguments={"path": "ChineseScript.cs", "target": "count = 1;", "replacement": "count = 2; // 已更新"},
    ))
    assert not edit_res.is_error
    raw_after = gbk_script.read_bytes()
    assert b"\r\n" in raw_after
    assert raw_after.decode("gb18030") == "// 中文注释：危险品表单\r\npublic class ChineseScript { public int count = 2; // 已更新 }\r\n"

    # search_files works when given a single file path (and matches GBK Chinese text)
    search_res = await registry.execute(ToolCall(
        id="s1",
        name="search_files",
        arguments={"pattern": "危险品表单|已更新", "path": "ChineseScript.cs"},
    ))
    assert not search_res.is_error
    assert "ChineseScript.cs:1:" in search_res.content
    assert "ChineseScript.cs:2:" in search_res.content


def test_reasoning_effort_options_and_composer_ws_switching(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.core.provider import reasoning_effort_options
    from harness.desktop import server

    assert reasoning_effort_options("openai", "gpt-5.2") == ["none", "low", "medium", "high", "xhigh"]
    assert reasoning_effort_options("openai-compatible", "gpt-6.2-sol") == ["none", "low", "medium", "high", "xhigh"]
    assert reasoning_effort_options("openai", "o3-mini") == ["low", "medium", "high"]
    assert reasoning_effort_options("openai", "gpt-4o") == []
    assert reasoning_effort_options("anthropic", "claude-sonnet-4-20250514") == ["low", "medium", "high"]
    assert reasoning_effort_options("anthropic", "claude-3-5-sonnet-20241022") == []
    assert reasoning_effort_options("gemini", "gemini-2.5-pro") == ["none", "low", "medium", "high"]
    assert reasoning_effort_options("gemini", "gemini-1.5-flash") == []

    seen = []

    def provider_factory(**kwargs):
        seen.append((kwargs.get("model"), kwargs.get("reasoning_effort")))
        return MockProvider([ModelResponse(content="OK")])

    monkeypatch.setattr(server, "create_provider", provider_factory)
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({
                "type": "save_profile",
                "name": "Gateway",
                "provider": "openai-compatible",
                "model": "gpt-6.2-sol",
                "models": ["gpt-6.2-sol", "o3-mini", "gpt-4o"],
                "make_default": True,
            })
            saved = ws.receive_json()
            assert saved["reasoning_effort"] is None
            assert saved["reasoning_effort_options"] == ["none", "low", "medium", "high", "xhigh"]
            prof_opts = saved["profiles"][0]["model_reasoning_options"]
            assert prof_opts["gpt-6.2-sol"] == ["none", "low", "medium", "high", "xhigh"]
            assert prof_opts["o3-mini"] == ["low", "medium", "high"]
            assert prof_opts["gpt-4o"] == []

            # Switch model + effort atomically via 3-pane model menu (select_profile)
            ws.send_json({
                "type": "select_profile",
                "profile_id": saved["profile_id"],
                "model": "o3-mini",
                "reasoning_effort": "high",
            })
            atomic = ws.receive_json()
            assert atomic["model"] == "o3-mini"
            assert atomic["reasoning_effort"] == "high"
            ws.send_json({"type": "select_profile", "profile_id": saved["profile_id"], "model": "gpt-6.2-sol"})
            ws.receive_json()

            # Switch reasoning effort directly from composer
            ws.send_json({"type": "set_reasoning_effort", "reasoning_effort": "xhigh"})
            updated = ws.receive_json()
            assert updated["reasoning_effort"] == "xhigh"

            # Switch to o3-mini (remembers "high" from atomic switch, and rejects xhigh)
            ws.send_json({"type": "select_profile", "profile_id": saved["profile_id"], "model": "o3-mini"})
            o3_state = ws.receive_json()
            assert o3_state["reasoning_effort"] == "high"
            assert o3_state["reasoning_effort_options"] == ["low", "medium", "high"]

            ws.send_json({"type": "set_reasoning_effort", "reasoning_effort": "xhigh"})
            err = ws.receive_json()
            assert err["type"] == "session_error"

            ws.send_json({"type": "set_reasoning_effort", "reasoning_effort": "medium"})
            o3_med = ws.receive_json()
            assert o3_med["reasoning_effort"] == "medium"

            # Switch to non-reasoning model -> empty options
            ws.send_json({"type": "select_profile", "profile_id": saved["profile_id"], "model": "gpt-4o"})
            gpt4o_state = ws.receive_json()
            assert gpt4o_state["reasoning_effort_options"] == []

            # Switch back to gpt-6.2-sol -> remembered xhigh!
            ws.send_json({"type": "select_profile", "profile_id": saved["profile_id"], "model": "gpt-6.2-sol"})
            back = ws.receive_json()
            assert back["reasoning_effort"] == "xhigh"

            ws.send_json({"type": "user_message", "text": "ping"})
            assert ws.receive_json()["text"] == "OK"
            assert ws.receive_json()["type"] == "run_complete"
    assert seen == [("gpt-6.2-sol", "xhigh")]


@pytest.mark.asyncio
async def test_openai_provider_auto_downgrades_unsupported_reasoning_effort():
    import httpx
    from openai import APIStatusError
    from harness.core.provider import OpenAIProvider

    provider = OpenAIProvider(model="custom-model", api_key="k", base_url="http://localhost:9999/v1", reasoning_effort="xhigh")
    attempted_efforts: list[str | None] = []

    class FakeChunk:
        def __init__(self, text: str):
            self.usage = None
            delta = type("D", (), {"content": text, "tool_calls": None, "reasoning_content": None, "reasoning": None})()
            self.choices = [type("C", (), {"finish_reason": "stop", "delta": delta})()]

    async def fake_stream():
        yield FakeChunk("降级成功")

    async def fake_create(**kwargs):
        effort = (kwargs.get("extra_body") or {}).get("reasoning_effort")
        attempted_efforts.append(effort)
        if effort == "xhigh":
            req = httpx.Request("POST", "http://localhost:9999/v1/chat/completions")
            resp = httpx.Response(400, request=req, json={"error": {"message": "Invalid reasoning_effort: 'xhigh'. Supported: low, medium, high."}})
            raise APIStatusError("Invalid reasoning_effort: 'xhigh'", response=resp, body=None)
        return fake_stream()

    provider.client.chat.completions.create = fake_create
    res = await provider.generate([Message(role="user", content="hi")])
    assert res.content == "降级成功"
    assert attempted_efforts == ["xhigh", "high"]
    assert provider.reasoning_effort == "high"
    notice = provider.consume_status_notice()
    assert notice is not None and "极高" in notice and "高" in notice


@pytest.mark.asyncio
async def test_compaction_strips_heavy_tail_images_and_tracks_tool_turn_ttft(tmp_path):
    from harness.core.loop import AgentLoop
    from harness.core.types import Attachment, TurnCompleteEvent
    from harness.desktop.runtime import compact_session_messages
    from harness.safety.policy import SafetyPolicy
    from harness.tools.registry import ToolRegistry

    # 1. Compaction removes base64 image blobs from preserved tail while keeping text placeholders
    fake_png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a6iQAAAAASUVORK5CYII="
    history = [
        Message(role="user", content="第一轮需求"),
        Message(role="assistant", content="已完成第一轮"),
        Message(
            role="user",
            content="请按这两张图改表单",
            attachments=[
                Attachment(kind="image", name="form1.png", media_type="image/png", data=fake_png),
                Attachment(kind="text", name="notes.txt", media_type="text/plain", data="keep me"),
            ],
        ),
        Message(role="assistant", content="表单已做好。"),
    ]
    summary_provider = MockProvider([ModelResponse(content="## 摘要\n表单已完成。")])
    compacted, _ = await compact_session_messages(history, provider=summary_provider)
    tail_user = compacted[2]
    assert tail_user.role == "user"
    assert "[历史图片已省略：form1.png]" in tail_user.content
    assert all(not part.is_image for part in tail_user.attachments)
    assert [part.name for part in tail_user.attachments] == ["notes.txt"]

    # 2. Tool-call-only turn still records ttft_ms via provider first-chunk timestamp and clamps burst TPS
    class ToolTimingProvider(ModelProvider):
        def __init__(self):
            super().__init__(model="test-model")
            self.step = 0

        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None, thinking_callback=None):
            import asyncio
            self._reset_turn_timing()
            self.step += 1
            if self.step == 1:
                await asyncio.sleep(0.03)
                self._mark_first_chunk()
                return ModelResponse(
                    content="",
                    tool_calls=[ToolCall(id="t1", name="echo", arguments={})],
                    usage=Usage(input_tokens=100, output_tokens=20, total_tokens=120),
                )
            # Simulate hidden thinking + single instant burst flush (should NOT report 500+ tok/s)
            await asyncio.sleep(0.15)
            self._mark_first_chunk()
            if stream_callback:
                await stream_callback("最终回复")
            return ModelResponse(content="最终回复", usage=Usage(input_tokens=120, output_tokens=150, total_tokens=270))

    from pydantic import BaseModel

    class EmptyArgs(BaseModel):
        pass

    reg = ToolRegistry()
    reg.register("echo", "echo", EmptyArgs)(lambda _a: "ok")
    loop = AgentLoop(
        provider=ToolTimingProvider(),
        context=ContextManager(),
        registry=reg,
        policy=SafetyPolicy(workspace_root=tmp_path),
    )
    turn_events = []
    async for ev in loop.run("go"):
        if isinstance(ev, TurnCompleteEvent):
            turn_events.append(ev)
    assert len(turn_events) == 2
    assert turn_events[0].ttft_ms is not None and turn_events[0].ttft_ms >= 20
    # Second turn had ~150ms latency with instant burst (<500ms decode), so TPS falls back to end-to-end (~1000 max, not infinite)
    assert turn_events[1].output_tps is not None and turn_events[1].output_tps < 1500


@pytest.mark.asyncio
async def test_loop_readonly_circuit_breaker_covers_unity_tools_order_and_resume(tmp_path):
    from pydantic import BaseModel

    from harness.core.loop import _REPEAT_READ_NUDGE

    class ConsoleArgs(BaseModel):
        offset: float = 0

    class EmptyArgs(BaseModel):
        pass

    compile_poll_state = {"compiling": False}

    registry = ToolRegistry()
    registry.register("unity_project_info", "info", EmptyArgs, risk_level="read")(
        lambda _a: '{"unity_version":"2022.3.57f1c1"}'
    )
    registry.register("unity_console", "console", ConsoleArgs, risk_level="read")(
        lambda _a: '{"compiling": true, "updating": false}' if compile_poll_state["compiling"] else '{"compiling": false, "updating": false, "entries": []}'
    )
    registry.register("unity_refresh", "refresh", EmptyArgs, risk_level="read")(
        lambda _a: '{"connected": true}'
    )
    policy = SafetyPolicy(tmp_path)

    # 1. Permuted order + float/int offset (365.0 vs 365) nudges on 2nd repeat and pauses on 3rd
    ctx = ContextManager()
    responses = [
        ModelResponse(tool_calls=[
            ToolCall(id="c1", name="unity_console", arguments={"offset": 365}),
            ToolCall(id="p1", name="unity_project_info", arguments={}),
        ]),
        ModelResponse(tool_calls=[
            ToolCall(id="p2", name="unity_project_info", arguments={}),
            ToolCall(id="c2", name="unity_console", arguments={"offset": 365.0}),
        ]),
        ModelResponse(tool_calls=[
            ToolCall(id="c3", name="unity_console", arguments={"offset": 365.0}),
            ToolCall(id="p3", name="unity_project_info", arguments={}),
        ]),
        ModelResponse(content="should not reach"),
    ]
    loop = AgentLoop(MockProvider(responses), ctx, registry, policy, max_turns=None)
    events = [ev async for ev in loop.run("检查状态")]
    tool_results = [ev.tool_result for ev in events if isinstance(ev, ToolResultEvent)]
    assert len(tool_results) == 6
    assert _REPEAT_READ_NUDGE not in tool_results[0].content
    assert _REPEAT_READ_NUDGE in tool_results[2].content
    assert events[-1].type == "error"

    # 2. Resuming from that paused context pauses immediately on the 1st repeat (no 6-turn burn)
    resumed_loop = AgentLoop(
        MockProvider([
            ModelResponse(tool_calls=[ToolCall(id="c4", name="unity_console", arguments={"offset": 365.0})]),
            ModelResponse(content="should not reach"),
        ]),
        ctx,
        registry,
        policy,
        max_turns=None,
    )
    resumed_events = [ev async for ev in resumed_loop.run(None)]
    assert sum(isinstance(ev, ToolResultEvent) for ev in resumed_events) == 1
    assert resumed_events[-1].type == "error"

    # 3. Active compilation polling in unity_console is NOT treated as a stuck loop
    compile_poll_state["compiling"] = True
    poll_loop = AgentLoop(
        MockProvider([
            ModelResponse(tool_calls=[ToolCall(id="k1", name="unity_console", arguments={"offset": 10})]),
            ModelResponse(tool_calls=[ToolCall(id="k2", name="unity_console", arguments={"offset": 10})]),
            ModelResponse(tool_calls=[ToolCall(id="k3", name="unity_console", arguments={"offset": 10})]),
            ModelResponse(tool_calls=[ToolCall(id="r1", name="unity_refresh", arguments={})]),
            ModelResponse(content="编译完成"),
        ]),
        ContextManager(),
        registry,
        policy,
        max_turns=None,
    )
    poll_events = [ev async for ev in poll_loop.run("等待编译")]
    poll_results = [ev.tool_result for ev in poll_events if isinstance(ev, ToolResultEvent)]
    assert poll_events[-1].type == "run_complete"
    assert all(_REPEAT_READ_NUDGE not in tr.content for tr in poll_results)


@pytest.mark.asyncio
async def test_mid_run_auto_compaction_triggers_inside_long_task_and_continues(tmp_path):
    from pydantic import BaseModel

    from harness.core.types import ContextCompactedEvent
    from harness.desktop.runtime import compact_mid_run_messages

    class StepArgs(BaseModel):
        idx: int

    reg = ToolRegistry()
    reg.register("step_read", "read chunk", StepArgs, risk_level="read")(
        lambda a: f"step-{a.idx} " + ("payload " * 220)
    )

    # 6 tool-call turns followed by final completion; low input_budget forces mid-run compaction around turn 4
    responses = [
        ModelResponse(
            tool_calls=[ToolCall(id=f"s{i}", name="step_read", arguments={"idx": i})],
            usage=Usage(input_tokens=800 + i * 300, output_tokens=30, total_tokens=830 + i * 300),
        )
        for i in range(6)
    ] + [ModelResponse(content="全部 4 项修改完成。", usage=Usage(input_tokens=600, output_tokens=20, total_tokens=620))]

    main_provider = MockProvider(responses)
    compact_provider = MockProvider([
        ModelResponse(content="- 已完成：前几步背景排查。\n- 待完成：完成剩余修改并验证。")
    ])

    ctx = ContextManager(input_budget=2600)

    async def compactor(msgs):
        return await compact_mid_run_messages(msgs, provider=compact_provider, keep_recent_exchanges=2)

    loop = AgentLoop(
        provider=main_provider,
        context=ctx,
        registry=reg,
        policy=SafetyPolicy(tmp_path),
        max_turns=None,
        mid_run_compactor=compactor,
        auto_compact_threshold=0.80,
    )
    events = [ev async for ev in loop.run("请完成四项 UI 改造")]
    compacted = [ev for ev in events if isinstance(ev, ContextCompactedEvent)]
    assert len(compacted) >= 1
    assert compacted[0].mid_run is True
    assert compacted[0].after_messages < compacted[0].before_messages
    assert events[-1].type == "run_complete"
    assert events[-1].final_text == "全部 4 项修改完成。"
    # Active user prompt must remain intact in compacted context
    assert any(m.role == "user" and "请完成四项 UI 改造" in m.content for m in ctx.messages)


def test_desktop_full_auto_approves_pending_and_subsequent_tools_and_allows_live_fork(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    workspace = tmp_path / "work"
    workspace.mkdir()

    provider = MockProvider([
        ModelResponse(tool_calls=[ToolCall(id="w1", name="write_file", arguments={"path": "a.txt", "content": "one"})]),
        ModelResponse(tool_calls=[ToolCall(id="w2", name="write_file", arguments={"path": "b.txt", "content": "two"})]),
        ModelResponse(content="全部写完了"),
    ])
    monkeypatch.setattr(server, "create_provider", lambda **_: provider)
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            init = ws.receive_json()
            assert init["full_auto"] is False
            ws.send_json({"type": "set_workspace", "workspace": str(workspace)})
            ws.receive_json()
            ws.send_json({"type": "user_message", "text": "写两个文件", "checkpoint_updates": True})
            assert ws.receive_json()["type"] == "checkpoint_started"
            assert ws.receive_json()["type"] == "tool_call"
            approval = ws.receive_json()
            assert approval["type"] == "approval_request" and approval["id"] == "w1"

            # Enable full_auto mid-run while waiting on approval: immediately approves w1 and auto-approves w2!
            ws.send_json({"type": "set_full_auto", "enabled": True})
            seen_types = []
            while True:
                ev = ws.receive_json()
                seen_types.append(ev["type"])
                if ev["type"] == "run_complete":
                    break
            assert "full_auto_updated" in seen_types
            assert seen_types.count("approval_request") == 0
            assert (workspace / "a.txt").read_text(encoding="utf-8") == "one"
            assert (workspace / "b.txt").read_text(encoding="utf-8") == "two"

            # Fork a session that ended mid-tool-call (paused) cleanly closes tool tail
            from harness.desktop.runtime import fork_session_snapshot
            from harness.desktop.sessions import RunCheckpoint, Session

            paused_session = Session(
                workspace=workspace,
                provider="openai",
                model="mock",
                title="中断任务",
                messages=[
                    Message(role="user", content="做任务"),
                    Message(role="assistant", tool_calls=[ToolCall(id="t1", name="read_file", arguments={"path": "a.txt"})]),
                    Message(role="tool", content="one", tool_result=ToolResult(tool_call_id="t1", name="read_file", content="one")),
                ],
                checkpoint=RunCheckpoint(turns=1),
            )
            forked = fork_session_snapshot(paused_session)
            assert forked.checkpoint is None
            assert forked.messages[-1].role == "assistant"

            # AgentPermissions supports shell='allow' and unity_edits='allow'
            from harness.desktop.agents import AgentPermissions
            perms = AgentPermissions(read_files=True, write_files="allow", shell="allow", unity_edits="allow")
            assert perms.shell == "allow" and perms.unity_edits == "allow"
            # Legacy AgentPermissions JSON without unity_edits loads cleanly with default 'ask'
            legacy_perms = AgentPermissions.model_validate({"read_files": True, "write_files": "ask", "shell": "deny"})
            assert legacy_perms.unity_edits == "ask"


@pytest.mark.asyncio
async def test_smart_auto_compact_cap_and_mid_run_steering(tmp_path):
    from pydantic import BaseModel

    from harness.core.types import SteeringMessageEvent
    from harness.desktop.runtime import AUTO_COMPACT_MAX_TOKENS, auto_compact_trigger_tokens

    assert auto_compact_trigger_tokens(1_000_000) == AUTO_COMPACT_MAX_TOKENS
    assert auto_compact_trigger_tokens(256_000) == AUTO_COMPACT_MAX_TOKENS
    assert auto_compact_trigger_tokens(128_000) == int(128_000 * 0.95)
    assert auto_compact_trigger_tokens(4096) == int(4096 * 0.95)

    class PingArgs(BaseModel):
        n: int

    registry = ToolRegistry()

    @registry.register("ping_tool", "Ping", PingArgs, "read")
    def ping_tool(args: PingArgs) -> str:
        return f"pong-{args.n}"

    steering_queue: list[tuple[str, list]] = []

    class SteerableProvider(ModelProvider):
        def __init__(self) -> None:
            super().__init__(model="mock-steer")
            self.calls = 0

        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            self.calls += 1
            if self.calls == 1:
                steering_queue.append(("改为方案B，不要继续方案A", []))
                return ModelResponse(
                    tool_calls=[ToolCall(id="c1", name="ping_tool", arguments={"n": 1})],
                    usage=Usage(input_tokens=1200, output_tokens=20, total_tokens=1220),
                )
            user_texts = [m.content for m in messages if m.role == "user"]
            assert any("改为方案B" in t for t in user_texts), user_texts
            return ModelResponse(
                content="已切到方案B并完成。",
                usage=Usage(input_tokens=1500, output_tokens=30, total_tokens=1530),
            )

    loop = AgentLoop(
        provider=SteerableProvider(),
        context=ContextManager(system_prompt="sys", input_budget=64_000),
        registry=registry,
        policy=SafetyPolicy(workspace_root=tmp_path, auto_approve_write=True),
        max_turns=5,
        steering_provider=lambda: steering_queue.pop(0) if steering_queue else None,
    )
    events = [ev async for ev in loop.run("按方案A做")]
    steered = [ev for ev in events if isinstance(ev, SteeringMessageEvent)]
    assert len(steered) == 1 and "改为方案B" in steered[0].text
    assert any(isinstance(ev, RunCompleteEvent) and "方案B" in ev.final_text for ev in events)


def test_unity_refresh_waits_for_compile_and_returns_errors(tmp_path, monkeypatch):
    from harness.mcp import unity_relay

    calls = []

    def fake_exchange(project, op, args):
        calls.append(op)
        if op == "unity_refresh":
            return {"refreshed": True, "compiling": True}
        if len(calls) == 2:
            return {"compiling": True, "updating": False, "entries": []}
        return {
            "compiling": False,
            "updating": False,
            "last_compilation": "failed",
            "compilation_errors": 1,
            "compilation_warnings": 0,
            "next_cursor": 42,
            "entries": [{"level": "error", "message": "CS1002 ; expected"}],
        }

    monkeypatch.setattr(unity_relay, "exchange", fake_exchange)
    monkeypatch.setattr(unity_relay.time, "sleep", lambda _s: None)
    resp = unity_relay.respond("tools/call", {"name": "unity_refresh", "arguments": {}}, tmp_path)
    assert not resp.get("isError"), resp
    payload = json.loads(resp["content"][0]["text"])
    assert payload["waited_for_compile"] is True
    assert payload["compiling"] is False
    assert payload["compilation_errors"] == 1
    assert payload["recent_errors"][0]["message"] == "CS1002 ; expected"


def test_desktop_realtime_context_status_and_message_timestamps(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    class TimedProvider(ModelProvider):
        def __init__(self) -> None:
            super().__init__(model="mock-ts")
            self.n = 0

        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            self.n += 1
            if self.n == 1:
                return ModelResponse(
                    tool_calls=[ToolCall(id="tc1", name="list_dir", arguments={})],
                    usage=Usage(input_tokens=4321, output_tokens=18, total_tokens=4339),
                )
            return ModelResponse(
                content="收到，已处理。",
                usage=Usage(input_tokens=4500, output_tokens=20, total_tokens=4520),
            )

    monkeypatch.setattr(server, "create_provider", lambda **_: TimedProvider())
    with TestClient(server.create_app(default_workspace=tmp_path), base_url="http://localhost") as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "set_workspace", "workspace": str(tmp_path)})
            ws.receive_json()
            ws.send_json({"type": "user_message", "text": "你好", "checkpoint_updates": True})
            events = []
            while True:
                ev = ws.receive_json()
                events.append(ev)
                if ev["type"] == "run_complete":
                    break
            tc_ev = next(e for e in events if e["type"] == "tool_call")
            assert tc_ev["context_status"]["used_tokens"] >= 4321
            assert tc_ev.get("ts")
            tr_ev = next(e for e in events if e["type"] == "tool_result")
            assert tr_ev["context_status"]["used_tokens"] >= 4321
            cp = next(e for e in events if e["type"] == "checkpoint_started")
            assert cp["message"].get("ts")
            rc = events[-1]
            assert rc.get("ts")
            assert rc["context_status"]["used_tokens"] >= 4500


def test_recall_message_truncates_history_and_restores_draft(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server
    from harness.desktop.runtime import recall_session_message
    from harness.desktop.sessions import Session

    # Unit check with synthetic screenshot user message in messages
    sess = Session(
        provider="openai",
        model="mock",
        messages=[
            Message(role="user", content="第一条消息"),
            Message(role="assistant", content="第一条回复"),
            Message(role="user", content="[Unity Game View 截图]"),  # synthetic capture message not in transcript
            Message(role="user", content="第二条消息"),
            Message(role="assistant", content="第二条回复"),
        ],
        transcript=[
            {"type": "user_message", "text": "第一条消息"},
            {"type": "text_delta", "text": "第一条回复"},
            {"type": "run_complete", "turns": 1, "total_tokens": 10},
            {"type": "user_message", "text": "第二条消息", "skills": ["unity-development"]},
            {"type": "text_delta", "text": "第二条回复"},
            {"type": "run_complete", "turns": 1, "total_tokens": 10},
        ],
    )
    updated, draft = recall_session_message(sess, user_index=1)
    assert draft["text"] == "第二条消息"
    assert draft["skills"] == ["unity-development"]
    assert len(updated.messages) == 3
    assert [e["type"] for e in updated.transcript] == ["user_message", "text_delta", "run_complete"]

    # Recall before compaction is rejected
    compacted = sess.model_copy(update={
        "transcript": [
            {"type": "user_message", "text": "旧消息"},
            {"type": "context_compacted", "before_tokens": 1000, "after_tokens": 100, "summary": "摘要"},
            {"type": "user_message", "text": "新消息"},
        ],
        "messages": [
            Message(role="user", content="[历史对话压缩摘要]\n\n摘要"),
            Message(role="assistant", content="已了解"),
            Message(role="user", content="新消息"),
        ],
    })
    with pytest.raises(ValueError, match="上下文压缩"):
        recall_session_message(compacted, user_index=0)
    ok_after, draft_after = recall_session_message(compacted, user_index=1)
    assert draft_after["text"] == "新消息"
    assert len(ok_after.messages) == 2

    # End-to-end WebSocket recall_message test
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    class EchoProvider(ModelProvider):
        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            return ModelResponse(content="回复：" + messages[-1].content)

    monkeypatch.setattr(server, "create_provider", lambda **_: EchoProvider(model="mock-recall"))
    with TestClient(server.create_app(default_workspace=tmp_path), base_url="http://localhost") as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            for msg_text in ("第一问", "第二问"):
                ws.send_json({"type": "user_message", "text": msg_text, "checkpoint_updates": True})
                while ws.receive_json()["type"] != "run_complete":
                    pass

            ws.send_json({"type": "recall_message", "user_index": 1})
            sess_info = ws.receive_json()
            assert sess_info["type"] == "session_info"
            user_events = [e for e in sess_info["transcript"] if e["type"] == "user_message"]
            assert [e["text"] for e in user_events] == ["第一问"]
            recalled = ws.receive_json()
            assert recalled["type"] == "message_recalled"
            assert recalled["text"] == "第二问"


def test_full_auto_persists_across_app_restart(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    with TestClient(server.create_app(default_workspace=tmp_path), base_url="http://localhost") as client1:
        with client1.websocket_connect("/ws") as ws:
            init = ws.receive_json()
            assert init["full_auto"] is False
            ws.send_json({"type": "set_full_auto", "enabled": True})
            updated = ws.receive_json()
            assert updated["type"] == "full_auto_updated"
            assert updated["full_auto"] is True

    # Simulate restarting the desktop app against the same storage directory
    with TestClient(server.create_app(default_workspace=tmp_path), base_url="http://localhost") as client2:
        with client2.websocket_connect("/ws") as ws:
            restarted = ws.receive_json()
            assert restarted["full_auto"] is True
            ws.send_json({"type": "set_full_auto", "enabled": False})
            assert ws.receive_json()["full_auto"] is False


def test_workspace_name_inference_and_aliases(tmp_path):
    from harness.desktop.sessions import (
        Session,
        SessionStore,
        infer_workspace_name,
        normalize_workspace_key,
    )

    # Unity project with custom productName
    unity_proj = tmp_path / "hazardousmaterialshandlingproject"
    (unity_proj / "ProjectSettings").mkdir(parents=True)
    (unity_proj / "ProjectSettings" / "ProjectSettings.asset").write_text(
        "%YAML 1.1\nPlayerSettings:\n  productName: 西航航管危险品实训\n",
        encoding="utf-8",
    )
    assert infer_workspace_name(unity_proj) == "西航航管危险品实训"

    # Generic Unity template productName falls back to generic-leaf parent rule
    generic_unity = tmp_path / "西航航管" / "Client"
    (generic_unity / "ProjectSettings").mkdir(parents=True)
    (generic_unity / "ProjectSettings" / "ProjectSettings.asset").write_text(
        "PlayerSettings:\n  productName: My project\n",
        encoding="utf-8",
    )
    assert infer_workspace_name(generic_unity) == "西航航管"

    # package.json project name
    js_proj = tmp_path / "web_repo"
    js_proj.mkdir()
    (js_proj / "package.json").write_text('{"name": "game-dashboard"}', encoding="utf-8")
    assert infer_workspace_name(js_proj) == "game-dashboard"

    # SessionStore aliases + workspace field in list/search
    store = SessionStore(tmp_path / "sessions.sqlite3")
    store.initialize()
    store.save(Session(provider="openai", model="gpt-test", title="PB2 调整", workspace=unity_proj))
    store.save(Session(provider="openai", model="gpt-test", title="纯聊天", workspace=None))

    listed = store.list()
    assert len(listed) == 2
    by_title = {item["title"]: item for item in listed}
    assert by_title["PB2 调整"]["workspace"] == str(unity_proj)
    assert by_title["纯聊天"]["workspace"] == ""

    assert store.set_workspace_alias(unity_proj, "西航危险品") == "西航危险品"
    aliases = store.workspace_aliases()
    assert aliases[normalize_workspace_key(unity_proj)] == "西航危险品"

    # Searching by custom alias finds sessions in that workspace
    hits = store.search("西航危险品", aliases=aliases)
    assert [h["title"] for h in hits] == ["PB2 调整"]

    # Clearing alias removes custom entry
    assert store.set_workspace_alias(unity_proj, "   ") == ""
    assert normalize_workspace_key(unity_proj) not in store.workspace_aliases()


def test_ws_workspace_grouping_new_session_rename_and_open(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server
    from harness.desktop.sessions import normalize_workspace_key

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    storage_root = tmp_path / "storage"
    storage_root.mkdir()
    proj_a = tmp_path / "ProjA"
    proj_b = tmp_path / "ProjB"
    proj_a.mkdir()
    proj_b.mkdir()
    (proj_a / "ProjectSettings").mkdir()
    (proj_a / "ProjectSettings" / "ProjectSettings.asset").write_text(
        "PlayerSettings:\n  productName: 危险品训练\n", encoding="utf-8",
    )

    opened_dirs: list = []

    class DummyProvider(ModelProvider):
        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            return ModelResponse(content="收到")

    monkeypatch.setattr(server, "create_provider", lambda **_: DummyProvider(model="mock-ws"))
    monkeypatch.setattr(server, "open_directory", opened_dirs.append)
    app = server.create_app(default_workspace=storage_root)
    with TestClient(app, base_url="http://localhost") as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()

            # Set workspace with custom alias and send a message to persist session
            ws.send_json({"type": "set_workspace", "workspace": str(proj_a), "alias": "西航危品"})
            info = ws.receive_json()
            assert info["type"] == "session_info"
            assert info["workspace_name"] == "西航危品"
            assert info["workspace_alias"] == "西航危品"
            assert info["workspace_default_name"] == "危险品训练"

            ws.send_json({"type": "user_message", "text": "检查场景", "checkpoint_updates": True})
            while ws.receive_json()["type"] != "run_complete":
                pass

            # Create new session directly bound to proj_b (folder '+' button)
            ws.send_json({"type": "new_session", "workspace": str(proj_b)})
            info_b = ws.receive_json()
            assert info_b["type"] == "session_info"
            assert normalize_workspace_key(info_b["workspace"]) == normalize_workspace_key(proj_b)
            assert info_b["workspace_name"] == "ProjB"
            assert any(s["workspace_name"] == "西航危品" for s in info_b["sessions"])

            # Rename proj_a alias via rename_workspace, then clear back to default
            ws.send_json({"type": "rename_workspace", "workspace": str(proj_a), "alias": "危品项目"})
            renamed = ws.receive_json()
            assert any(s["workspace_name"] == "危品项目" for s in renamed["sessions"])

            ws.send_json({"type": "rename_workspace", "workspace": str(proj_a), "alias": ""})
            reset = ws.receive_json()
            assert any(s["workspace_name"] == "危险品训练" for s in reset["sessions"])

            # Open project directory
            ws.send_json({"type": "open_workspace_folder", "workspace": str(proj_a)})
            opened = ws.receive_json()
            assert opened["type"] == "workspace_folder_opened"
            assert opened_dirs and opened_dirs[-1].resolve() == proj_a.resolve()


def test_updater_extracts_html_notes_and_concise_summary():
    from harness.desktop.updater import extract_release_html_notes, summarize_release_notes

    sample_html = """
    <div class="markdown-body tmp-my-3">
      <h2>GameDevHarness v0.2.4</h2>
      <h3>新增</h3>
      <ul>
        <li><strong>项目文件夹分组</strong>：左侧会话自动按工作目录归类为可折叠文件夹，支持自定义别名。</li>
        <li><strong>会话内搜索（<code>Ctrl+F</code>）</strong>：支持实时高亮、计数与上下跳转，自动展开折叠内容。</li>
      </ul>
      <h3>优化</h3>
      <ul>
        <li><strong>默认上下文预算调整为 256K</strong>。</li>
        <li><strong>界面精简</strong>：重构左侧栏与设置页导航样式、会话操作改为右键菜单、常用操作按钮改为图标。</li>
      </ul>
      <h3>升级说明</h3>
      <ul>
        <li>下载 zip 解压运行。</li>
      </ul>
    </div>
    """
    notes = extract_release_html_notes(sample_html)
    assert "项目文件夹分组" in notes
    summary = summarize_release_notes(notes)
    assert [item["title"] for item in summary] == [
        "项目文件夹分组",
        "会话内搜索（Ctrl+F）",
        "默认上下文预算调整为 256K",
        "界面精简",
    ]
    assert summary[0]["detail"] == "左侧会话自动按工作目录归类为可折叠文件夹，支持自定义别名"
    assert summary[2]["detail"] == ""
    assert summary[3]["detail"] == "重构左侧栏与设置页导航样式、会话操作改为右键菜单…"
    assert not any("下载 zip" in item["title"] for item in summary)


























