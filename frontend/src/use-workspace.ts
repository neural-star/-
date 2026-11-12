import { useState, useEffect, useCallback, useRef } from "react";
import { api, mode } from "./api";
import type {
  WorkspaceState,
  NewsDetail,
  News,
  StockDetail,
  LocalAnalysis,
  HistoryResult,
  PredictionReport,
  TimelineResult,
} from "./contracts";
import type { Run } from "./components";
let demoInitialization: Promise<unknown> | undefined;
function initializeDemo() {
  return (demoInitialization ??= api("/workspaces/demo/initialize", {}).catch((error) => {
    demoInitialization = undefined;
    throw error;
  }));
}
export function useWorkspace() {
  const pending = useRef(0);
  const [route, setRoute] = useState(location.hash.slice(1) || "dashboard"),
    [state, setState] = useState<WorkspaceState | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [menu, setMenu] = useState(false),
    [notifications, setNotifications] = useState(false);
  const [query, setQuery] = useState(""),
    [category, setCategory] = useState("");
  const [detail, setDetail] = useState<NewsDetail | null>(null),
    [newsId, setNewsId] = useState(""),
    [selectionNews, setSelectionNews] = useState<News | null>(null),
    [symbol, setSymbol] = useState(""),
    [analysis, setAnalysis] = useState<LocalAnalysis | null>(null),
    [history, setHistory] = useState<HistoryResult | null>(null),
    [compare, setCompare] = useState<PredictionReport | null>(null),
    [timeline, setTimeline] = useState<TimelineResult | null>(null),
    [stock, setStock] = useState<StockDetail | null>(null),
    [reaction, setReaction] = useState("all"),
    [message, setMessage] = useState("");
  const refresh = useCallback(async () => {
    if (mode === "demo") await initializeDemo();
    const s = await api<WorkspaceState>("/dashboard");
    const normalized = s;
    setState(normalized);
    return normalized;
  }, []);
  const run: Run = useCallback(async <T>(fn: () => Promise<T>): Promise<T | null> => {
    setError("");
    setMessage("");
    pending.current += 1;
    setBusy(true);
    try {
      return await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "処理に失敗しました。もう一度お試しください。");
      return null;
    } finally {
      pending.current -= 1;
      if (pending.current === 0) setBusy(false);
    }
  }, []);
  useEffect(() => {
    void run(refresh);
    const h = () => {
      setRoute(location.hash.slice(1) || "dashboard");
      setMenu(false);
      setError("");
      setMessage("");
      setDetail(null);
      setStock(null);
    };
    addEventListener("hashchange", h);
    return () => removeEventListener("hashchange", h);
  }, [run, refresh]);
  const ready = state !== null;
  useEffect(() => {
    if (!ready) return;
    document.getElementById("main-content")?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  }, [route, ready]);
  useEffect(() => {
    if (!ready) return;
    let cancelled = false;
    const [r, id] = route.split("/");
    run(async () => {
      if (r === "news" && id) {
        const d = await api<NewsDetail>("/news/" + id);
        if (!cancelled) {
          setDetail(d);
          setSelectionNews(d);
          setNewsId(id);
        }
      }
      if (r === "stock" && id) {
        const d = await api<StockDetail>("/stocks/" + id);
        if (!cancelled) {
          setStock(d);
          setSymbol(id);
        }
      }
      if (r === "compare") {
        const d = await api<PredictionReport>("/predictions");
        if (!cancelled) setCompare(d);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [route, ready, run]);
  return {
    route,
    state,
    error,
    setError,
    busy,
    menu,
    setMenu,
    notifications,
    setNotifications,
    query,
    setQuery,
    category,
    setCategory,
    detail,
    setDetail,
    newsId,
    setNewsId,
    selectionNews,
    symbol,
    setSymbol,
    analysis,
    setAnalysis,
    history,
    setHistory,
    compare,
    setCompare,
    timeline,
    setTimeline,
    stock,
    setStock,
    reaction,
    setReaction,
    message,
    setMessage,
    refresh,
    run,
  };
}
