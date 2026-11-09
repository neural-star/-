import React, { useState, useEffect, ReactNode } from "react";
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
  Menu,
  ArrowRight,
  Bell,
  Plus,
  Search,
  RefreshCw,
  ExternalLink,
  TrendingUp,
} from "lucide-react";
import { api, mode, Row, stamp, pct, direction, go } from "./api";
import {
  Empty,
  Notice,
  Panel,
  Btn,
  Link,
  Tag,
  Table,
  Chart,
  Importer,
  NewsForm,
  Run,
} from "./components";
import { SettingsView } from "./settings";
import { NewsSearch } from "./news-search";
import { NewsEvidence, GroqResult } from "./news-details";
import { ModelDiagnostics } from "./model-diagnostics";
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
] as const;
const cats = [
  "金融政策",
  "半導体・AI",
  "企業決算",
  "エネルギー",
  "地政学",
  "M&A",
  "規制・法律",
  "その他",
];
function App() {
  const [route, setRoute] = useState(location.hash.slice(1) || "dashboard"),
    [state, setState] = useState<Row | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [menu, setMenu] = useState(false),
    [notifications, setNotifications] = useState(false);
  const [query, setQuery] = useState(""),
    [category, setCategory] = useState("");
  const [detail, setDetail] = useState<Row | null>(null),
    [newsId, setNewsId] = useState(""),
    [selectionNews, setSelectionNews] = useState<Row | null>(null),
    [symbol, setSymbol] = useState(""),
    [analysis, setAnalysis] = useState<Row | null>(null),
    [history, setHistory] = useState<Row | null>(null),
    [compare, setCompare] = useState<Row | null>(null),
    [timeline, setTimeline] = useState<Row | null>(null),
    [stock, setStock] = useState<Row | null>(null),
    [reaction, setReaction] = useState("all"),
    [message, setMessage] = useState("");
  async function refresh() {
    const s = await api("/state");
    setState(s);
    return s;
  }
  const run: Run = async (fn) => {
    setError("");
    setMessage("");
    setBusy(true);
    try {
      return await fn();
    } catch (e) {
      setError((e as Error).message);
      return null;
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    run(refresh);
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
  }, []);
  useEffect(() => {
    if (!state) return;
    let cancelled = false;
    const [r, id] = route.split("/");
    run(async () => {
      if (r === "news" && id) {
        const d = await api("/news/" + id);
        if (!cancelled) {
          setDetail(d);
          setSelectionNews(d);
          setNewsId(id);
        }
      }
      if (r === "stock" && id) {
        const d = await api("/stocks/" + id);
        if (!cancelled) {
          setStock(d);
          setSymbol(id);
        }
      }
      if (r === "compare") {
        const d = await api("/predictions");
        if (!cancelled) setCompare(d);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [route, !!state]);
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
  const news: Row[] =
      selectionNews && !state.news.some((n: Row) => n.id === selectionNews.id)
        ? [...state.news, selectionNews]
        : state.news,
    stocks: Row[] = state.stocks,
    confirmed = stocks.filter((s) => s.status === "confirmed"),
    current = route.split("/")[0];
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
  function card(n: Row) {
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
            <span className="muted small">発生 {stamp(n.occurred_at)}</span>
          </div>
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
  function forecastTable(a: Row) {
    return (
      <>
        <Chart
          series={[
            {
              name: "予測異常リターン (%)",
              values: a.forecasts.map((f: Row) => f.value),
              color: "#74ded6",
            },
            {
              name: "90%予測区間 下限",
              values: a.forecasts.map((f: Row) => f.lower),
              color: "#73889c",
            },
            {
              name: "90%予測区間 上限",
              values: a.forecasts.map((f: Row) => f.upper),
              color: "#73889c",
            },
          ]}
        />
        <Table
          headers={["期間", "方向", "異常リターン", "90%予測区間", "状態"]}
          rows={a.forecasts.map((f: Row) => [
            f.horizon + "営業日",
            <span className={f.value > 0 ? "up" : f.value < 0 ? "down" : ""}>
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
    todayNews: Row[] =
      state.summary?.items ??
      news.filter(
        (n) =>
          new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" }).format(
            new Date(n.published_at),
          ) === today,
      );
  const watchedNews: Row[] =
    state.watched_news ?? news.filter((n) => watched("news", n.id));
  const categoryCount = (category: string) =>
    state.news_counts_by_category?.[category] ??
    news.filter((n) => n.category === category).length;
  let content: ReactNode;
  if (current === "dashboard")
    content = (
      <div className="flow">
        <div className="quad">
          {[
            [
              "保存ニュース",
              state.news_count ?? news.length,
              "配信元と記事版を保持",
            ],
            ["取扱確認済み", confirmed.length, "SBI確認元・日時を記録"],
            ["品質確認済み事例", state.learning.length, "全期間の実績確定後"],
            [
              "採用モデル",
              Object.values(state.active).filter(Boolean).length,
              "銘柄別・CPU推論",
            ],
          ].map(([l, v, n]) => (
            <div className="panel stat" key={l}>
              <small>{l}</small>
              <b>{v}</b>
              <p>{n}</p>
            </div>
          ))}
        </div>
        <div className="split">
          <div className="flow">
            <section className="hero">
              <div className="eyebrow">NEWS → EVIDENCE → LEARNING</div>
              <h2>
                {news[0]?.title || "ニュースから、市場の変化を読み解く。"}
              </h2>
              <p>
                {news.length
                  ? "原文を確かめ、過去の実績と比較し、予測の結果を記録する。"
                  : "まだニュースはありません。公開RSSを取得するか、記事を入力してリサーチを始めましょう。"}
              </p>
              <div className="actions spaced">
                <Btn
                  primary
                  onClick={() => go(news[0] ? "news/" + news[0].id : "input")}
                >
                  {news[0] ? "ニュース詳細" : "ニュースを登録"}
                  <ArrowRight size={15} />
                </Btn>
                <Btn onClick={() => go("global")}>世界のニュース</Btn>
              </div>
              <div className="hero-grid">
                <TrendingUp size={160} strokeWidth={0.7} />
              </div>
            </section>
            <div className="section-head">
              <h2>最新ニュース</h2>
              <Link to="global">すべてのニュース</Link>
            </div>
            <div className="feed">
              {news.length ? (
                news.slice(0, 8).map(card)
              ) : (
                <Empty>
                  実データの取得値はまだありません。
                  <p className="small muted spaced">
                    1. 対象市場でSBI取扱銘柄と価格を登録 → 2.
                    ニュースを取得・入力 → 3.
                    過去事例を検証し、データが揃ったら学習へ進みます。
                  </p>
                  <div className="actions spaced">
                    <Btn
                      onClick={() =>
                        run(async () => {
                          await api("/sync/bbc", {});
                          await refresh();
                        })
                      }
                    >
                      BBC経済ニュースを取得
                    </Btn>
                    <Link to="input">直接入力する</Link>
                    <Link to="coverage">対象市場を設定する</Link>
                  </div>
                </Empty>
              )}
            </div>
          </div>
          <div className="flow">
            <Panel
              title="ニュースの注目銘柄"
              right={<Tag tone="accent">取扱確認済み</Tag>}
            >
              {confirmed.length ? (
                confirmed.slice(0, 6).map((s) => (
                  <div className="stock-row" key={s.symbol}>
                    <div>
                      <Link to={"stock/" + s.symbol}>{s.symbol}</Link>
                      <span className="small muted">{s.name}</span>
                    </div>
                    <span>
                      {news.filter((n) => n.symbols.includes(s.symbol)).length}
                      件
                    </span>
                    <Tag>分析対象</Tag>
                  </div>
                ))
              ) : (
                <Empty>
                  取扱確認済み銘柄を登録してください。
                  <Link to="coverage">対象市場を設定</Link>
                </Empty>
              )}
            </Panel>
            <Panel title="テーマ別の動向">
              {cats.map((c) => (
                <div className="theme" key={c}>
                  <span>{c}</span>
                  <div className="meter">
                    <i
                      style={{
                        width:
                          (categoryCount(c) /
                            Math.max(1, state.news_count ?? news.length)) *
                            100 +
                          "%",
                      }}
                    />
                  </div>
                  <span>{categoryCount(c)}件</span>
                </div>
              ))}
            </Panel>
            <Panel title="ローカルAIで検証">
              <Cpu className="accent" />
              <p className="muted spaced">
                外部AIに送信せず、保存済みのニュースと価格から比較・学習します。
              </p>
              <div className="spaced">
                <Link to="local">ニュースを分析する</Link>
              </div>
            </Panel>
          </div>
        </div>
      </div>
    );
  else if (current === "input")
    content = (
      <Panel title="ニュースを直接入力">
        <NewsForm
          run={run}
          onDone={async (n) => {
            await refresh();
            go("news/" + n.id);
          }}
        />
      </Panel>
    );
  else if (current === "global")
    content = (
      <NewsSearch
        query={query}
        onQuery={setQuery}
        stocks={stocks}
        sourceStatus={state.source_status || []}
        renderCard={card}
        run={run}
        refresh={refresh}
      />
    );
  else if (current === "news")
    content = detail ? (
      <div className="flow">
        <Panel title={detail.title} right={<Tag>{detail.category}</Tag>}>
          <p className="muted">
            {detail.source} · {detail.country} · {detail.sector}
          </p>
          <div className="two-col spaced">
            <div>公開 {stamp(detail.published_at)}</div>
            <div>発生 {stamp(detail.occurred_at)}</div>
          </div>
          <p className="article-body">{detail.body || "本文未取得"}</p>
          <div className="actions">
            {detail.url && (
              <a
                className="btn"
                href={detail.url}
                target="_blank"
                rel="noreferrer"
              >
                原文を確認
                <ExternalLink size={14} />
              </a>
            )}
            <Btn onClick={() => watch("news", detail.id)}>
              {watched("news", detail.id) ? "ウォッチ解除" : "ウォッチに保存"}
            </Btn>
          </div>
          <div className="tags spaced">
            {[...new Set([...detail.symbols, ...detail.related])].map(
              (s: string) => (
                <Link key={s} to={"stock/" + s}>
                  {s}
                </Link>
              ),
            )}
          </div>
        </Panel>
        <NewsEvidence news={detail} />
        <Panel
          title="Groq ニュース分析"
          right={<Tag tone="violet">外部AI・推測を含む</Tag>}
        >
          <p className="muted small">
            実行するとタイトル・本文をGroqに送信します。結果は保存し再利用します。
          </p>
          <div className="actions spaced">
            <Btn
              primary
              disabled={mode === "demo"}
              onClick={() =>
                run(async () => {
                  await api("/news/" + detail.id + "/groq", {});
                  setDetail(await api("/news/" + detail.id));
                })
              }
            >
              {detail.groq ? "保存済み分析を表示" : "Groqで分析"}
            </Btn>
            <Tag tone={state.providers.groq ? "accent" : "gold"}>
              {state.providers.groq ? "APIキー設定済み" : "APIキー未設定"}
            </Tag>
          </div>
          {detail.groq ? (
            <GroqResult analysis={detail.groq} />
          ) : (
            <div className="spaced">
              <Empty>
                {detail.groq_error?.message ||
                  "未分析。Groqが利用できない場合もローカル分析は利用できます。"}
              </Empty>
            </div>
          )}
        </Panel>
        <div className="actions">
          <Btn
            primary
            onClick={() => {
              setNewsId(detail.id);
              setAnalysis(null);
              go("local");
            }}
          >
            ローカルAI分析
          </Btn>
          <Btn
            onClick={() => {
              setNewsId(detail.id);
              go("history");
            }}
          >
            過去の類似事例
          </Btn>
          <Link to="timeline">影響期間を比較</Link>
        </div>
      </div>
    ) : (
      <Empty>ニュースを読み込み中…</Empty>
    );
  else if (current === "summary")
    content = (
      <div className="flow">
        <Notice>
          {state.summary?.date_jst || today}（日本時間）の公開ニュース{" "}
          {state.summary?.total ?? todayNews.length}
          件。取得済み記事を地域・テーマ別に表示します。
          {(state.summary?.total ?? 0) > todayNews.length && (
            <>
              {" "}
              一覧は最新{todayNews.length}
              件です。全件は世界のニュースから日付で検索してください。
            </>
          )}
        </Notice>
        {[...new Set(todayNews.map((n) => n.country))].map((c) => (
          <Panel key={c} title={c}>
            {todayNews.filter((n) => n.country === c).map(card)}
          </Panel>
        ))}
        {!todayNews.length && (
          <Empty>
            本日公開されたニュースはまだありません。
            <Link to="global">ニュースを取得する</Link>
          </Empty>
        )}
        <Panel title="本日のテーマ別件数">
          <div className="tags">
            {cats.map((c) => (
              <Tag key={c}>
                {c}{" "}
                {state.summary?.category_counts?.[c] ??
                  todayNews.filter((n) => n.category === c).length}
                件
              </Tag>
            ))}
          </div>
        </Panel>
      </div>
    );
  else if (current === "local")
    content = (
      <div className="flow">
        <Notice>
          完全ローカル処理 · 推論・類似検索・学習で外部AI APIは呼び出しません。
        </Notice>
        <Panel title="分析するニュースと銘柄">
          {choose()}
          <div className="actions spaced">
            <Btn
              primary
              disabled={!newsId}
              onClick={() =>
                run(async () => {
                  const a = await api("/local/analyze", {
                    news_id: newsId,
                    symbol,
                  });
                  setAnalysis(a);
                  setSymbol(a.symbol);
                })
              }
            >
              <Cpu size={15} />
              ローカルで分析
            </Btn>
            <Link to="input">新しいニュースを入力</Link>
          </div>
          {!confirmed.length && (
            <p className="small gold spaced">
              分析にはSBI取扱確認済みの銘柄が必要です。
            </p>
          )}
        </Panel>
        {analysis && (
          <>
            <Panel
              title="期間ごとの予測"
              right={
                <Tag tone="accent">
                  CPU · {analysis.model_version || "モデル未採用"}
                </Tag>
              }
            >
              {analysis.reason && <Notice>{analysis.reason}</Notice>}
              <div className="tags spaced">
                <Tag>{analysis.category}</Tag>
                <Tag>参照事例 {analysis.reference_count}件</Tag>
                <Tag>確信度：数値化しません</Tag>
              </div>
              {forecastTable(analysis)}
              <p className="muted small spaced">{analysis.explanation}</p>
              <p className="muted small">{analysis.schedule.condition}</p>
              <p className="small muted">
                学習データ範囲{" "}
                {analysis.data_range?.map(stamp).join(" 〜 ") || "なし"}
              </p>
              <div className="actions spaced">
                <Btn
                  primary
                  disabled={
                    !analysis.forecasts.some((f: Row) => f.value != null)
                  }
                  onClick={() =>
                    run(async () => {
                      await api("/predictions", { news_id: newsId, symbol });
                      await refresh();
                      go("compare");
                    })
                  }
                >
                  予測を固定して保存
                </Btn>
              </div>
            </Panel>
            <Panel title="過去の類似ニュース">
              <p className="small muted">{analysis.similar.method}</p>
              {analysis.similar.items.length ? (
                analysis.similar.items.map((n: Row) => (
                  <div key={n.id} className="spaced">
                    <Link to={"news/" + n.id}>{n.title}</Link>
                    <span className="small muted">
                      {" "}
                      類似度 {n.similarity.toFixed(3)}
                    </span>
                  </div>
                ))
              ) : (
                <Empty>比較できる過去のニュースがありません。</Empty>
              )}
            </Panel>
          </>
        )}
      </div>
    );
  else if (current === "history")
    content = (
      <div className="flow">
        <Panel title="過去事例と実際の株価反応">
          {choose()}
          <div className="actions spaced">
            <Btn
              primary
              disabled={!newsId || !symbol}
              onClick={() =>
                run(async () =>
                  setHistory(await api("/history/" + newsId + "/" + symbol)),
                )
              }
            >
              類似事例・実績を検索
            </Btn>
          </div>
        </Panel>
        {history && (
          <>
            <Panel title="選択ニュースの実際の反応">
              <p className="small muted">
                {history.current.schedule.condition}
              </p>
              <Table
                headers={[
                  "期間",
                  "実際のリターン",
                  "市場リターン",
                  "異常リターン",
                  "状態",
                ]}
                rows={history.current.outcomes.map((o: Row) => [
                  o.horizon + "営業日",
                  pct(o.raw_return),
                  pct(o.benchmark_return),
                  pct(o.abnormal_return),
                  o.status,
                ])}
              />
              <div className="actions spaced">
                <Btn
                  onClick={() =>
                    run(async () => {
                      if (
                        !confirm(
                          "ニュースと銘柄の関連、調整済み価格の出典、イベント時刻の品質を確認済みですか？",
                        )
                      )
                        return;
                      await api("/learning", {
                        news_id: newsId,
                        symbol,
                        quality: 1,
                      });
                      setMessage("品質確認済み学習候補に登録しました");
                      await refresh();
                    })
                  }
                >
                  品質を確認して学習候補に登録
                </Btn>
              </div>
            </Panel>
            <Panel title="類似する過去ニュース">
              <p className="muted small">
                {history.method} ·
                過去事例は因果関係や将来の再現を保証しません。
              </p>
              {history.items.length ? (
                history.items.map((n: Row) => (
                  <div className="spaced" key={n.id}>
                    <Link to={"news/" + n.id}>{n.title}</Link>
                    <p className="small muted">
                      {stamp(n.published_at)} · {n.source} · 類似度{" "}
                      {n.similarity.toFixed(3)}
                    </p>
                    <Chart
                      series={[
                        {
                          name: "実際のリターン",
                          values: n.event.outcomes.map(
                            (o: Row) => o.raw_return,
                          ),
                          color: "#bbaeff",
                        },
                        {
                          name: "異常リターン",
                          values: n.event.outcomes.map(
                            (o: Row) => o.abnormal_return,
                          ),
                          color: "#74ded6",
                        },
                      ]}
                    />
                  </div>
                ))
              ) : (
                <Empty>同じ銘柄の過去事例がありません。</Empty>
              )}
            </Panel>
          </>
        )}
      </div>
    );
  else if (current === "timeline")
    content = (
      <div className="flow">
        <Panel title="カテゴリー別の反応期間">
          <div className="fields">
            <label>
              対象銘柄
              <select
                value={symbol}
                onChange={(e) => {
                  setSymbol(e.target.value);
                  setTimeline(null);
                }}
              >
                <option value="">銘柄を選択</option>
                {confirmed.map((s) => (
                  <option key={s.symbol}>{s.symbol}</option>
                ))}
              </select>
            </label>
            <label>
              カテゴリー
              <select
                value={category}
                onChange={(e) => {
                  setCategory(e.target.value);
                  setTimeline(null);
                }}
              >
                <option value="">すべて</option>
                {cats.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            </label>
            <label>
              ニュースの方向（語句による仮分類）
              <select
                value={reaction}
                onChange={(e) => {
                  setReaction(e.target.value);
                  setTimeline(null);
                }}
              >
                <option value="all">すべて</option>
                <option value="positive">ポジティブ語句</option>
                <option value="negative">ネガティブ語句</option>
              </select>
            </label>
          </div>
          <div className="spaced">
            <Btn
              primary
              disabled={!symbol}
              onClick={() =>
                run(async () =>
                  setTimeline(
                    await api(
                      "/timeline?symbol=" +
                        encodeURIComponent(symbol) +
                        "&category=" +
                        encodeURIComponent(category) +
                        "&direction=" +
                        reaction,
                    ),
                  ),
                )
              }
            >
              期間を比較
            </Btn>
          </div>
        </Panel>
        {timeline && (
          <Panel title="期間別の異常リターン">
            <Notice>{timeline.note}</Notice>
            <Chart
              series={[
                {
                  name: "平均異常リターン",
                  values: timeline.items.map((r: Row) => r.mean),
                  color: "#74ded6",
                },
                {
                  name: "下位10%",
                  values: timeline.items.map((r: Row) => r.p10),
                  color: "#ffa1a6",
                },
                {
                  name: "上位10%",
                  values: timeline.items.map((r: Row) => r.p90),
                  color: "#bbaeff",
                },
              ]}
            />
            <Table
              headers={["期間", "事例数", "平均", "中央値", "標準偏差", "状態"]}
              rows={timeline.items.map((r: Row) => [
                r.horizon + "営業日",
                r.count,
                pct(r.mean),
                pct(r.median),
                pct(r.std),
                r.count < 20 ? "参考データ不足" : "観測済み",
              ])}
            />
          </Panel>
        )}
      </div>
    );
  else if (current === "compare")
    content = (
      <div className="flow">
        <div className="actions">
          <Btn
            onClick={() =>
              run(async () => {
                setCompare(await api("/predictions"));
                await refresh();
              })
            }
          >
            <RefreshCw size={14} />
            保存済み価格で実績を照合
          </Btn>
          <Link to="local">新しい予測</Link>
        </div>
        <Notice>
          予測日時・モデル・入力ニュース・学習範囲は保存後に変更できません。実績は調整済み価格が揃った時点で固定します。
        </Notice>
        {compare?.metrics && (
          <Panel title="予測性能">
            <div className="quad">
              {[
                ["評価件数", compare.metrics.count],
                ["MAE", compare.metrics.mae.toFixed(3) + " pp"],
                ["RMSE", compare.metrics.rmse.toFixed(3) + " pp"],
                [
                  "方向一致率",
                  (compare.metrics.direction_accuracy * 100).toFixed(1) + "%",
                ],
                ["MSE", compare.metrics.mse.toFixed(3) + " pp²"],
                [
                  "区間カバレッジ",
                  (compare.metrics.coverage * 100).toFixed(1) + "%",
                ],
              ].map(([l, v]) => (
                <div className="stat" key={l}>
                  <small>{l}</small>
                  <b>{v}</b>
                </div>
              ))}
            </div>
            <p className="small muted spaced">{compare.unit}</p>
          </Panel>
        )}
        {compare?.items.length ? (
          compare.items.map((p: Row) => (
            <Panel
              key={p.id}
              title={p.news.title}
              right={<Tag>{p.stock.symbol}</Tag>}
            >
              <p className="muted small">
                予測 {stamp(p.created_at)} · モデル {p.model_version} · 記録{" "}
                {p.id.slice(0, 8)}
              </p>
              <Chart
                series={[
                  {
                    name: "予測異常リターン",
                    values: p.comparison.map((o: Row) => o.value),
                    color: "#74ded6",
                  },
                  {
                    name: "実際の異常リターン",
                    values: p.comparison.map((o: Row) => o.abnormal_return),
                    color: "#bbaeff",
                  },
                ]}
              />
              <Table
                headers={[
                  "期間",
                  "予測",
                  "実際",
                  "異常リターン実績",
                  "誤差 pp",
                  "方向一致",
                  "区間内",
                  "状態",
                ]}
                rows={p.comparison.map((o: Row) => [
                  o.horizon + "日",
                  pct(o.value),
                  pct(o.raw_return),
                  pct(o.abnormal_return),
                  o.error?.toFixed(3) ?? "—",
                  o.direction_match == null
                    ? "—"
                    : o.direction_match
                      ? "一致"
                      : "不一致",
                  o.in_interval == null ? "—" : o.in_interval ? "内" : "外",
                  o.status,
                ])}
              />
              <div className="actions spaced">
                <Btn
                  onClick={() =>
                    run(async () => {
                      if (
                        !confirm(
                          "関連銘柄・出典・価格・イベント日時の品質を確認済みですか？",
                        )
                      )
                        return;
                      await api("/learning", {
                        news_id: p.news.id,
                        prediction_id: p.id,
                        symbol: p.stock.symbol,
                        quality: 1,
                      });
                      setMessage("学習候補に登録しました");
                      await refresh();
                    })
                  }
                >
                  品質を確認して学習候補へ
                </Btn>
              </div>
            </Panel>
          ))
        ) : (
          <Empty>
            予測はまだ保存されていません。データ不足の場合は数値を作らず、学習と採用を待ちます。
          </Empty>
        )}
      </div>
    );
  else if (current === "training")
    content = (
      <div className="flow">
        <Panel title="学習データの蓄積">
          <div className="trio">
            <div className="stat">
              <small>品質確認済み候補</small>
              <b>{state.learning.length}</b>
            </div>
            <div className="stat">
              <small>最低件数 / 銘柄</small>
              <b>{state.settings.minimum}</b>
            </div>
            <div className="stat">
              <small>カテゴリー最低件数</small>
              <b>{state.settings.category_minimum}</b>
            </div>
          </div>
          <p className="muted small spaced">
            時間順に学習・区間校正・評価を分離し、20営業日分の観測窓と価格の利用可能時刻をパージします。手動で学習し、改善条件を満たす場合のみ採用できます。
          </p>
          <div className="fields spaced">
            <label>
              対象銘柄
              <select
                value={symbol}
                onChange={(e) => setSymbol(e.target.value)}
              >
                <option value="">銘柄を選択</option>
                {confirmed.map((s) => (
                  <option key={s.symbol}>{s.symbol}</option>
                ))}
              </select>
            </label>
          </div>
          <div className="actions spaced">
            <Btn
              primary
              disabled={!symbol}
              onClick={() =>
                run(async () => {
                  await api("/models/train/" + symbol, {});
                  await refresh();
                  setMessage("学習・評価が完了しました");
                })
              }
            >
              CPUで学習・比較評価
            </Btn>
            <Link to="settings">再学習条件を変更</Link>
          </div>
          <Table
            headers={["カテゴリー", "候補数"]}
            rows={cats.map((c) => [
              c,
              state.learning_counts_by_category?.[c] ??
                state.learning.filter(
                  (l: Row) =>
                    news.find((n) => n.id === l.news_id)?.category === c,
                ).length,
            ])}
          />
        </Panel>
        <Panel title="モデルのバージョンと評価">
          {state.models.length ? (
            state.models
              .slice()
              .reverse()
              .map((m: Row) => (
                <article className="model-card" key={m.id}>
                  <div className="panel-head">
                    <h3>
                      {m.id} · {m.symbol}
                    </h3>
                    <Tag
                      tone={state.active[m.symbol] === m.id ? "accent" : "gold"}
                    >
                      {state.active[m.symbol] === m.id
                        ? "使用中"
                        : m.status === "rejected"
                          ? "改善条件未達"
                          : m.status}
                    </Tag>
                  </div>
                  <p className="small muted">
                    学習 {m.counts.fitting}件 / 区間校正 {m.counts.calibration}
                    件 / 評価 {m.counts.test}件 / パージ {m.counts.purged}件
                  </p>
                  <p className="small muted">
                    データ {stamp(m.data_start)} 〜 {stamp(m.data_end)} ·
                    評価開始 {stamp(m.test_start)}
                  </p>
                  <Table
                    headers={[
                      "比較モデル",
                      "MAE pp",
                      "RMSE pp",
                      "方向一致率",
                      "区間カバレッジ",
                    ]}
                    rows={[
                      "candidate",
                      "past_mean",
                      "nearest_news",
                      "previous",
                    ].map((k) => [
                      (
                        {
                          candidate: "新モデル",
                          past_mean: "過去平均",
                          nearest_news: "類似ニュース",
                          previous: "旧モデル／初回は過去平均",
                        } as Row
                      )[k],
                      m.report[k].mae.toFixed(3),
                      m.report[k].rmse.toFixed(3),
                      (m.report[k].direction_accuracy * 100).toFixed(1) + "%",
                      m.report[k].coverage == null
                        ? "—"
                        : (m.report[k].coverage * 100).toFixed(1) + "%",
                    ])}
                  />
                  <ModelDiagnostics report={m.report} />
                  <div className="actions spaced">
                    <Btn
                      primary
                      disabled={
                        !m.eligible ||
                        state.active[m.symbol] === m.id ||
                        m.status === "adopted"
                      }
                      onClick={() =>
                        run(async () => {
                          await api("/models/" + m.id + "/activate", {});
                          await refresh();
                        })
                      }
                    >
                      改善を確認して採用
                    </Btn>
                    {m.status === "adopted" &&
                      state.active[m.symbol] !== m.id && (
                        <Btn
                          onClick={() =>
                            run(async () => {
                              await api("/models/" + m.id + "/rollback", {});
                              await refresh();
                            })
                          }
                        >
                          このモデルへロールバック
                        </Btn>
                      )}
                  </div>
                </article>
              ))
          ) : (
            <Empty>
              学習済みモデルはありません。過去事例の価格を取り込み、品質確認後に学習候補へ登録してください。
            </Empty>
          )}
        </Panel>
        <Panel title="学習の実行履歴">
          <Table
            headers={["実行日時", "銘柄", "状態", "詳細"]}
            rows={state.training_runs
              .slice()
              .reverse()
              .map((r: Row) => [
                stamp(r.at),
                r.symbol,
                r.status,
                r.error || r.model_id,
              ])}
          />
        </Panel>
      </div>
    );
  else if (current === "coverage")
    content = (
      <div className="flow">
        <Notice>
          SBI証券の取扱いは自動認定しません。実際に確認した出典と日時を記録してください。ベンチマークは同じ市場・取引日の系列を登録します。
        </Notice>
        <Panel title="対象市場・銘柄">
          <Table
            headers={[
              "企業 / ティッカー",
              "市場 / 通貨",
              "業種",
              "取扱確認",
              "確認元 / 日時",
              "学習候補 / モデル",
            ]}
            rows={stocks.map((s) => [
              <Link to={"stock/" + s.symbol}>
                {s.name} / {s.symbol}
              </Link>,
              s.market + " / " + s.currency,
              s.sector,
              <Tag tone={s.status === "confirmed" ? "accent" : "gold"}>
                {s.status === "confirmed"
                  ? "確認済み"
                  : s.status === "unavailable"
                    ? "取扱なし"
                    : s.status === "expired"
                      ? "確認期限切れ"
                      : "未確認"}
              </Tag>,
              <>
                {s.verification_source || "未登録"}
                <br />
                {stamp(s.verified_at)}
                {s.verification_expires_at && (
                  <>
                    <br />
                    期限 {stamp(s.verification_expires_at)}
                  </>
                )}
              </>,
              state.learning.filter((r: Row) => r.symbol === s.symbol).length +
                "件 / " +
                (state.active[s.symbol] || "データ不足"),
            ])}
          />
        </Panel>
        <Panel title="銘柄リストを登録・更新">
          <Importer kind="stocks" run={run} done={refresh} />
          <p className="small muted spaced">
            同じsymbolは更新します。対応市場:
            XNYS、XTKS、XHKG、XLON、XPAR、XSES。その他市場は追加実装が必要です。
          </p>
        </Panel>
        <Panel title="終値・ベンチマークを取り込み">
          <Importer kind="prices" run={run} done={refresh} />
          <p className="small muted spaced">
            計算には同一条件の調整済み終値（adjusted=true）が必要です。sessionは現地取引日、available_atは終値確定後の利用可能時刻です。株式分割・配当の扱いは出典で確認してください。
          </p>
        </Panel>
      </div>
    );
  else if (current === "stock")
    content = stock ? (
      <div className="flow">
        <Panel
          title={stock.name + " · " + stock.symbol}
          right={
            <Tag>
              {stock.status === "confirmed"
                ? "SBI取扱確認済み"
                : stock.status === "expired"
                  ? "SBI確認期限切れ"
                  : "取扱未確認"}
            </Tag>
          }
        >
          <p className="muted">
            {stock.country} · {stock.market} · {stock.currency} · {stock.sector}
          </p>
          <p className="small muted spaced">
            確認元 {stock.verification_source || "未登録"} ·{" "}
            {stamp(stock.verified_at)}
            {stock.verification_expires_at && (
              <> · 確認期限 {stamp(stock.verification_expires_at)}</>
            )}
          </p>
          <p className="small muted">ベンチマーク {stock.benchmark}</p>
          <div className="actions spaced">
            <Btn onClick={() => watch("stock", stock.symbol)}>
              {watched("stock", stock.symbol)
                ? "ウォッチ解除"
                : "ウォッチに保存"}
            </Btn>
            <Btn
              disabled={mode === "demo"}
              onClick={() =>
                run(async () => {
                  const r = await api(
                    "/stocks/" + stock.symbol + "/prices",
                    {},
                  );
                  setStock(await api("/stocks/" + stock.symbol));
                  setMessage(r.note);
                  await refresh();
                })
              }
            >
              Alpha Vantageから価格を取得
            </Btn>
          </div>
          {stock.prices.length ? (
            <>
              <div className="stat spaced">
                <small>最終観測終値 · {stock.prices.at(-1).source}</small>
                <b>
                  {stock.prices.at(-1).close.toFixed(2)} {stock.currency}
                </b>
                <p>
                  {stock.prices.at(-1).session} ·{" "}
                  {stamp(stock.prices.at(-1).available_at)}
                </p>
              </div>
              <Chart
                series={[
                  {
                    name: "保存済み終値（" + stock.currency + "）",
                    values: stock.prices.map((p: Row) => p.close),
                    color: "#74ded6",
                  },
                ]}
              />
              <p className="small muted">
                横軸: {stock.prices[0].session} 〜 {stock.prices.at(-1).session}
                （取引日順）
              </p>
              <p className="small gold">
                {stock.prices.at(-1).adjusted
                  ? "調整済み価格"
                  : "未調整価格：学習・異常リターン計算対象外"}
              </p>
            </>
          ) : (
            <Empty>株価はまだ取得されていません。</Empty>
          )}
        </Panel>
        <Panel title="関連ニュース">
          {stock.news.length ? (
            stock.news.slice(0, 15).map(card)
          ) : (
            <Empty>関連付けられたニュースはありません。</Empty>
          )}
        </Panel>
      </div>
    ) : (
      <Empty>銘柄を読み込み中…</Empty>
    );
  else if (current === "watch")
    content = (
      <div className="flow">
        <Panel title="保存したニュース">
          {watchedNews.length ? (
            watchedNews.map(card)
          ) : (
            <Empty>ニュースカードのしおりを押して保存してください。</Empty>
          )}
        </Panel>
        <Panel title="保存した銘柄">
          {stocks
            .filter((s) => watched("stock", s.symbol))
            .map((s) => (
              <div className="stock-row" key={s.symbol}>
                <Link to={"stock/" + s.symbol}>
                  {s.name} · {s.symbol}
                </Link>
                <span>
                  {news.filter((n) => n.symbols.includes(s.symbol)).length}記事
                </span>
                <Btn onClick={() => watch("stock", s.symbol)}>解除</Btn>
              </div>
            ))}
          {!stocks.some((s) => watched("stock", s.symbol)) && (
            <Empty>銘柄詳細からウォッチに追加できます。</Empty>
          )}
        </Panel>
      </div>
    );
  else content = <SettingsView state={state} run={run} refresh={refresh} />;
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
        <aside
          className={"sidebar " + (menu ? "open" : "")}
          aria-label="画面メニュー"
        >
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
            {[
              ["ニュース", NAV.slice(0, 5)],
              ["ローカル AI", NAV.slice(5, 10)],
              ["ワークスペース", NAV.slice(10)],
            ].map(([label, links]: any) => (
              <div className="navgroup" key={label}>
                <div className="nav-label">{label}</div>
                {links.map(([id, text, Icon]: any) => (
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
            ))}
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
                {state.notifications.some((n: Row) => !n.read) && (
                  <i className="notification-dot" />
                )}
              </button>
              <select
                className="mode-select"
                aria-label="データモード"
                value={mode}
                onChange={(e) => {
                  localStorage.setItem("ni-workspace", e.target.value);
                  location.reload();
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
                state.notifications.map((n: Row) => (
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
                  {current === "dashboard" ? "マーケット・ブリーフ" : heading}
                </h1>
                <p>
                  {current === "dashboard"
                    ? "世界の重要ニュースを、波及する銘柄と過去の市場反応から読み解く。"
                    : "ニュースを理解し、記録し、過去の実績から検証する。"}
                </p>
              </div>
              <div className="head-actions">
                <Tag>{today} / JST</Tag>
                {current !== "input" && (
                  <Btn onClick={() => go("input")}>
                    <Plus size={14} />
                    ニュース入力
                  </Btn>
                )}
              </div>
            </header>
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
            <div
              className={"content " + (busy ? "is-busy" : "")}
              aria-busy={busy}
            >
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
createRoot(document.getElementById("root")!).render(<App />);
