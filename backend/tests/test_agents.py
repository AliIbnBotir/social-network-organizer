import base64
import json

import pytest
from fastapi.testclient import TestClient

from app.connectors import registry
from app.connectors.base import Connector, ConnectorStatus, OutgoingPost, PublishResult
from app.main import app

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


class FakeConnector(Connector):
    name = "telegram"

    def __init__(self):
        self.sent: list[OutgoingPost] = []

    def is_configured(self) -> bool:
        return True

    async def check(self) -> ConnectorStatus:
        return ConnectorStatus(network=self.name, configured=True, ok=True, detail="Ready to post.")

    async def publish(self, post: OutgoingPost) -> PublishResult:
        self.sent.append(post)
        return PublishResult(external_ids=["7"], url="https://t.me/mychannel/7")


@pytest.fixture
def fake():
    connector = FakeConnector()
    registry._connectors = {"telegram": connector}
    yield connector
    registry._connectors = None


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def make_key(client, name="Claude", can_publish=False) -> dict:
    response = client.post("/api/agents", json={"name": name, "can_publish": can_publish})
    assert response.status_code == 201
    return response.json()


def bearer(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"}


def mcp_call(client, key: str, method: str, params: dict | None = None):
    return client.post(
        "/mcp",
        headers={**MCP_HEADERS, **bearer(key)},
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
    )


def tool(client, key: str, name: str, **arguments) -> dict:
    """Call an MCP tool; returns {"error": bool, "data": ...}."""
    response = mcp_call(client, key, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    text = result["content"][0]["text"] if result["content"] else ""
    if result.get("isError"):
        return {"error": True, "data": text.removeprefix(f"Error executing tool {name}: ")}
    data = result.get("structuredContent", {}).get("result", json.loads(text) if text[:1] in "[{" else text)
    return {"error": False, "data": data}


def test_key_is_shown_once_and_can_be_revoked(client):
    created = make_key(client)
    assert created["key"].startswith("sno_")
    assert created["hint"] == created["key"][:10]

    listed = client.get("/api/agents").json()
    mine = next(a for a in listed if a["id"] == created["id"])
    assert "key" not in mine and mine["can_publish"] is False

    assert client.get("/api/posts", headers=bearer(created["key"])).status_code == 200
    assert client.delete(f"/api/agents/{created['id']}").status_code == 204
    assert client.get("/api/posts", headers=bearer(created["key"])).status_code == 401
    assert mcp_call(client, created["key"], "tools/list").status_code == 401


def test_mcp_needs_a_valid_key(client):
    assert client.post("/mcp", headers=MCP_HEADERS, json={}).status_code == 401
    assert mcp_call(client, "sno_wrong", "tools/list").status_code == 401


def test_agents_cannot_manage_keys(client):
    key = make_key(client, can_publish=True)["key"]
    assert client.get("/api/agents", headers=bearer(key)).status_code == 403
    assert client.post("/api/agents", headers=bearer(key), json={"name": "x"}).status_code == 403


def test_agent_writes_a_draft_over_mcp(client):
    key = make_key(client)["key"]
    names = {t["name"] for t in mcp_call(client, key, "tools/list").json()["result"]["tools"]}
    assert {"create_draft", "update_draft", "add_media", "publish_post", "list_posts"} <= names

    post = tool(client, key, "create_draft", body="Salom from Claude", language="uz")["data"]
    assert post["status"] == "draft" and post["targets"] == ["telegram"]

    post = tool(client, key, "update_draft", post_id=post["id"], body="Salom dunyo")["data"]
    assert post["body"] == "Salom dunyo"

    image = base64.b64encode(b"pngdata").decode()
    post = tool(client, key, "add_media", post_id=post["id"], filename="a.png", data_base64=image)["data"]
    assert [m["kind"] for m in post["media"]] == ["photo"]
    assert client.get(post["media"][0]["url"]).content == b"pngdata"

    # The owner sees it on the dashboard.
    assert client.get(f"/api/posts/{post['id']}").json()["body"] == "Salom dunyo"

    missing = tool(client, key, "get_post", post_id=999999)
    assert missing == {"error": True, "data": "Post not found."}


def test_draft_only_key_cannot_publish(client, fake):
    key = make_key(client)["key"]
    post_id = tool(client, key, "create_draft", body="Hello")["data"]["id"]

    result = tool(client, key, "publish_post", post_id=post_id)
    assert result["error"] and "not publish" in result["data"]
    assert client.post(f"/api/posts/{post_id}/publish", headers=bearer(key)).status_code == 403
    assert fake.sent == []

    # The owner can still publish it from the dashboard.
    assert client.post(f"/api/posts/{post_id}/publish").json()["status"] == "published"


def test_publishing_key_publishes(client, fake):
    key = make_key(client, can_publish=True)["key"]
    post_id = tool(client, key, "create_draft", body="Hello")["data"]["id"]

    post = tool(client, key, "publish_post", post_id=post_id)["data"]
    assert post["status"] == "published"
    assert post["publications"][0]["url"] == "https://t.me/mychannel/7"
    assert [p.body for p in fake.sent] == ["Hello"]

    again = tool(client, key, "publish_post", post_id=post_id)
    assert again == {"error": True, "data": "This post is already published."}


def test_switching_publish_on_for_a_key(client, fake):
    created = make_key(client)
    updated = client.patch(f"/api/agents/{created['id']}", json={"can_publish": True}).json()
    assert updated["can_publish"] is True
    post_id = client.post("/api/posts", json={"body": "Hi"}, headers=bearer(created["key"])).json()["id"]
    response = client.post(f"/api/posts/{post_id}/publish", headers=bearer(created["key"]))
    assert response.json()["status"] == "published"


def test_agents_cannot_delete_published_posts(client, fake):
    key = make_key(client)["key"]
    post_id = client.post("/api/posts", json={"body": "Live"}).json()["id"]
    client.post(f"/api/posts/{post_id}/publish")
    assert client.delete(f"/api/posts/{post_id}", headers=bearer(key)).status_code == 403
    assert tool(client, key, "delete_draft", post_id=post_id)["error"]
    assert client.delete(f"/api/posts/{post_id}").status_code == 204


def test_rules_for_agents(client):
    key = make_key(client)["key"]
    default = client.get("/api/agent-rules", headers=bearer(key)).json()["rules"]
    assert "**bold**" in default

    assert client.put("/api/agent-rules", json={"rules": "Always sign off with -- Team"}).status_code == 200
    assert client.put("/api/agent-rules", headers=bearer(key), json={"rules": "x"}).status_code == 403

    assert tool(client, key, "get_rules")["data"] == "Always sign off with -- Team"
    init = mcp_call(client, key, "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"},
    }).json()["result"]
    assert "Always sign off with -- Team" in init["instructions"]
    client.put("/api/agent-rules", json={"rules": default})
