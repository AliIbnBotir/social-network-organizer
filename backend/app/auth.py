"""Who is calling: you (the owner) or one of your AI agents.

You log in to the dashboard with DASHBOARD_PASSWORD, which sets a signed
cookie. There is one owner, so there are no accounts. The signing key is
derived from the password, so changing the password logs every browser out.

Agents don't use the password: each has its own key (see app/agent_keys.py),
sent as `Authorization: Bearer ...`. An agent can write drafts; it can only
publish if its key allows it, and it can never manage agent keys.
"""

import asyncio
import hashlib
import hmac
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, Response

from app.agent_keys import bearer_key, find_key
from app.config import get_settings
from app.db import SessionLocal
from app.models import AgentKey

COOKIE_NAME = "sno_session"
SESSION_SECONDS = 30 * 24 * 3600


@dataclass
class Caller:
    # None means the owner, through the dashboard.
    agent: AgentKey | None = None

    @property
    def can_publish(self) -> bool:
        return self.agent is None or self.agent.can_publish


def auth_enabled() -> bool:
    return bool(get_settings().dashboard_password)


def _key() -> bytes:
    return hashlib.sha256(f"sno-session:{get_settings().dashboard_password}".encode()).digest()


def _sign(expires: int) -> str:
    return hmac.new(_key(), str(expires).encode(), hashlib.sha256).hexdigest()


def check_password(password: str) -> bool:
    return hmac.compare_digest(password.encode(), get_settings().dashboard_password.encode())


# One login attempt at a time, so a wrong password costs every guesser a
# second, even when they send many requests at once.
_login_lock = asyncio.Lock()


async def try_password(password: str) -> bool:
    async with _login_lock:
        if check_password(password):
            return True
        await asyncio.sleep(1)
        return False


def _hostname(value: str) -> str:
    """'localhost:8080' -> 'localhost', '[::1]:80' -> '::1'."""
    return (urlsplit(f"//{value}").hostname or "").lower()


def local_only_problem(host: str | None, origin: str | None) -> str | None:
    """Without a password, refuse anything that isn't this computer talking to itself.

    Blocks other computers on the network, and web pages on other sites that
    try to use the app through your browser (including DNS rebinding).
    Returns why the request is refused, or None if it's fine.
    """
    if auth_enabled():
        return None
    allowed = {h.strip().lower() for h in get_settings().local_hosts.split(",") if h.strip()}
    if _hostname(host or "") not in allowed:
        return (
            "No DASHBOARD_PASSWORD is set, so this app only works from this computer "
            "(http://localhost). Set a password to use it from elsewhere."
        )
    if origin is not None and (origin == "null" or (urlsplit(origin).hostname or "").lower() not in allowed):
        return "Requests from other websites are refused."
    return None


def set_session_cookie(response: Response) -> None:
    expires = int(time.time()) + SESSION_SECONDS
    response.set_cookie(
        COOKIE_NAME,
        f"{expires}.{_sign(expires)}",
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        secure=get_settings().cookie_secure,
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME)


def is_logged_in(request: Request) -> bool:
    if not auth_enabled():
        return True
    expires, _, signature = request.cookies.get(COOKIE_NAME, "").partition(".")
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return hmac.compare_digest(signature, _sign(int(expires)))


async def agent_for(authorization: str | None) -> AgentKey | None:
    """The agent whose key is in this Authorization header, if any."""
    key = bearer_key(authorization)
    if key is None:
        return None
    async with SessionLocal() as session:
        return await find_key(session, key)


async def require_login(request: Request) -> Caller:
    """Route dependency: the owner (logged in) or an agent with a valid key; else 401."""
    if bearer_key(request.headers.get("authorization")) is not None:
        agent = await agent_for(request.headers.get("authorization"))
        if agent is None:
            raise HTTPException(status_code=401, detail="This agent key is wrong or was revoked.")
        caller = Caller(agent=agent)
    elif is_logged_in(request):
        caller = Caller()
    else:
        raise HTTPException(status_code=401, detail="Log in first.")
    request.state.caller = caller
    return caller


async def require_owner(caller: Caller = Depends(require_login)) -> Caller:
    if caller.agent is not None:
        raise HTTPException(status_code=403, detail="Agents can't do this; use the dashboard.")
    return caller


async def require_publish(caller: Caller = Depends(require_login)) -> Caller:
    if not caller.can_publish:
        raise HTTPException(
            status_code=403,
            detail="This agent key can write drafts but not publish. Publish from the dashboard, "
            "or allow publishing for this key.",
        )
    return caller
