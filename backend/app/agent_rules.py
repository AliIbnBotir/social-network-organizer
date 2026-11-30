"""Rules for agents: your own instructions every agent follows when writing posts.

You edit them on the dashboard's Agents page. Agents get them in the MCP
server's instructions, from the get_rules tool, and from GET /api/agent-rules.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_login, require_owner
from app.db import get_session
from app.models import AppSetting

KEY = "agent_rules"
MAX_LENGTH = 10_000

DEFAULT_RULES = """\
- Write plain text. Don't use Markdown like **bold**, _italic_ or # headings: Telegram would show the symbols as they are.
- Emoji and line breaks are fine.
- Save posts as drafts. Publish only when I ask you to.
"""


async def get_rules(session: AsyncSession) -> str:
    setting = await session.get(AppSetting, KEY)
    return DEFAULT_RULES if setting is None else setting.value


class Rules(BaseModel):
    rules: str = Field(max_length=MAX_LENGTH)


router = APIRouter(prefix="/api/agent-rules")


@router.get("", dependencies=[Depends(require_login)])
async def read_rules(session: AsyncSession = Depends(get_session)) -> Rules:
    """The owner's rules for agents. Agents: follow these when writing posts."""
    return Rules(rules=await get_rules(session))


@router.put("", dependencies=[Depends(require_owner)])
async def save_rules(data: Rules, session: AsyncSession = Depends(get_session)) -> Rules:
    setting = await session.get(AppSetting, KEY)
    if setting is None:
        session.add(AppSetting(key=KEY, value=data.rules))
    else:
        setting.value = data.rules
    await session.commit()
    return data
