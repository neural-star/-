export type Row = Record<string, any>;
export const mode =
  localStorage.getItem("ni-workspace") === "demo" ? "demo" : "real";
export async function api(path: string, body?: unknown): Promise<any> {
  const response = await fetch("/api" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      "X-Workspace": mode,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  const data = await response.json();
  if (!response.ok)
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : JSON.stringify(data.detail),
    );
  return data;
}
export const stamp = (v?: string) =>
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
export const direction = (v: number) =>
  v == null ? "データ不足" : v > 0 ? "上昇方向" : v < 0 ? "下落方向" : "中立";
export const go = (path: string) => {
  location.hash = path;
};
