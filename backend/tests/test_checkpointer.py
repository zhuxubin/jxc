from langgraph.graph import StateGraph
from langgraph.types import Command, interrupt

from app.agent.checkpointer import get_checkpointer


def _make_checkpoint(cid: str, value) -> dict:
    return {
        "v": 2,
        "id": cid,
        "ts": "2026-01-01T00:00:00+00:00",
        "channel_values": {"__root__": value},
        "channel_versions": {"__root__": 1},
        "versions_seen": {},
        "pending_sends": [],
        "updated_channels": None,
    }


async def test_roundtrip_put_get():
    cp = get_checkpointer()
    cfg = {"configurable": {"thread_id": "rt-1", "checkpoint_ns": ""}}
    ckpt = _make_checkpoint("cp-rt-1", {"x": 42})
    saved_cfg = await cp.aput(
        cfg, ckpt, {"source": "loop", "step": 0}, {"__root__": 1}
    )
    assert saved_cfg["configurable"]["checkpoint_id"] == "cp-rt-1"

    got = await cp.aget({"configurable": {"thread_id": "rt-1"}})
    assert got is not None
    assert got["id"] == "cp-rt-1"
    assert got["channel_values"]["__root__"] == {"x": 42}

    tup = await cp.aget_tuple({"configurable": {"thread_id": "rt-1"}})
    assert tup is not None
    assert tup.checkpoint["channel_values"]["__root__"] == {"x": 42}
    assert tup.metadata.get("source") == "loop"
    assert tup.parent_config is None


async def test_roundtrip_writes_and_list():
    cp = get_checkpointer()
    cfg = {"configurable": {"thread_id": "rt-2", "checkpoint_ns": ""}}
    ckpt = _make_checkpoint("cp-rt-2", {"x": 1})
    await cp.aput(cfg, ckpt, {"source": "loop", "step": 0}, {"__root__": 1})
    wcfg = {
        "configurable": {
            "thread_id": "rt-2",
            "checkpoint_ns": "",
            "checkpoint_id": "cp-rt-2",
        }
    }
    await cp.aput_writes(wcfg, [("__root__", {"y": 7})], "task-1")

    tup = await cp.aget_tuple({"configurable": {"thread_id": "rt-2"}})
    assert tup is not None
    assert tup.pending_writes == [("task-1", "__root__", {"y": 7})]

    listed = [t async for t in cp.alist({"configurable": {"thread_id": "rt-2"}})]
    assert len(listed) == 1
    assert listed[0].checkpoint["id"] == "cp-rt-2"


async def test_interrupt_survives_fresh_invoke():
    """中断后，用相同 thread_id 发起新的 ainvoke(Command(resume=...)) 能恢复。"""

    def node(state):
        v = interrupt({"ask": "confirm"})
        return {"done": v}

    g = (
        StateGraph(dict)
        .add_node("n", node)
        .set_entry_point("n")
        .compile(checkpointer=get_checkpointer())
    )
    cfg = {"configurable": {"thread_id": "interrupt-1"}}

    res = await g.ainvoke({}, cfg)
    # 第一次未完成：暴露 __interrupt__，且尚未写入 done。
    assert "__interrupt__" in res
    assert "done" not in res

    res2 = await g.ainvoke(Command(resume="yes"), cfg)
    assert res2["done"] == "yes"
