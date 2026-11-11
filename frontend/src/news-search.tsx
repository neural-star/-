import { ExperienceDetails, ProfessionalNote } from "./experience-guide";
import { useExperience } from "./experience";
import type { News, Page, Stock, SourceStatus } from "./contracts";
import { ReactNode, useEffect, useState } from "react";
import { Plus, RefreshCw } from "lucide-react";
import { api, go, mode, stamp } from "./api";
import { Btn, Empty, Importer, Notice, Panel, Run } from "./components";

const categories = [
  "金融政策",
  "半導体・AI",
  "企業決算",
  "エネルギー",
  "地政学",
  "M&A",
  "規制・法律",
  "その他",
];
const initialFilters = {
  category: "",
  country: "",
  symbol: "",
  sector: "",
  from: "",
  until: "",
  occurred_from: "",
  occurred_until: "",
  analysis: "",
  sort: "new",
};
export function NewsSearch({
  query,
  onQuery,
  stocks,
  renderCard,
  run,
  refresh,
  sourceStatus,
}: {
  query: string;
  onQuery: (q: string) => void;
  stocks: Stock[];
  sourceStatus: SourceStatus[];
  renderCard: (n: News) => ReactNode;
  run: Run;
  refresh: () => Promise<unknown>;
}) {
  const { experience } = useExperience();
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const advancedVisible = experience !== "beginner" || advancedOpen;
  const [filters, setFilters] = useState(initialFilters);
  const [page, setPage] = useState(0);
  const [result, setResult] = useState<Page<News> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    setPage(0);
  }, [query]);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    const timer = window.setTimeout(() => {
      const params = new URLSearchParams({
        ...filters,
        q: query,
        limit: "25",
        offset: String(page * 25),
      });
      api<Page<News>>("/news/search?" + params)
        .then((data) => {
          if (!cancelled) setResult(data);
        })
        .catch((e) => {
          if (!cancelled) setError(e.message);
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, 250);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query, filters, page, revision]);
  function filter(key: string, value: string) {
    setPage(0);
    setFilters({ ...filters, [key]: value });
  }
  async function update() {
    await refresh();
    setRevision((n) => n + 1);
  }
  const activeCount = Object.entries(filters).filter(([key, value]) =>
    key === "sort" ? value !== "new" : !!value,
  ).length;
  const advancedCount = Object.entries(filters).filter(
    ([key, value]) =>
      !["category", "symbol"].includes(key) && (key === "sort" ? value !== "new" : !!value),
  ).length;
  return (
    <div className="flow">
      {experience === "beginner" && (
        <Notice>
          <strong>まずは気になる言葉で探しましょう</strong>
          <p className="spaced">
            下の見出しを押すと、記事の内容・出典・関連する会社を確認できます。キーワードを空にするとすべての取得済みニュースを表示します。
          </p>
        </Notice>
      )}
      <ProfessionalNote>
        <strong>ニュース・スクリーニング</strong>
        <p>
          最新版を25件ずつ表示。公開日と発生日を区別し、JSTで期間を指定します。未分析記事の影響度スコアは作りません。
        </p>
      </ProfessionalNote>
      <div className="actions">
        <Btn primary onClick={() => go("input")}>
          <Plus size={15} />
          ニュースを登録
        </Btn>
        {["bbc", "nhk"].map((provider) => (
          <Btn
            key={provider}
            disabled={mode === "demo"}
            onClick={() =>
              run(async () => {
                await api("/sync/" + provider, {});
                await update();
              })
            }
          >
            <RefreshCw size={14} />
            {provider.toUpperCase()}を取得
          </Btn>
        ))}
      </div>
      <Panel title="配信元の取得状況">
        <p className="small muted">
          以下は最終チェック時点の状態です。接続できても、記事が古い・配信が空の場合は最新データとして扱いません。鮮度は最新記事の公開日時から72時間を目安に確認します。
        </p>
        <div className="even spaced">
          {["bbc", "nhk"].map((provider) => {
            const source = sourceStatus.find((s) => s.provider === provider);
            const label =
              source?.status === "fetch_failed"
                ? "取得失敗・前回の成功情報を保持"
                : source?.status === "invalid"
                  ? "全項目が入力検証で不正"
                  : source?.status === "partial"
                    ? "一部スキップして取り込み済み"
                    : source?.freshness === "recent"
                      ? "公表から72時間以内"
                      : source?.freshness === "stale"
                        ? "古い記事・要確認"
                        : source?.freshness === "empty"
                          ? "配信記事なし・要確認"
                          : "未取得";
            return (
              <article className="panel compact" key={provider}>
                <div className="panel-head">
                  <h3>{provider.toUpperCase()}</h3>
                  <span
                    className={
                      "pill " +
                      (source?.freshness === "recent" &&
                      source.status !== "fetch_failed" &&
                      source.status !== "invalid"
                        ? "accent"
                        : "gold")
                    }
                  >
                    {label}
                  </span>
                </div>
                <p className="small muted">最終チェック {stamp(source?.checked_at)}</p>
                <p className="small muted">最新記事公開 {stamp(source?.latest_published_at)}</p>
                {source && (
                  <p className="small muted">
                    有効 {source.valid_count ?? source.count ?? 0}件
                    {source.new_count != null && <> · 新規 {source.new_count}件</>}
                    {source.duplicate_count != null && <> · 重複 {source.duplicate_count}件</>}
                    {source.skipped_count != null && <> · スキップ {source.skipped_count}件</>}
                    {source.age_hours != null && <> · 公表から{source.age_hours}時間（確認時点）</>}
                  </p>
                )}
                {!!source?.skipped_count && (
                  <ul className="small gold">
                    {Object.entries(source.reason_counts || {}).map(([reason, count]) => (
                      <li key={reason}>
                        {experience === "beginner"
                          ? {
                              missing_publication_time: "公開日時がない",
                              missing_timezone: "日時のタイムゾーンがない",
                              invalid_publication_time: "公開日時を読み取れない",
                              invalid_fields: "タイトルなどの入力条件を満たさない",
                              input_validation: "入力条件を満たさない",
                            }[reason] || "取り込み条件を満たさない項目"
                          : reason}
                        : {count}件
                      </li>
                    ))}
                  </ul>
                )}
                {(source?.message || source?.error) && (
                  <p className="small gold">{source.message || source.error}</p>
                )}
                {source && source.freshness !== "recent" && (
                  <p className="small gold spaced">
                    配信元の提供状況を確認するか、別の配信元・手動入力を利用してください。
                  </p>
                )}
              </article>
            );
          })}
        </div>
      </Panel>
      <Panel title="ニュースを絞り込む">
        {experience === "beginner" && (
          <div className="actions spaced">
            <button
              type="button"
              className="btn"
              aria-expanded={advancedOpen}
              onClick={() => setAdvancedOpen(!advancedOpen)}
            >
              {advancedOpen ? "詳しい条件を閉じる" : "日付・地域などで詳しく絞る"}
              {advancedCount ? `（${advancedCount}条件を設定中）` : ""}
            </button>
            {(activeCount > 0 || query) && (
              <Btn
                onClick={() => {
                  setPage(0);
                  setFilters(initialFilters);
                  onQuery("");
                }}
              >
                絞り込みを解除
              </Btn>
            )}
          </div>
        )}
        <div className="fields filter-grid">
          <label>
            キーワード
            <input
              value={query}
              onChange={(e) => onQuery(e.target.value)}
              placeholder="ニュース・ティッカーを検索"
            />
          </label>
          <label>
            カテゴリー
            <select value={filters.category} onChange={(e) => filter("category", e.target.value)}>
              <option value="">すべて</option>
              {categories.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          {advancedVisible && (
            <label>
              国・地域
              <input
                value={filters.country}
                onChange={(e) => filter("country", e.target.value)}
                placeholder="例：日本"
              />
            </label>
          )}
          {advancedVisible && (
            <label>
              業種
              <input
                value={filters.sector}
                onChange={(e) => filter("sector", e.target.value)}
                placeholder="例：半導体"
              />
            </label>
          )}
          <label>
            関連銘柄
            <select value={filters.symbol} onChange={(e) => filter("symbol", e.target.value)}>
              <option value="">すべて</option>
              {stocks.map((s) => (
                <option key={s.symbol}>{s.symbol}</option>
              ))}
            </select>
          </label>
          {advancedVisible && (
            <label>
              分析状態
              <select value={filters.analysis} onChange={(e) => filter("analysis", e.target.value)}>
                <option value="">すべて</option>
                <option value="groq">Groq分析済み</option>
                <option value="local">ローカル分析済み</option>
                <option value="none">Groq・ローカル未分析</option>
              </select>
            </label>
          )}
          {advancedVisible && (
            <label>
              並び順
              <select value={filters.sort} onChange={(e) => filter("sort", e.target.value)}>
                <option value="new">新着順</option>
                <option value="old">公開が古い順</option>
                <option value="related">関連銘柄数順</option>
              </select>
            </label>
          )}
          {advancedVisible && (
            <label>
              公開日から（JST）
              <input
                type="date"
                value={filters.from}
                onChange={(e) => filter("from", e.target.value)}
              />
            </label>
          )}
          {advancedVisible && (
            <label>
              公開日まで（JST）
              <input
                type="date"
                value={filters.until}
                onChange={(e) => filter("until", e.target.value)}
              />
            </label>
          )}
          {advancedVisible && (
            <label>
              発生日から（JST）
              <input
                type="date"
                value={filters.occurred_from}
                onChange={(e) => filter("occurred_from", e.target.value)}
              />
            </label>
          )}
          {advancedVisible && (
            <label>
              発生日まで（JST）
              <input
                type="date"
                value={filters.occurred_until}
                onChange={(e) => filter("occurred_until", e.target.value)}
              />
            </label>
          )}
        </div>
        <p className="small muted spaced">
          発生日時が不明な記事は、発生日による検索結果に含まれません。ローカル分析済みは実行記録の有無です。予測が保存済みとは限りません。
        </p>
      </Panel>
      {error && (
        <Notice error>
          {error}
          <Btn onClick={() => setRevision((n) => n + 1)}>再試行</Btn>
        </Notice>
      )}
      {loading && (
        <p className="small accent" role="status">
          ニュースを検索中…
        </p>
      )}
      <p className="small muted">
        {result?.total ?? 0}件 ·
        DB内の最新記事版を検索します。未分析の記事に重要度・影響度スコアは付けません。
      </p>
      <div className="feed" aria-busy={loading}>
        {result?.items.length ? (
          result.items.map(renderCard)
        ) : !loading && !error ? (
          <Empty>
            一致するニュースはありません。条件を変更するか、ニュースを取得・登録してください。
          </Empty>
        ) : null}
      </div>
      <div className="actions">
        <Btn disabled={page === 0 || loading} onClick={() => setPage(page - 1)}>
          前へ
        </Btn>
        <span>
          {page + 1} / {Math.max(1, Math.ceil((result?.total || 0) / 25))}
        </span>
        <Btn
          disabled={loading || (page + 1) * 25 >= (result?.total || 0)}
          onClick={() => setPage(page + 1)}
        >
          次へ
        </Btn>
      </div>
      <ExperienceDetails title="ファイルからニュースをまとめて取り込む">
        <Panel title="ニュースを一括取り込み">
          <Importer kind="news" run={run} done={update} />
        </Panel>
      </ExperienceDetails>
    </div>
  );
}
