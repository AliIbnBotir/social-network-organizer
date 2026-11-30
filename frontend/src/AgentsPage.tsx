import { useCallback, useEffect, useState } from "react";
import { api, type Agent, type NewAgent } from "./api";
import type { ErrorHandler } from "./App";

const SERVER_NAME = "social-organizer";
const PLACEHOLDER = "YOUR_AGENT_KEY";

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString() : "never";
}

/** How to connect each kind of agent, filled in with this app's address and the key. */
function setupSnippets(origin: string, key: string) {
  const url = `${origin}/mcp`;
  return [
    {
      title: "Claude Code",
      hint: "Run in your terminal.",
      code: `claude mcp add --transport http ${SERVER_NAME} ${url} --header "Authorization: Bearer ${key}"`,
    },
    {
      title: "Gemini CLI",
      hint: "Add to ~/.gemini/settings.json.",
      code: JSON.stringify(
        { mcpServers: { [SERVER_NAME]: { httpUrl: url, headers: { Authorization: `Bearer ${key}` } } } },
        null,
        2,
      ),
    },
    {
      title: "Claude Desktop, Cursor and other MCP apps",
      hint: "Add to the app's MCP config file. Needs Node.js; mcp-remote bridges to this server.",
      code: JSON.stringify(
        {
          mcpServers: {
            [SERVER_NAME]: {
              command: "npx",
              args: ["-y", "mcp-remote", url, "--header", "Authorization:${AUTH_HEADER}"],
              env: { AUTH_HEADER: `Bearer ${key}` },
            },
          },
        },
        null,
        2,
      ),
    },
    {
      title: "Any other agent or script (REST API)",
      hint: `Same key, plain HTTP. The full API is described at ${origin}/api/docs.`,
      code:
        `curl -X POST ${origin}/api/posts \\\n` +
        `  -H "Authorization: Bearer ${key}" -H "Content-Type: application/json" \\\n` +
        `  -d '{"body": "Salom!", "language": "uz"}'`,
    },
  ];
}

/** Your own rules every agent follows when it writes posts. */
function RulesSection({ onError }: { onError: ErrorHandler }) {
  const [saved, setSaved] = useState<string | null>(null);
  const [rules, setRules] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.agentRules().then(
      (r) => {
        setSaved(r.rules);
        setRules(r.rules);
      },
      (e) => setStatus(onError(e)),
    );
  }, [onError]);

  const save = async () => {
    setBusy(true);
    setStatus(null);
    try {
      const r = await api.saveAgentRules(rules);
      setSaved(r.rules);
      setStatus("Saved. Agents get the new rules the next time they connect or ask for them.");
    } catch (e) {
      setStatus(onError(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section>
      <h2>Rules for agents</h2>
      <p className="muted">
        Every agent reads these before it writes a post. Add a rule whenever an agent gets something
        wrong: formatting, tone, hashtags, length, words to avoid.
      </p>
      <textarea
        rows={8}
        value={rules}
        onChange={(e) => setRules(e.target.value)}
        maxLength={10000}
        disabled={saved === null}
        placeholder="- Write plain text, no **bold**"
      />
      <div className="actions">
        <button className="primary" onClick={save} disabled={busy || saved === null || rules === saved}>
          Save rules
        </button>
        {status && <span className="muted">{status}</span>}
      </div>
    </section>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = () =>
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  return <button onClick={copy}>{copied ? "Copied" : "Copy"}</button>;
}

export default function AgentsPage({ onError }: { onError: ErrorHandler }) {
  const [agents, setAgents] = useState<Agent[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [canPublish, setCanPublish] = useState(false);
  const [busy, setBusy] = useState(false);
  const [created, setCreated] = useState<NewAgent | null>(null);

  const load = useCallback(
    () => api.agents().then(setAgents).catch((e) => setError(onError(e))),
    [onError],
  );
  useEffect(() => {
    load();
  }, [load]);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setCreated(await api.createAgent(name.trim(), canPublish));
      setName("");
      setCanPublish(false);
      await load();
    } catch (err) {
      setError(onError(err));
    } finally {
      setBusy(false);
    }
  };

  const togglePublish = (agent: Agent) =>
    api.updateAgent(agent.id, { can_publish: !agent.can_publish }).then(load, (e) => setError(onError(e)));

  const revoke = (agent: Agent) => {
    if (!confirm(`Revoke the key for "${agent.name}"? It stops working right away.`)) return;
    api.revokeAgent(agent.id).then(() => {
      if (created?.id === agent.id) setCreated(null);
      return load();
    }, (e) => setError(onError(e)));
  };

  const snippets = setupSnippets(window.location.origin, created?.key ?? PLACEHOLDER);

  return (
    <>
      {error && <p className="error">{error}</p>}

      <section>
        <h2>Agents</h2>
        <p className="muted">
          Let Claude, Gemini or any other AI agent write posts for you. Each agent gets its own key.
          Agents can always write and edit drafts; they can publish only if you allow it. You can
          revoke a key at any time.
        </p>

        <form className="agent-form card" onSubmit={create}>
          <label>
            Name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Claude on my laptop"
              maxLength={100}
              required
            />
          </label>
          <label className="checkbox">
            <input type="checkbox" checked={canPublish} onChange={(e) => setCanPublish(e.target.checked)} />
            Allow this agent to publish without me
          </label>
          <div>
            <button className="primary" disabled={busy || !name.trim()}>Make a key</button>
          </div>
        </form>

        {created && (
          <div className="card new-key">
            <p>
              <strong>Key for {created.name}.</strong> Copy it now: it won't be shown again.
            </p>
            <div className="key-row">
              <code>{created.key}</code>
              <CopyButton text={created.key} />
            </div>
          </div>
        )}

        {agents && agents.length > 0 && (
          <ul className="posts">
            {agents.map((a) => (
              <li key={a.id} className="card agent">
                <div className="post-meta">
                  <strong>{a.name}</strong>
                  <code className="muted">{a.hint}…</code>
                  <span className={`badge ${a.can_publish ? "published" : ""}`}>
                    {a.can_publish ? "Can publish" : "Drafts only"}
                  </span>
                </div>
                <p className="muted">
                  Made {when(a.created_at)}, last used {when(a.last_used_at)}.
                </p>
                <div className="actions">
                  <button className="link" onClick={() => togglePublish(a)}>
                    {a.can_publish ? "Drafts only" : "Allow publishing"}
                  </button>
                  <button className="link danger" onClick={() => revoke(a)}>Revoke</button>
                </div>
              </li>
            ))}
          </ul>
        )}
        {agents && agents.length === 0 && <p className="muted">No agents yet.</p>}
      </section>

      <RulesSection onError={onError} />

      <section>
        <h2>Connect an agent</h2>
        <p className="muted">
          {created
            ? "These already contain the key you just made."
            : `Make a key above, then replace ${PLACEHOLDER} with it.`}{" "}
          The agent must be able to reach {window.location.origin}.
        </p>
        {snippets.map((s) => (
          <div key={s.title} className="snippet">
            <div className="snippet-head">
              <strong>{s.title}</strong>
              <CopyButton text={s.code} />
            </div>
            <p className="muted">{s.hint}</p>
            <pre>{s.code}</pre>
          </div>
        ))}
        <p className="muted">
          Then ask your agent something like: "Write a Telegram post in Uzbek about our new opening
          hours and save it as a draft."
        </p>
      </section>
    </>
  );
}
