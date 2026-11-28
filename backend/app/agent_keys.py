"""Keys for AI agents.

An agent sends its key as `Authorization: Bearer sno_...`, to the MCP
endpoint (/mcp) or to the REST API (/api/...). Keys are random, so a plain
SHA-256 is enough to store them safely.
"""

import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AgentKey, utcnow

PREFIX = "sno_"
# Don't write to the database on every request just to record use.
LAST_USED_EVERY = timedelta(minutes=1)


def new_key() -> str:
    return PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def bearer_key(authorization: str | None) -> str | None:
    """The key from an Authorization header, or None if there isn't one."""
    scheme, _, value = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


async def find_key(session: AsyncSession, key: str) -> AgentKey | None:
    """The agent key matching `key`, recording that it was used."""
    if not key.startswith(PREFIX):
        return None
    agent = await session.scalar(select(AgentKey).where(AgentKey.key_hash == hash_key(key)))
    if agent is None:
        return None
    now = utcnow()
    last = agent.last_used_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=now.tzinfo)
    if last is None or now - last > LAST_USED_EVERY:
        agent.last_used_at = now
        await session.commit()
    return agent
