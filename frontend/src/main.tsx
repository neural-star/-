import { ExperienceProvider, ExperienceSwitcher, useExperience } from "./experience";
import { useWorkspace } from "./use-workspace";
import type { News, Stock, LocalAnalysis } from "./contracts";
import type { ScreenContext } from "./screen-context";
import { DocsView } from "./screens/docs";
import { DashboardView } from "./screens/dashboard";
import { InputView } from "./screens/input";
import { GlobalView } from "./screens/global";
import { NewsView } from "./screens/news";
import { SummaryView } from "./screens/summary";
import { LocalView } from "./screens/local";
import { HistoryView } from "./screens/history";
import { TimelineView } from "./screens/timeline";
import { CompareView } from "./screens/compare";
import { TrainingView } from "./screens/training";
import { CoverageView } from "./screens/coverage";
import { StockView } from "./screens/stock";
import { WatchView } from "./screens/watch";
import { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import {
  LayoutDashboard,
  Globe2,
  List,
  History,
  Bookmark,
  Cpu,
  Activity,
  Target,
  Layers,
  ChartColumn,
  Settings,
  BookOpen,
  Menu,
  Bell,
  Plus,
  Search,
  TrendingUp,
} from "lucide-react";
import { api, mode, changeWorkspace, Row, stamp, pct, direction, go } from "./api";
import { Empty, Notice, Btn, Link, Tag, Table, Chart } from "./components";
import { SettingsView } from "./settings";
import "./style.css";
const NAV = [
  ["dashboard", "ダッシュボード", LayoutDashboard],
  ["global", "世界のニュース", Globe2],
  ["summary", "今日のまとめ", List],
  ["history", "過去の類似事例", History],
  ["watch", "ウォッチリスト", Bookmark],
  ["local", "ニュースを分析", Cpu],
  ["timeline", "影響期間", Activity],
  ["compare", "予測と実績", Target],
  ["training", "学習とモデル", Layers],
  ["coverage", "対象市場", ChartColumn],
  ["settings", "設定", Settings],
  ["docs", "Docs・使い方", BookOpen],
] as const;

const BEGINNER_NAV_LABELS: Record<string, string> = {
  dashboard: "ホーム",
  global: "ニュースを探す",
  summary: "今日のニュース",
  watch: "気になるもの",
  settings: "設定",
  docs: "Docs・使い方",
};

function App() {
  const { experience } = useExperience();
  const {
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
  } = useWorkspace();
  if (!state)
    return (
      <div className="boot">
        <Cpu size={36} />
        <h1>NEWS INTELLIGENCE</h1>
        {error ? (
          <Notice error>
            {error}
            <Btn onClick={() => run(refresh)}>再試行</Btn>
          </Notice>
        ) : (
          <p>ワークスペースを読み込み中…</p>
        )}
      </div>
    );
  const news: News[] =
      selectionNews && !state.news.some((n) => n.id === selectionNews.id)
        ? [...state.news, selectionNews]
        : state.news,
    stocks: Stock[] = state.stocks,
    confirmed = stocks.filter((s) => s.status === "confirmed"),
    current = route.split("/")[0];
  const beginnerHeadings: Record<string, string> = {
    dashboard: "ニュースから始めよう",
    global: "ニュースを探す",
    summary: "今日のニュースを知る",
    watch: "気になるニュースと銘柄",
    local: "ニュースの影響を調べる",
    history: "似たニュースの結果を見る",
    timeline: "いつ影響が出たかを見る",
    compare: "予測の結果を確認する",
    training: "分析モデルを管理する",
    coverage: "分析する銘柄とデータを準備する",
    news: "ニュースを読む・調べる",
    stock: "企業と関連ニュースを見る",
    settings: "設定",
  };
  const heading =
    NAV.find((n) => n[0] === current)?.[1] ||
    ({
      news: "ニュース詳細・AI分析",
      stock: "銘柄詳細",
      input: "ニュースを登録",
    }[current] ??
      "NEWS INTELLIGENCE");
  async function watch(kind: string, target: string) {
    await run(async () => {
      await api("/watch", { kind, target });
      await refresh();
    });
  }
  const watched = (kind: string, id: string) =>
    state.watch.some((w: Row) => w.kind === kind && w.target === id);
  function card(n: News) {
    return (
      <article className="story" key={n.id}>
        <div>
          <div className="tags">
            <Tag>{n.category}</Tag>
            {n.symbols.map((t: string) => (
              <a href={"#stock/" + t} className="pill" key={t}>
                {t}
              </a>
            ))}
          </div>
          <p className="story-meta">
            {n.source} · {n.country} · 公開 {stamp(n.published_at)}
          </p>
          <h3>
            <a href={"#news/" + n.id}>{n.title}</a>
          </h3>
          <p className="excerpt">{n.body?.slice(0, 160)}</p>
          <div className="actions spaced">
            <Link to={"news/" + n.id}>ニュースを分析</Link>
            {experience !== "beginner" && (
              <span className="muted small">発生 {stamp(n.occurred_at)}</span>
            )}
          </div>
          {experience === "professional" && (
            <div className="story-provenance" aria-label="記事の時点情報">
              <span>入手 {stamp(n.feature_at || n.observed_at || n.created_at)}</span>
              <span>記事版 {n.id.slice(0, 12)}</span>
              <span>{n.provenance_status || "入手根拠未確認"}</span>
            </div>
          )}
        </div>
        <button
          className="icon-btn"
          aria-label={watched("news", n.id) ? "ウォッチ解除" : "ウォッチに保存"}
          aria-pressed={watched("news", n.id)}
          onClick={() => watch("news", n.id)}
        >
          <Bookmark size={16} />
        </button>
      </article>
    );
  }
  function choose() {
    return (
      <div className="fields">
        <label>
          対象ニュース
          <select
            aria-label="対象ニュース"
            value={newsId}
            onChange={(e) => {
              setNewsId(e.target.value);
              setAnalysis(null);
              setHistory(null);
            }}
          >
            <option value="">ニュースを選択</option>
            {news.map((n) => (
              <option key={n.id} value={n.id}>
                {n.title} · {stamp(n.published_at)}
              </option>
            ))}
          </select>
        </label>
        <label>
          分析銘柄（取扱確認済みのみ）
          <select
            aria-label="分析銘柄"
            value={symbol}
            onChange={(e) => {
              setSymbol(e.target.value);
              setAnalysis(null);
              setHistory(null);
            }}
          >
            <option value="">自動推定／銘柄を選択</option>
            {confirmed.map((s) => (
              <option key={s.symbol} value={s.symbol}>
                {s.symbol} · {s.name}
              </option>
            ))}
          </select>
        </label>
      </div>
    );
  }
  function forecastTable(a: LocalAnalysis) {
    return (
      <>
        <Chart
          series={[
            {
              name: "予測異常リターン (%)",
              values: a.forecasts.map((f) => f.value),
              color: "#74ded6",
            },
            {
              name: "参考区間 下限",
              values: a.forecasts.map((f) => f.lower),
              color: "#73889c",
            },
            {
              name: "参考区間 上限",
              values: a.forecasts.map((f) => f.upper),
              color: "#73889c",
            },
          ]}
        />
        <Table
          headers={["期間", "方向", "異常リターン", "参考区間", "状態"]}
          rows={a.forecasts.map((f) => [
            f.horizon + "営業日",
            <span className={(f.value ?? 0) > 0 ? "up" : (f.value ?? 0) < 0 ? "down" : ""}>
              {direction(f.value)}
            </span>,
            pct(f.value),
            f.lower == null ? "—" : pct(f.lower) + " 〜 " + pct(f.upper),
            f.status,
          ])}
        />
      </>
    );
  }
  const today = new Intl.DateTimeFormat("sv-SE", {
      timeZone: "Asia/Tokyo",
    }).format(new Date()),
    todayNews: News[] =
      state.summary?.items ??
      news.filter(
        (n) =>
          new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" }).format(
            new Date(n.published_at),
          ) === today,
      );
  const watchedNews: News[] = state.watched_news ?? news.filter((n) => watched("news", n.id));
  const categoryCount = (category: string) =>
    state.news_counts_by_category?.[category] ?? news.filter((n) => n.category === category).length;
  const screenProps: ScreenContext = {
    state,
    run,
    refresh,
    news,
    stocks,
    confirmed,
    query,
    setQuery,
    detail,
    setDetail,
    newsId,
    setNewsId,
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
    category,
    setCategory,
    reaction,
    setReaction,
    setMessage,
    card,
    choose,
    forecastTable,
    today,
    todayNews,
    watchedNews,
    categoryCount,
    watch,
    watched,
  };
  const screens: Record<string, ReactNode> = {
    dashboard: <DashboardView {...screenProps} />,
    docs: <DocsView state={state} />,
    input: <InputView {...screenProps} />,
    global: <GlobalView {...screenProps} />,
    news: <NewsView {...screenProps} />,
    summary: <SummaryView {...screenProps} />,
    local: <LocalView {...screenProps} />,
    history: <HistoryView {...screenProps} />,
    timeline: <TimelineView {...screenProps} />,
    compare: <CompareView {...screenProps} />,
    training: <TrainingView {...screenProps} />,
    coverage: <CoverageView {...screenProps} />,
    stock: <StockView {...screenProps} />,
    watch: <WatchView {...screenProps} />,
  };
  const content =
    current === "settings" ? (
      <SettingsView state={state} run={run} refresh={refresh} />
    ) : (
      (screens[current] ?? (
        <Empty>
          このページは見つかりません。<Link to="dashboard">ホームへ戻る</Link>
          <Link to="docs">使い方を確認</Link>
        </Empty>
      ))
    );
  return (
    <>
      <a
        className="skip"
        href="#main-content"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("main-content")?.focus();
        }}
      >
        本文へ移動
      </a>
      <div className="layout">
        <aside className={"sidebar " + (menu ? "open" : "")} aria-label="画面メニュー">
          <a className="brand" href="#dashboard">
            <span className="mark">
              <TrendingUp />
            </span>
            <span>
              <strong>NEWS INTELLIGENCE</strong>
              <small>MARKET RESEARCH DESK</small>
            </span>
          </a>
          <nav className="nav">
            {experience === "beginner" ? (
              <>
                <div className="navgroup">
                  <div className="nav-label">まずはここから</div>
                  {NAV.filter(([id]) =>
                    ["dashboard", "global", "summary", "watch", "settings", "docs"].includes(id),
                  ).map(([id, text, Icon]) => (
                    <a
                      className="nav-link"
                      href={"#" + id}
                      aria-current={current === id ? "page" : undefined}
                      key={id}
                    >
                      <Icon size={17} />
                      {BEGINNER_NAV_LABELS[id] || text}
                    </a>
                  ))}
                </div>
                <details
                  className="experience-advanced-nav"
                  key={current}
                  open={
                    ["local", "history", "timeline", "compare", "training", "coverage"].includes(
                      current,
                    )
                      ? true
                      : undefined
                  }
                >
                  <summary>詳しい機能</summary>
                  {NAV.filter(([id]) =>
                    ["local", "history", "timeline", "compare", "training", "coverage"].includes(
                      id,
                    ),
                  ).map(([id, text, Icon]) => (
                    <a
                      className="nav-link"
                      href={"#" + id}
                      aria-current={current === id ? "page" : undefined}
                      key={id}
                    >
                      <Icon size={16} />
                      {beginnerHeadings[id] || text}
                    </a>
                  ))}
                </details>
              </>
            ) : (
              (
                [
                  ["ニュース", NAV.slice(0, 5)],
                  ["ローカル AI", NAV.slice(5, 10)],
                  ["ワークスペース", NAV.slice(10)],
                ] as const
              ).map(([label, links]) => (
                <div className="navgroup" key={label}>
                  <div className="nav-label">{label}</div>
                  {links.map(([id, text, Icon]) => (
                    <a
                      className="nav-link"
                      href={"#" + id}
                      aria-current={current === id ? "page" : undefined}
                      key={id}
                    >
                      <Icon size={16} />
                      {text}
                    </a>
                  ))}
                </div>
              ))
            )}
          </nav>
          <div className="sidebar-footer">
            <span className="accent">● ローカル ワークスペース</span>
            <p>SQLite · CPU INFERENCE</p>
            <p>ニュースを根拠に、結果で学ぶ。</p>
          </div>
        </aside>
        <div className="main">
          <header className="top">
            <div className="top-start">
              <button
                className="icon-btn menu-button"
                aria-label="メニューを開く"
                aria-expanded={menu}
                onClick={() => setMenu(!menu)}
              >
                <Menu size={18} />
              </button>
              <span className="top-section">MARKET RESEARCH DESK / JP</span>
              <span className="mobile-brand">NEWS INTELLIGENCE</span>
            </div>
            <div className="top-end">
              <ExperienceSwitcher />
              <label className="top-search">
                <Search size={15} />
                <input
                  aria-label="ニュースを検索"
                  placeholder="ニュース・銘柄を検索"
                  value={query}
                  onChange={(e) => {
                    setQuery(e.target.value);
                    if (current !== "global") go("global");
                  }}
                />
              </label>
              <button
                className="icon-btn notification-button"
                aria-label="通知"
                aria-expanded={notifications}
                onClick={() => {
                  setNotifications(!notifications);
                  if (!notifications)
                    run(async () => {
                      await api("/notifications/read", {});
                      await refresh();
                    });
                }}
              >
                <Bell size={16} />
                {state.notifications.some((n) => !n.read) && <i className="notification-dot" />}
              </button>
              <select
                className="mode-select"
                aria-label="データモード"
                value={mode}
                onChange={(e) => {
                  try {
                    changeWorkspace(e.target.value as "real" | "demo");
                  } catch {
                    setError(
                      "データモードを保存できません。ブラウザの保存設定を確認してください。現在のデータモードを維持します。",
                    );
                  }
                }}
              >
                <option value="real">実データ</option>
                <option value="demo">デモ（架空）</option>
              </select>
            </div>
          </header>
          {notifications && (
            <div className="notifications panel">
              <h2>アプリ内通知</h2>
              {state.notifications.length ? (
                state.notifications.map((n) => (
                  <p className="spaced" key={n.id}>
                    <Link to={n.link}>{n.title}</Link>
                    <span className="small muted"> {stamp(n.created_at)}</span>
                  </p>
                ))
              ) : (
                <Empty>
                  新しい通知はありません。ウォッチ銘柄の新着ニュース・予測実績をここに表示します。
                </Empty>
              )}
            </div>
          )}
          <main className="view" id="main-content" tabIndex={-1}>
            <header className="head">
              <div>
                <div className="eyebrow">
                  {current === "dashboard"
                    ? "01 / MARKET BRIEF"
                    : "RESEARCH / " + current.toUpperCase()}
                </div>
                <h1>
                  {experience === "beginner"
                    ? beginnerHeadings[current] || heading
                    : current === "dashboard"
                      ? "マーケット・ブリーフ"
                      : heading}
                </h1>
                <p>
                  {current === "dashboard"
                    ? "世界の重要ニュースを、波及する銘柄と過去の市場反応から読み解く。"
                    : "ニュースを理解し、記録し、過去の実績から検証する。"}
                </p>
              </div>
              <div className="head-actions">
                <Link to="docs">使い方</Link>
                <Tag>{today} / JST</Tag>
                {current !== "input" && (
                  <Btn onClick={() => go("input")}>
                    <Plus size={14} />
                    ニュース入力
                  </Btn>
                )}
              </div>
            </header>
            {experience === "professional" && (
              <div className="professional-workbar" aria-label="調査ワークスペース">
                <div className="tags">
                  <Tag>PRO WORKSPACE</Tag>
                  <span>更新 {stamp(state.asof)}</span>
                  <span>確認済み {confirmed.length}銘柄</span>
                  <span>採用モデル {Object.values(state.active).filter(Boolean).length}</span>
                </div>
                <div className="actions">
                  <Link to="history">類似事例</Link>
                  <Link to="timeline">期間別統計</Link>
                  <Link to="compare">実績照合</Link>
                  <Link to="training">モデル診断</Link>
                </div>
              </div>
            )}
            {mode === "demo" && (
              <div className="banner">
                <Tag tone="gold">DEMO DATA</Tag>
                すべて架空のニュース・価格です。実データとは別のDBに保存しています。
              </div>
            )}
            {busy && (
              <div className="loading-bar" role="status">
                処理中…
              </div>
            )}
            {error && (
              <div role="alert" className="spaced">
                <Notice error>
                  {error}
                  <button className="text-btn" onClick={() => setError("")}>
                    閉じる
                  </button>
                </Notice>
              </div>
            )}
            {message && (
              <div role="status" className="notice spaced">
                {message}
              </div>
            )}
            <div className={"content " + (busy ? "is-busy" : "")} aria-busy={busy}>
              {content}
            </div>
          </main>
          <footer className="view-footer">
            NEWS INTELLIGENCE /
            情報分析・研究用。予測は統計的推定であり、売買推奨ではありません。時刻は特記がなければJST。
          </footer>
        </div>
      </div>
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  <ExperienceProvider>
    <App />
  </ExperienceProvider>,
);
