"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import QueryComposer from "./components/QueryComposer";
import ResultsTable from "./components/ResultsTable";
import SchemaPanel from "./components/SchemaPanel";
import SqlPanel from "./components/SqlPanel";
import { generateSql, getErrorMessage, getSchema, request } from "./lib/api";
import type { QueryResult, Table } from "./types";

type SavedQuery = { question: string; result: QueryResult };
type DatabaseSession = { id: string; name: string };

const fieldClass = "w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-blue-700";
const buttonClass = "rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50";
const secondaryClass = "rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-800 hover:bg-gray-100 disabled:opacity-50";

export default function Home() {
  const [token, setToken] = useState("");
  const [connection, setConnection] = useState<DatabaseSession | null>(null);
  const [schema, setSchema] = useState<Table[]>([]);
  const [schemaLoading, setSchemaLoading] = useState(true);
  const [schemaError, setSchemaError] = useState("");
  const [connectionError, setConnectionError] = useState("");
  const [connectionBusy, setConnectionBusy] = useState(false);
  const [reload, setReload] = useState(0);

  const [question, setQuestion] = useState("");
  const [followUp, setFollowUp] = useState<{ context: string; prompt: string } | null>(null);
  const [answer, setAnswer] = useState("");
  const [selected, setSelected] = useState<SavedQuery | null>(null);
  const [history, setHistory] = useState<SavedQuery[]>([]);
  const [queryBusy, setQueryBusy] = useState(false);
  const [queryError, setQueryError] = useState("");
  const requestInFlight = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    getSchema(token, connection?.id, AbortSignal.any([controller.signal, AbortSignal.timeout(20_000)])).then((tables) => {
      if (!controller.signal.aborted) setSchema(tables);
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setSchemaError(getErrorMessage(error));
    }).finally(() => {
      if (!controller.signal.aborted) setSchemaLoading(false);
    });
    return () => controller.abort();
  }, [connection, reload, token]);

  function checkSchema() {
    setSchemaError("");
    setSchemaLoading(true);
    setReload((value) => value + 1);
  }

  function clearQueries() {
    setQuestion("");
    setAnswer("");
    setFollowUp(null);
    setSelected(null);
    setHistory([]);
    setQueryError("");
  }

  async function connect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setConnectionBusy(true);
    setConnectionError("");
    try {
      const created = await request<{ connection_id: string; schema: Table[] }>("/connections", token, undefined, {
        method: "POST",
        body: JSON.stringify({
          host: String(data.get("host")).trim(),
          port: Number(data.get("port")),
          database: data.get("database"),
          username: data.get("username"),
          password: data.get("password"),
          db_schema: data.get("schema"),
          allow_sample_rows: data.has("samples"),
        }),
      });
      const oldConnection = connection;
      clearQueries();
      setSchema(created.schema);
      setSchemaError("");
      setSchemaLoading(false);
      setConnection({ id: created.connection_id, name: String(data.get("database")) });
      form.reset();
      if (oldConnection) {
        await request<void>("/connections/current", token, oldConnection.id, { method: "DELETE" });
      }
    } catch (error) {
      setConnectionError(getErrorMessage(error));
    } finally {
      setConnectionBusy(false);
    }
  }

  async function disconnect() {
    if (!connection) return;
    setConnectionBusy(true);
    setConnectionError("");
    try {
      await request<void>("/connections/current", token, connection.id, { method: "DELETE" });
      clearQueries();
      setSchema([]);
      setConnection(null);
      checkSchema();
    } catch (error) {
      setConnectionError(getErrorMessage(error));
    } finally {
      setConnectionBusy(false);
    }
  }

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const original = question.trim();
    const clarification = followUp ? [followUp.context, answer.trim()].filter(Boolean).join("\n") : "";
    if (requestInFlight.current || !original || (followUp && !answer.trim())) return;
    requestInFlight.current = true;
    setQueryBusy(true);
    setQueryError("");
    try {
      const reply = await generateSql(original, clarification || undefined, token, connection?.id);
      if ("clarification" in reply) {
        setFollowUp({ context: clarification, prompt: reply.clarification });
        setAnswer("");
      } else {
        const saved = { question: original, result: reply };
        setSelected(saved);
        setHistory((items) => [saved, ...items].slice(0, 10));
        setFollowUp(null);
        setAnswer("");
      }
    } catch (error) {
      setQueryError(getErrorMessage(error));
    } finally {
      requestInFlight.current = false;
      setQueryBusy(false);
    }
  }

  const busy = connectionBusy || queryBusy;
  return (
    <main className="min-h-screen bg-gray-50 p-4 text-gray-900 sm:p-8">
      <h1 className="mb-6 text-2xl font-bold">Text-to-SQL Generator</h1>

      <section className="mb-10" aria-labelledby="schema-heading">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <h2 id="schema-heading" className="text-lg font-semibold">Database Schema</h2>
          <button type="button" className={secondaryClass} onClick={checkSchema} disabled={busy || schemaLoading}>Refresh</button>
        </div>
        <div className="mb-4 text-sm">
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-gray-600">Active database <strong className="break-words text-gray-900">{connection?.name || "Default PostgreSQL"}</strong></p>
            {connection && <button type="button" className={secondaryClass} onClick={disconnect} disabled={busy}>Disconnect</button>}
          </div>
          <details className="mt-3">
            <summary className="cursor-pointer text-sm font-medium text-blue-700">Connect your PostgreSQL database</summary>
            <form onSubmit={connect} className="mt-3 max-w-xl space-y-3 rounded-lg border border-gray-200 bg-white p-4">
              <div className="grid grid-cols-[minmax(0,1fr)_88px] gap-3">
                <label className="text-sm">Host<input name="host" className={fieldClass} defaultValue="localhost" required /></label>
                <label className="text-sm">Port<input name="port" type="number" min={1} max={65535} className={fieldClass} defaultValue="5432" required /></label>
              </div>
              <label className="block text-sm">Database<input name="database" className={fieldClass} required /></label>
              <label className="block text-sm">Schema<input name="schema" className={fieldClass} defaultValue="public" required /></label>
              <label className="block text-sm">Read-only username<input name="username" className={fieldClass} autoComplete="off" required /></label>
              <label className="block text-sm">Password<input name="password" type="password" className={fieldClass} autoComplete="off" /></label>
              <label className="flex items-start gap-2 text-sm text-gray-700">
                <input name="samples" type="checkbox" className="mt-1" />
                Include limited numeric, date, and boolean sample values in the Groq prompt.
              </label>
              <button className={buttonClass} disabled={busy}>{connectionBusy ? "Connecting…" : "Connect database"}</button>
            </form>
          </details>
          <details className="mt-3">
            <summary className="cursor-pointer text-sm font-medium text-blue-700">App access token</summary>
            <form className="mt-3 flex max-w-md gap-2" onSubmit={(event) => {
              event.preventDefault();
              setToken(String(new FormData(event.currentTarget).get("token") || ""));
              setConnection(null);
              setSchema([]);
              clearQueries();
              checkSchema();
              event.currentTarget.reset();
            }}>
              <input className={fieldClass} name="token" type="password" autoComplete="off" aria-label="App access token" />
              <button className={secondaryClass} disabled={busy}>Apply</button>
            </form>
          </details>
          {connectionError && <p role="alert" className="mt-3 text-sm text-red-800">{connectionError}</p>}
        </div>
        <SchemaPanel schema={schema} loading={schemaLoading} error={schemaError} />
      </section>

      <section aria-labelledby="questions-heading">
        <h2 id="questions-heading" className="mb-3 text-lg font-semibold">Ask a Question</h2>
        <form className="space-y-3" onSubmit={ask}>
          <QueryComposer
            schema={schema}
            question={question}
            onQuestionChange={setQuestion}
            disabled={!!followUp || busy}
            loading={queryBusy}
            awaitingClarification={!!followUp}
          />
          <p className="text-sm text-gray-600">Questions and relevant schema metadata are sent to Groq.</p>
          {followUp && (
            <div className="rounded-lg border border-blue-200 bg-blue-50 p-3">
              <label htmlFor="clarification" className="mb-2 block text-sm font-medium">{followUp.prompt}</label>
              <input id="clarification" className={fieldClass} value={answer} onChange={(event) => setAnswer(event.target.value)} maxLength={Math.max(0, 2000 - followUp.context.length - (followUp.context ? 1 : 0))} required disabled={busy} />
            </div>
          )}
          {followUp && (
            <div className="flex flex-wrap gap-2">
              <button className={buttonClass} disabled={busy || !answer.trim()}>{queryBusy ? "Generating…" : "Send clarification"}</button>
              <button type="button" className={secondaryClass} disabled={busy} onClick={() => { setFollowUp(null); setAnswer(""); }}>Start over</button>
            </div>
          )}
          {queryBusy && <p role="status" className="text-sm text-gray-600">Generating and running SQL…</p>}
          {queryError && <p role="alert" className="text-sm text-red-800">{queryError}</p>}
        </form>
        {selected && (
          <section className="mt-5 space-y-3" aria-label="Query result">
              <SqlPanel key={selected.result.sql} sql={selected.result.sql} explanation={selected.result.explanation} question={selected.question} />
            <ResultsTable result={selected.result} />
          </section>
        )}
        {history.length > 0 && (
          <section className="mt-5 space-y-3" aria-label="Query history">
            <h2 className="font-semibold">Recent questions</h2>
            <ul className="mt-3 space-y-2">
              {history.map((item, index) => (
                <li key={index}>
                  <button type="button" className="text-left text-sm text-blue-800 underline underline-offset-2 disabled:opacity-50" disabled={busy}
                    onClick={() => { setQuestion(item.question); setSelected(item); setFollowUp(null); setAnswer(""); setQueryError(""); }}>
                    {item.question}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </section>
    </main>
  );
}
