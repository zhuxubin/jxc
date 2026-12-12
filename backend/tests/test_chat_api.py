from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select

from app.agent.state import ChatTurnResult, PendingAction
from app.models import ChatMessage
from tests.conftest import TestSession
from tests.factories import login, make_user


def _patch_ark(monkeypatch, key: str = "dummy-key") -> None:
    """Make app.api.chat see a configured (or empty) ARK_API_KEY."""
    monkeypatch.setattr(
        "app.api.chat.get_settings", lambda: SimpleNamespace(ARK_API_KEY=key)
    )


async def test_create_and_list_sessions(client, db) -> None:
    await make_user(db, "u1")
    h = await login(client, "u1")
    r = await client.post("/api/chat/sessions", json={}, headers=h)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    assert sid
    r2 = await client.get("/api/chat/sessions", headers=h)
    assert r2.status_code == 200
    assert any(s["id"] == sid for s in r2.json())


async def test_session_ownership_403(client, db) -> None:
    await make_user(db, "a")
    await make_user(db, "b")
    ha = await login(client, "a")
    sid = (await client.post("/api/chat/sessions", json={}, headers=ha)).json()["id"]
    hb = await login(client, "b")
    r = await client.get(f"/api/chat/sessions/{sid}/messages", headers=hb)
    assert r.status_code == 403
    assert r.json()["detail"] == "无权访问该会话"


async def test_session_not_found_404(client, db) -> None:
    await make_user(db, "u1")
    h = await login(client, "u1")
    r = await client.get("/api/chat/sessions/999999/messages", headers=h)
    assert r.status_code == 404
    assert r.json()["detail"] == "会话不存在"


async def test_send_message_returns_pending_action(client, db, monkeypatch) -> None:
    _patch_ark(monkeypatch, "dummy-key")
    await make_user(db, "u1")
    h = await login(client, "u1")
    sid = (await client.post("/api/chat/sessions", json={}, headers=h)).json()["id"]

    async def fake_invoke(sid, uid, content, history=None):  # noqa: ANN001
        return ChatTurnResult(
            messages=[HumanMessage(content=content), AIMessage(content="我来创建角色")],
            pending_action=PendingAction(
                tool_name="create_role",
                args={"name": "仓管", "code": "store"},
                summary="创建角色仓管",
                required_perm="system:role:add",
            ),
        )

    monkeypatch.setattr("app.api.chat.invoke_new_message", fake_invoke)
    r = await client.post(
        f"/api/chat/sessions/{sid}/messages",
        json={"content": "建个仓管角色"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pending_action"]["tool_name"] == "create_role"
    assert body["pending_action"]["required_perm"] == "system:role:add"
    assert body["messages"]

    rows = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == sid)
            .order_by(ChatMessage.sort.asc())
        )
    ).scalars().all()
    ai = [m for m in rows if m.role == "assistant"]
    assert len(ai) == 1
    assert ai[0].content == "我来创建角色"
    assert ai[0].pending_action is not None
    assert ai[0].pending_action["tool_name"] == "create_role"
    assert ai[0].pending_action["required_perm"] == "system:role:add"


async def test_ark_unconfigured_messages_returns_503(client, db, monkeypatch) -> None:
    _patch_ark(monkeypatch, "")
    await make_user(db, "u1")
    h = await login(client, "u1")
    sid = (await client.post("/api/chat/sessions", json={}, headers=h)).json()["id"]
    r = await client.post(
        f"/api/chat/sessions/{sid}/messages", json={"content": "hi"}, headers=h
    )
    assert r.status_code == 503
    assert "ARK_API_KEY" in r.json()["detail"]
    # 其余接口不受空 key 影响
    me = await client.get("/api/auth/me", headers=h)
    assert me.status_code == 200


async def test_ark_unconfigured_resume_returns_503(client, db, monkeypatch) -> None:
    _patch_ark(monkeypatch, "")
    await make_user(db, "u1")
    h = await login(client, "u1")
    sid = (await client.post("/api/chat/sessions", json={}, headers=h)).json()["id"]
    r = await client.post(
        f"/api/chat/sessions/{sid}/resume", json={"decision": "approve"}, headers=h
    )
    assert r.status_code == 503


async def test_resume_invalid_decision_422(client, db, monkeypatch) -> None:
    _patch_ark(monkeypatch, "dummy-key")
    await make_user(db, "u1")
    h = await login(client, "u1")
    sid = (await client.post("/api/chat/sessions", json={}, headers=h)).json()["id"]
    r = await client.post(
        f"/api/chat/sessions/{sid}/resume", json={"decision": "maybe"}, headers=h
    )
    assert r.status_code == 422


async def test_resume_clears_stale_pending_action(client, db, monkeypatch) -> None:
    """A resolved resume must null the confirm card on the interrupted row.

    Regression guard: after an interrupt turn persists an assistant row with
    ``pending_action`` set, a subsequent ``/resume`` that resolves the
    interrupt (``pending_action=None``) must clear that stale value on the
    *old* row, not only persist a new row with ``pending=None``. Otherwise
    ``GET /messages`` re-renders the stale confirm card (spec §6).
    """
    _patch_ark(monkeypatch, "dummy-key")
    await make_user(db, "u1")
    h = await login(client, "u1")
    sid = (await client.post("/api/chat/sessions", json={}, headers=h)).json()["id"]

    async def fake_new(*args, **kwargs):  # noqa: ANN001
        return ChatTurnResult(
            messages=[
                HumanMessage(content="建个仓管角色"),
                AIMessage(content="我来创建角色"),
            ],
            pending_action=PendingAction(
                tool_name="create_role",
                args={"name": "仓管", "code": "store"},
                summary="创建角色仓管",
                required_perm="system:role:add",
            ),
        )

    monkeypatch.setattr("app.api.chat.invoke_new_message", fake_new)
    r = await client.post(
        f"/api/chat/sessions/{sid}/messages",
        json={"content": "建个仓管角色"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["pending_action"]["tool_name"] == "create_role"

    def _ai_stmt():
        return (
            select(ChatMessage)
            .where(
                ChatMessage.session_id == sid, ChatMessage.role == "assistant"
            )
            .order_by(ChatMessage.sort.asc())
        )

    ai = list((await db.execute(_ai_stmt())).scalars().all())
    assert len(ai) == 1
    # Confirm card was persisted on the interrupted assistant row.
    assert ai[0].content == "我来创建角色"
    assert ai[0].pending_action is not None
    assert ai[0].pending_action["tool_name"] == "create_role"

    # Resume resolves the interrupt: the graph returns a fresh assistant
    # message (full list carries the prior interrupted AIMessage as a prefix,
    # mirroring the real graph) and pending_action=None.
    async def fake_resume(*args, **kwargs):  # noqa: ANN001
        return ChatTurnResult(
            messages=[
                HumanMessage(content="建个仓管角色"),
                AIMessage(content="我来创建角色"),
                AIMessage(content="已创建角色仓管"),
            ],
            pending_action=None,
        )

    monkeypatch.setattr("app.api.chat.invoke_resume", fake_resume)
    r2 = await client.post(
        f"/api/chat/sessions/{sid}/resume",
        json={"decision": "approve"},
        headers=h,
    )
    assert r2.status_code == 200, r2.text
    body = r2.json()
    # (c) response reflects cleared pending
    assert body["pending_action"] is None
    assert body["messages"]
    assert body["messages"][-1]["content"] == "已创建角色仓管"

    # (c) the frontend refresh path must not re-render any stale confirm card
    # (this is the acceptance criterion the bug broke).
    r3 = await client.get(f"/api/chat/sessions/{sid}/messages", headers=h)
    assert r3.status_code == 200, r3.text
    ai_msgs = [m for m in r3.json() if m["role"] == "assistant"]
    assert len(ai_msgs) == 2
    assert all(m["pending_action"] is None for m in ai_msgs)

    # Inspect persisted rows in a fresh session: the ``db`` fixture session is
    # separate from the route session and, under MySQL REPEATABLE READ plus
    # expire_on_commit=False, would otherwise return a stale snapshot / cached
    # instance from the read earlier in this test.
    async with TestSession() as vdb:
        ai = list((await vdb.execute(_ai_stmt())).scalars().all())
    assert len(ai) == 2
    # (a) new assistant row is persisted
    assert ai[1].content == "已创建角色仓管"
    assert ai[1].pending_action is None
    # (b) OLD interrupted assistant row's pending_action is now cleared
    assert ai[0].content == "我来创建角色"
    assert ai[0].pending_action is None


def _assistant_stmt(sid: int):
    return (
        select(ChatMessage)
        .where(ChatMessage.session_id == sid, ChatMessage.role == "assistant")
        .order_by(ChatMessage.sort.asc())
    )


async def test_consecutive_pending_actions_keep_only_newest_card(
    client, db, monkeypatch
) -> None:
    """I-3: create → assign produces a NEW pending action on resume.

    The already-approved card on the previous assistant row must be cleared,
    otherwise a ``GET /messages`` refresh renders two confirm cards.
    """
    _patch_ark(monkeypatch, "dummy-key")
    await make_user(db, "u1")
    h = await login(client, "u1")
    sid = (await client.post("/api/chat/sessions", json={}, headers=h)).json()["id"]

    async def fake_new(*args, **kwargs):  # noqa: ANN001
        return ChatTurnResult(
            messages=[
                HumanMessage(content="建个仓管角色"),
                AIMessage(content="我来创建角色"),
            ],
            pending_action=PendingAction(
                tool_name="create_role",
                args={"name": "仓管", "code": "whg"},
                summary="创建角色「仓管」（编码：whg）",
                required_perm="system:role:add",
            ),
        )

    monkeypatch.setattr("app.api.chat.invoke_new_message", fake_new)
    r = await client.post(
        f"/api/chat/sessions/{sid}/messages",
        json={"content": "建个仓管角色"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["pending_action"]["tool_name"] == "create_role"

    # Approving the first step yields a second gated action.
    async def fake_resume(*args, **kwargs):  # noqa: ANN001
        return ChatTurnResult(
            messages=[
                HumanMessage(content="建个仓管角色"),
                AIMessage(content="我来创建角色"),
                AIMessage(content="角色已创建，接下来分配权限"),
            ],
            pending_action=PendingAction(
                tool_name="assign_role_permissions",
                args={"role_id": 1, "menu_ids": [2]},
                summary="为角色「仓管」分配权限：库存查看",
                required_perm="system:role:assign-perm",
            ),
        )

    monkeypatch.setattr("app.api.chat.invoke_resume", fake_resume)
    r2 = await client.post(
        f"/api/chat/sessions/{sid}/resume", json={"decision": "approve"}, headers=h
    )
    assert r2.status_code == 200, r2.text
    body = r2.json()
    assert body["pending_action"]["tool_name"] == "assign_role_permissions"
    assert len(body["messages"]) == 1
    assert body["messages"][0]["pending_action"] is not None

    async with TestSession() as vdb:
        ai = list((await vdb.execute(_assistant_stmt(sid))).scalars().all())
    assert len(ai) == 2
    # Only the newest row carries a card.
    assert ai[0].content == "我来创建角色"
    assert ai[0].pending_action is None
    assert ai[1].content == "角色已创建，接下来分配权限"
    assert ai[1].pending_action["tool_name"] == "assign_role_permissions"

    # A refresh must render exactly one confirm card.
    r3 = await client.get(f"/api/chat/sessions/{sid}/messages", headers=h)
    assert r3.status_code == 200, r3.text
    cards = [
        m for m in r3.json() if m["role"] == "assistant" and m["pending_action"]
    ]
    assert len(cards) == 1
    assert cards[0]["pending_action"]["tool_name"] == "assign_role_permissions"


async def test_new_message_clears_stale_pending_card(client, db, monkeypatch) -> None:
    """I-3 (send path): a new message supersedes any stale confirm card."""
    _patch_ark(monkeypatch, "dummy-key")
    await make_user(db, "u1")
    h = await login(client, "u1")
    sid = (await client.post("/api/chat/sessions", json={}, headers=h)).json()["id"]

    async def fake_new(*args, **kwargs):  # noqa: ANN001
        return ChatTurnResult(
            messages=[HumanMessage(content="建个角色"), AIMessage(content="我来创建角色")],
            pending_action=PendingAction(
                tool_name="create_role",
                args={"name": "仓管", "code": "whg"},
                summary="创建角色「仓管」（编码：whg）",
                required_perm="system:role:add",
            ),
        )

    monkeypatch.setattr("app.api.chat.invoke_new_message", fake_new)
    await client.post(
        f"/api/chat/sessions/{sid}/messages", json={"content": "建个角色"}, headers=h
    )

    # Second (tool-free) turn: no new card, and the old one must be gone.
    async def fake_plain(*args, **kwargs):  # noqa: ANN001
        return ChatTurnResult(
            messages=[
                HumanMessage(content="建个角色"),
                AIMessage(content="我来创建角色"),
                HumanMessage(content="算了"),
                AIMessage(content="好的"),
            ],
            pending_action=None,
        )

    monkeypatch.setattr("app.api.chat.invoke_new_message", fake_plain)
    r = await client.post(
        f"/api/chat/sessions/{sid}/messages", json={"content": "算了"}, headers=h
    )
    assert r.status_code == 200, r.text

    async with TestSession() as vdb:
        ai = list((await vdb.execute(_assistant_stmt(sid))).scalars().all())
    assert len(ai) == 2
    assert all(row.pending_action is None for row in ai)


async def test_invoke_failure_returns_chinese_502(client, db, monkeypatch) -> None:
    """I-4: an uncaught graph/LLM error must not surface as an English 500."""
    _patch_ark(monkeypatch, "dummy-key")
    await make_user(db, "u1")
    h = await login(client, "u1")
    sid = (await client.post("/api/chat/sessions", json={}, headers=h)).json()["id"]

    async def boom(*args, **kwargs):  # noqa: ANN001
        raise RuntimeError("connection reset by peer")

    monkeypatch.setattr("app.api.chat.invoke_new_message", boom)
    r = await client.post(
        f"/api/chat/sessions/{sid}/messages", json={"content": "hi"}, headers=h
    )
    assert r.status_code == 502
    assert r.json()["detail"] == "智能助手暂时不可用，请稍后重试"

    # The user message is still persisted (behaviour unchanged).
    rows = list(
        (
            await db.execute(
                select(ChatMessage)
                .where(ChatMessage.session_id == sid)
                .order_by(ChatMessage.sort.asc())
            )
        ).scalars().all()
    )
    assert [row.role for row in rows] == ["user"]

    monkeypatch.setattr("app.api.chat.invoke_resume", boom)
    r2 = await client.post(
        f"/api/chat/sessions/{sid}/resume", json={"decision": "approve"}, headers=h
    )
    assert r2.status_code == 502
    assert r2.json()["detail"] == "智能助手暂时不可用，请稍后重试"


async def test_stream_message_emits_sse_and_persists(client, db, monkeypatch) -> None:
    """SSE route streams progress/token/done frames and persists the turn."""
    _patch_ark(monkeypatch, "dummy-key")
    await make_user(db, "u1")
    h = await login(client, "u1")
    sid = (await client.post("/api/chat/sessions", json={}, headers=h)).json()["id"]

    async def fake_stream(sid_, uid, content, history=None):  # noqa: ANN001
        yield {"type": "progress", "text": "正在理解你的需求…"}
        yield {"type": "token", "text": "你好"}
        yield {
            "type": "done",
            "turn": ChatTurnResult(
                messages=[HumanMessage(content=content), AIMessage(content="你好")]
            ),
        }

    monkeypatch.setattr("app.api.chat.astream_new_message", fake_stream)
    r = await client.post(
        f"/api/chat/sessions/{sid}/messages/stream",
        json={"content": "hi"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    assert '"type": "progress"' in r.text
    assert '"type": "token"' in r.text
    assert '"type": "done"' in r.text
    assert '"content": "你好"' in r.text

    rows = (
        await db.execute(
            select(ChatMessage).where(ChatMessage.session_id == sid)
        )
    ).scalars().all()
    assert any(m.role == "assistant" and m.content == "你好" for m in rows)


async def test_stream_message_503_without_ark(client, db, monkeypatch) -> None:
    _patch_ark(monkeypatch, "")
    await make_user(db, "u1")
    h = await login(client, "u1")
    sid = (await client.post("/api/chat/sessions", json={}, headers=h)).json()["id"]
    r = await client.post(
        f"/api/chat/sessions/{sid}/messages/stream",
        json={"content": "hi"},
        headers=h,
    )
    assert r.status_code == 503
    assert "ARK_API_KEY" in r.json()["detail"]
