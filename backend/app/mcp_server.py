"""MCP endpoint: lets Claude, Gemini or any other MCP-capable agent write posts.

Agents connect to /mcp (Streamable HTTP) with an agent key in the
`Authorization: Bearer ...` header. Keys are made on the dashboard's Agents
page. Every key can write and edit drafts; only keys with "can publish"
switched on can publish.

Agents that don't speak MCP can use the same key with the REST API (/api).
"""

import base64
import binascii
import functools
import mimetypes
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict

from fastapi import HTTPException
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app.agent_rules import get_rules as load_rules
from app.api.posts import EDITABLE, PostOut, load_post, to_out
from app.api.posts import add_media as save_media
from app.auth import agent_for
from app.connectors import get_connectors
from app.db import SessionLocal
from app.models import AgentKey, Post, PostStatus
from app.publishing import NotPublishable
from app.publishing import publish_post as send_post

# Media sent through MCP travels inside the JSON request as base64, so keep it
# smaller than the dashboard's 50 MB. Larger videos: upload from the dashboard
# or with POST /api/posts/{id}/media.
MAX_MCP_MEDIA_BYTES = 20 * 1024 * 1024

INSTRUCTIONS = """\
Social Network Organizer: write a post once and publish it to the owner's
social networks (Telegram today; more later).

Typical flow: get_rules -> create_draft -> (optionally add_media) -> show the
owner the draft -> publish_post only when the owner asked you to publish. Some
keys can only write drafts; then tell the owner the draft is ready in their
dashboard. Posts are usually in Uzbek ("uz") or English ("en").

Formatting: write Markdown. **bold**, *italic*, __underline__, ~~strike~~,
||spoiler||, `code`, [text](https://link) and # headings are turned into each
network's own formatting. Emoji and line breaks are fine.

The owner's rules for agents come below and win over your own habits. Always
follow them; call get_rules if you don't see them here.
"""


def instructions_with(rules: str) -> str:
    return f"{INSTRUCTIONS}\n# The owner's rules\n\n{rules.strip() or '(none)'}\n"

mcp = FastMCP("Social Network Organizer", instructions=INSTRUCTIONS)


def out(post: Post) -> PostOut:
    return to_out(post)


def tool_errors(fn):
    """Show the API's error messages to the agent instead of a stack trace."""

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except HTTPException as exc:
            raise ToolError(str(exc.detail)) from exc
        except NotPublishable as exc:
            raise ToolError(str(exc)) from exc

    return wrapper


def calling_agent(ctx: Context) -> AgentKey:
    return ctx.request_context.request.state.agent


@mcp.tool()
async def get_rules() -> str:
    """The owner's rules for writing posts (style, formatting, what to avoid). Read and follow
    them before writing or editing any post."""
    async with SessionLocal() as session:
        return await load_rules(session)


@mcp.tool()
@tool_errors
async def list_posts(status: PostStatus | None = None, limit: int = 20) -> list[PostOut]:
    """List posts, newest first. Filter by status: draft, scheduled, publishing, published or failed."""
    async with SessionLocal() as session:
        query = (
            select(Post)
            .options(selectinload(Post.media), selectinload(Post.publications))
            .order_by(Post.updated_at.desc(), Post.id.desc())
            .limit(max(1, min(limit, 100)))
        )
        if status is not None:
            query = query.where(Post.status == status)
        return [out(p) for p in await session.scalars(query)]


@mcp.tool()
@tool_errors
async def get_post(post_id: int) -> PostOut:
    """Get one post with its media and where it was published."""
    async with SessionLocal() as session:
        return out(await load_post(session, post_id))


@mcp.tool()
@tool_errors
async def create_draft(body: str, language: str = "uz", targets: list[str] | None = None) -> PostOut:
    """Write a new draft post. Follow the owner's rules (get_rules) first.

    language is "uz" or "en". targets are networks, default ["telegram"]. Telegram allows 4096
    characters for a text post and 1024 for a caption under images or video.
    """
    async with SessionLocal() as session:
        post = Post(body=body, language=language[:8], targets=targets or ["telegram"])
        session.add(post)
        await session.commit()
        return out(await load_post(session, post.id))


@mcp.tool()
@tool_errors
async def update_draft(
    post_id: int, body: str | None = None, language: str | None = None, targets: list[str] | None = None
) -> PostOut:
    """Change a draft (or a failed post). Leave a field out to keep it as it is. Follow the owner's rules (get_rules)."""
    async with SessionLocal() as session:
        post = await load_post(session, post_id)
        if post.status not in EDITABLE:
            raise ToolError(f"This post is {post.status.value} and can't be changed.")
        if body is not None:
            post.body = body
        if language is not None:
            post.language = language[:8]
        if targets is not None:
            post.targets = targets
        await session.commit()
        return out(await load_post(session, post_id))


@mcp.tool()
@tool_errors
async def add_media(post_id: int, filename: str, data_base64: str) -> PostOut:
    """Attach an image or video to a draft. Send the file's bytes base64-encoded (up to 20 MB).

    The type is taken from the filename's extension, e.g. photo.jpg or clip.mp4.
    """
    if len(data_base64) > MAX_MCP_MEDIA_BYTES * 4 // 3 + 4:
        raise ToolError("Files sent by an agent can be at most 20 MB. Upload larger ones from the dashboard.")
    try:
        data = base64.b64decode(data_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ToolError("data_base64 isn't valid base64.") from exc
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"

    async def chunks() -> AsyncIterator[bytes]:
        yield data

    async with SessionLocal() as session:
        post = await load_post(session, post_id)
        await save_media(session, post, filename, content_type, chunks())
        return out(await load_post(session, post_id))


@mcp.tool()
@tool_errors
async def delete_draft(post_id: int) -> str:
    """Delete a draft or failed post. Published posts can't be deleted here."""
    async with SessionLocal() as session:
        post = await load_post(session, post_id)
        if post.status not in EDITABLE:
            raise ToolError(f"This post is {post.status.value}; only drafts and failed posts can be deleted.")
        await session.delete(post)
        await session.commit()
    return f"Deleted post {post_id}."


@mcp.tool()
@tool_errors
async def publish_post(post_id: int, ctx: Context) -> PostOut:
    """Publish a post to its networks now. Only call this when the owner asked you to publish.

    Fails if this agent's key is only allowed to write drafts.
    """
    if not calling_agent(ctx).can_publish:
        raise ToolError(
            "This agent key can write drafts but not publish. The owner can publish it from the "
            "dashboard, or allow publishing for this key on the Agents page."
        )
    async with SessionLocal() as session:
        post = await load_post(session, post_id)
        await send_post(session, post)
        return out(await load_post(session, post_id))


@mcp.tool()
async def check_connections() -> list[dict]:
    """Which social networks are connected and ready to post."""
    return [asdict(await c.check()) for c in get_connectors().values()]


class McpEndpoint:
    """The /mcp route: checks the agent key, then hands the request to MCP."""

    def __init__(self) -> None:
        self.manager: StreamableHTTPSessionManager | None = None

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        # A fresh manager each time the app starts (a manager runs only once).
        self.manager = StreamableHTTPSessionManager(
            app=mcp._mcp_server,
            json_response=True,
            stateless=True,
            # Requests must carry an agent key, which a hostile web page can't
            # read, so the localhost-only Host check isn't needed.
            security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False),
            max_request_body_size=MAX_MCP_MEDIA_BYTES * 4 // 3 + 1024 * 1024,
        )
        async with self.manager.run():
            yield
        self.manager = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        agent = await agent_for(headers.get("authorization"))
        if agent is None:
            response = JSONResponse(
                {"detail": "Add an agent key: Authorization: Bearer sno_... (make one on the Agents page)."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        if self.manager is None:
            await JSONResponse({"detail": "Starting up, try again."}, status_code=503)(scope, receive, send)
            return
        # Rules can change at any time; send the current ones with every connection.
        async with SessionLocal() as session:
            mcp._mcp_server.instructions = instructions_with(await load_rules(session))
        scope = {**scope, "state": {**scope.get("state", {}), "agent": agent}}
        await self.manager.handle_request(scope, receive, send)


mcp_endpoint = McpEndpoint()
