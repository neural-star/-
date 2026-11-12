import { useEffect, useRef, useState } from "react";
import { Btn, Empty, Table, Tag } from "./components";

interface Endpoint {
  method: string;
  path: string;
  summary: string;
}

const methods = new Set(["get", "post", "put", "patch", "delete", "head", "options", "trace"]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function readEndpoints(value: unknown): Endpoint[] {
  if (!isRecord(value) || !isRecord(value.paths)) throw new Error("invalid_schema");
  const result: Endpoint[] = [];
  for (const [path, operations] of Object.entries(value.paths)) {
    if (!path.startsWith("/") || !isRecord(operations)) continue;
    for (const [method, operation] of Object.entries(operations)) {
      if (!methods.has(method) || !isRecord(operation)) continue;
      result.push({
        method: method.toUpperCase(),
        path,
        summary: typeof operation.summary === "string" ? operation.summary : "説明未登録",
      });
    }
  }
  return result.sort((a, b) => a.path.localeCompare(b.path) || a.method.localeCompare(b.method));
}

export function ApiReference() {
  const [endpoints, setEndpoints] = useState<Endpoint[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const request = useRef<AbortController | null>(null);
  useEffect(
    () => () => {
      const controller = request.current;
      request.current = null;
      controller?.abort();
    },
    [],
  );

  async function load() {
    if (loading) return;
    const controller = new AbortController();
    request.current = controller;
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    setLoading(true);
    setError("");
    try {
      // Read only the application's schema. Never execute any documented endpoint
      // or follow a server URL from the returned definition.
      const response = await fetch("/openapi.json", {
        method: "GET",
        signal: controller.signal,
        credentials: "same-origin",
        redirect: "error",
      });
      if (!response.ok) throw new Error("schema_unavailable");
      const schema: unknown = await response.json();
      if (!controller.signal.aborted) setEndpoints(readEndpoints(schema));
    } catch {
      if (request.current === controller) {
        setError("API定義を読み込めませんでした。サーバーへの接続を確認して再試行してください。");
      }
    } finally {
      window.clearTimeout(timeout);
      if (request.current === controller) {
        request.current = null;
        setLoading(false);
      }
    }
  }

  const needle = query.trim().toLocaleLowerCase();
  const visible = endpoints?.filter((endpoint) =>
    `${endpoint.method} ${endpoint.path} ${endpoint.summary}`.toLocaleLowerCase().includes(needle),
  );
  return (
    <div className="flow spaced" aria-busy={loading}>
      <p className="small muted">
        このサーバーのOpenAPI定義から、操作一覧を読み取り専用で表示します。記事の送信や掲載APIの実行は行いません。外部CDNへの接続は不要です。
      </p>
      <div className="actions">
        <Btn onClick={load} disabled={loading}>
          {loading
            ? "API定義を読み込み中…"
            : endpoints
              ? "API定義を再読み込み"
              : "API定義を読み込む"}
        </Btn>
        <Tag>読み取り専用</Tag>
      </div>
      {error && (
        <p className="small gold" role="alert">
          {error}
        </p>
      )}
      {endpoints && (
        <>
          <label className="docs-search">
            <span className="small">API一覧を絞り込む</span>
            <span className="docs-search-field">
              <input
                type="search"
                placeholder="例：news、groq、GET"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </span>
          </label>
          <p className="small muted" role="status">
            {visible?.length ?? 0} / {endpoints.length}操作
          </p>
          {visible?.length ? (
            <Table
              headers={["メソッド", "パス", "概要"]}
              rows={visible.map((endpoint) => [
                <Tag>{endpoint.method}</Tag>,
                <code>{endpoint.path}</code>,
                endpoint.summary,
              ])}
            />
          ) : (
            <Empty>一致するAPIはありません。検索語を変更してください。</Empty>
          )}
        </>
      )}
    </div>
  );
}
