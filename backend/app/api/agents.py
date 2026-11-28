"""Agent keys: let Claude, Gemini or any other AI agent write your posts.

Only you (logged in to the dashboard) can manage keys; agents can't.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_keys import hash_key, new_key
from app.api.posts import utc
from app.auth import require_owner
from app.db import get_session
from app.models import AgentKey

router = APIRouter(prefix="/api/agents", dependencies=[Depends(require_owner)])
Session = Annotated[AsyncSession, Depends(get_session)]


class AgentIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    can_publish: bool = False


class AgentUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    can_publish: bool | None = None


class AgentOut(BaseModel):
    id: int
    name: str
    hint: str
    can_publish: bool
    created_at: datetime
    last_used_at: datetime | None


class NewAgentOut(AgentOut):
    # Shown only once, right after the key is made.
    key: str


def to_out(agent: AgentKey) -> dict:
    return dict(
        id=agent.id,
        name=agent.name,
        hint=agent.hint,
        can_publish=agent.can_publish,
        created_at=utc(agent.created_at),
        last_used_at=utc(agent.last_used_at),
    )


@router.get("")
async def list_agents(session: Session) -> list[AgentOut]:
    agents = await session.scalars(select(AgentKey).order_by(AgentKey.created_at.desc(), AgentKey.id.desc()))
    return [AgentOut(**to_out(a)) for a in agents]


@router.post("", status_code=201)
async def create_agent(data: AgentIn, session: Session) -> NewAgentOut:
    key = new_key()
    agent = AgentKey(name=data.name.strip(), key_hash=hash_key(key), hint=key[:10], can_publish=data.can_publish)
    session.add(agent)
    await session.commit()
    return NewAgentOut(**to_out(agent), key=key)


async def load_agent(session: AsyncSession, agent_id: int) -> AgentKey:
    agent = await session.get(AgentKey, agent_id)
    if agent is None:
        raise HTTPException(404, "Agent not found.")
    return agent


@router.patch("/{agent_id}")
async def update_agent(agent_id: int, data: AgentUpdate, session: Session) -> AgentOut:
    agent = await load_agent(session, agent_id)
    for field, value in data.model_dump(exclude_none=True).items():
        setattr(agent, field, value.strip() if isinstance(value, str) else value)
    await session.commit()
    return AgentOut(**to_out(agent))


@router.delete("/{agent_id}", status_code=204)
async def revoke_agent(agent_id: int, session: Session) -> None:
    """Revoke the key. The agent stops working at once; its posts stay."""
    await session.delete(await load_agent(session, agent_id))
    await session.commit()
