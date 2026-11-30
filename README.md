# Social Network Organizer

Write a post once and publish it to your social networks, schedule posts, and
track how they perform. Telegram channels are supported first; X/Twitter and
others plug in later as additional connectors.

Posts can be text, images or video, in Uzbek or English. Write formatting as
Markdown (**bold**, *italic*, [link](https://...), ...); it's turned into each
network's own formatting when the post goes out.

## How it's built

| Part | Choice |
| --- | --- |
| Backend | Python, FastAPI (`backend/`) |
| Telegram | Official Bot API via aiogram. Your bot is an admin of your channel and posts there. |
| Database | SQLite by default through SQLAlchemy; switch to PostgreSQL by changing `DATABASE_URL` |
| Scheduling | APScheduler inside the backend; no extra server |
| Dashboard | React + Vite (`frontend/`) |
| Hosting | Docker Compose |

Data model: a **Post** (text + media) is written once. Each network it goes to
gets a **Publication**, and performance is stored as **PostStat** snapshots
for each publication. Every network implements the same `Connector` interface
(`backend/app/connectors/base.py`).

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Add the bot to your channel as an admin with the **Post messages** right.
3. Copy `.env.example` to `.env` and fill in `TELEGRAM_BOT_TOKEN` and
   `TELEGRAM_CHANNEL_ID` (`@yourchannel`, or the numeric `-100…` id for a
   private channel).
4. Set `DASHBOARD_PASSWORD` to protect the dashboard. Without it there is no
   login, which is fine only while the app runs on your own computer.

### Run with Docker

```bash
docker compose up --build
```

Open http://localhost:8080. **Connections** shows whether the bot can post to
your channel. **Write** is where you write a post, add photos or videos, save
it as a draft or publish it now. **Posts** lists your drafts and published
posts with links to them in the channel; a failed post can be edited and
retried.

### Connect AI agents (Claude, Gemini, ...)

Any AI agent can write posts for you. Open **Agents** in the dashboard, make a
key for each agent, and copy the setup snippet it shows:

- **MCP** (Claude Code, Claude Desktop, Gemini CLI, Cursor and most agent
  apps): the app serves an MCP endpoint at `/mcp`, e.g.
  `http://localhost:8080/mcp`. The agent sends its key as
  `Authorization: Bearer sno_...`. Tools: `get_rules`, `create_draft`, `update_draft`,
  `add_media`, `list_posts`, `get_post`, `delete_draft`, `publish_post`,
  `check_connections`.

  ```bash
  claude mcp add --transport http social-organizer http://localhost:8080/mcp \
    --header "Authorization: Bearer sno_..."
  ```

- **REST** (any other agent or script): send the same header to `/api/...`.
  The API is described at `/api/docs`.

**Rules for agents** (on the Agents page) are your own instructions every
agent follows when writing, such as tone, hashtags or length.
Agents receive them when they connect, from the `get_rules` tool, and from
`GET /api/agent-rules`.

Keys are **drafts only** unless you tick "Allow this agent to publish"; a
drafts-only agent writes the post and you publish it from **Posts**. Agents
can never make or revoke keys. Revoke a key on the Agents page and it stops
working at once. Only a hash of each key is stored.

The MCP endpoint always needs a key. The REST API needs one only when
`DASHBOARD_PASSWORD` is set; without a password the whole app is open, which
is fine only on your own computer.

### Security

- Without `DASHBOARD_PASSWORD` the app only works from the computer it runs
  on: Docker publishes it on `127.0.0.1:8080` only, and the backend refuses
  other host names and requests from other websites.
- To put it on a server: set `DASHBOARD_PASSWORD`, serve it over HTTPS
  through a reverse proxy, set `COOKIE_SECURE=true`, and change the port in
  `docker-compose.yml` if the proxy runs on another machine.
- Uploaded files are only ever shown as images or videos, or downloaded;
  the browser never runs them as pages.
- Treat agent keys like passwords. Give an agent "publish" only if you trust
  it to post without you checking first.

### Run for development

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp ../.env.example .env   # then fill it in
uvicorn app.main:app --reload
pytest

# Dashboard (in another terminal)
cd frontend
npm install
npm run dev               # http://localhost:5173, proxies /api to :8000
```

Before opening a pull request, run all checks (backend tests and a dashboard
build) from the project folder:

```bash
./check.sh
```

## Roadmap

1. App foundation
2. Write drafts and post them to Telegram (this)
3. Scheduling queue
4. Analytics
5. X/Twitter connector
