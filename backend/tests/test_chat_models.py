from app.core.config import get_settings
from app.models import ChatMessage, ChatSession, User


def test_ark_settings_defaults():
    s = get_settings()
    assert s.ARK_BASE_URL == "https://ark.cn-beijing.volces.com/api/v3"
    assert s.ARK_API_KEY == ""
    assert s.ARK_MODEL == ""


async def test_chat_session_and_message_crud(db):
    # 先建父用户以满足 chat_session.user_id → sys_user.id 外键
    user = User(username="chat_u", password_hash="x", nickname="c")
    db.add(user)
    await db.commit()
    await db.refresh(user, ["id"])

    s = ChatSession(user_id=user.id, title="t", status=1)
    db.add(s)
    await db.commit()
    await db.refresh(s, ["id"])
    m = ChatMessage(session_id=s.id, role="user", content="hi", sort=0)
    db.add(m)
    await db.commit()
    await db.refresh(m, ["id"])
    assert m.id and m.session_id == s.id
