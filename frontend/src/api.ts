// Compatibility boundary for legacy model/operation payloads; new projections use contracts.ts.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Row = Record<string, any>;
function readWorkspace(): "demo" | "real" {
  try {
    return localStorage.getItem("ni-workspace") === "demo" ? "demo" : "real";
  } catch {
    // Storage can be unavailable in private or tightly restricted browsers.
    return "real";
  }
}
export const mode = readWorkspace();
/** Switching isolated workspaces must not retain another workspace's article URL. */
export function changeWorkspace(next: "real" | "demo") {
  localStorage.setItem("ni-workspace", next);
  location.hash = "dashboard";
  location.reload();
}
export async function api<T = Row>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch("/api" + path, {
      method: body === undefined ? "GET" : "POST",
      headers: {
        "X-Workspace": mode,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
  } catch {
    throw new Error(
      "サーバーに接続できませんでした。起動状態・ネットワーク・Codespacesのポート転送を確認してください。",
    );
  }
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    throw new Error(
      `サーバーから期待する応答を受け取れませんでした（HTTP ${response.status}）。サーバーの起動状態やCodespacesへのログインを確認し、再読み込みしてください。`,
    );
  }
  if (!response.ok) {
    const payload =
      data && typeof data === "object" && !Array.isArray(data)
        ? (data as Record<string, unknown>)
        : {};
    const detail =
      typeof payload.detail === "string"
        ? payload.detail
        : "処理に失敗しました。入力と接続状態を確認してください。";
    const errorId =
      typeof payload.error_id === "string" && /^[a-zA-Z0-9_-]{1,64}$/.test(payload.error_id)
        ? `（調査ID: ${payload.error_id}）`
        : "";
    throw new Error(detail + errorId);
  }
  return data as T;
}
export const stamp = (v?: string | null) =>
  v
    ? new Intl.DateTimeFormat("ja-JP", {
        timeZone: "Asia/Tokyo",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      }).format(new Date(v)) + " JST"
    : "不明";
export const pct = (v: number | null | undefined) =>
  v == null ? "—" : (v > 0 ? "+" : "") + v.toFixed(2) + "%";
export const direction = (v: number | null | undefined) =>
  v == null ? "データ不足" : v > 0 ? "上昇方向" : v < 0 ? "下落方向" : "中立";
export const go = (path: string) => {
  location.hash = path;
};
