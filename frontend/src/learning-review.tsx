import { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "./generated-api";
import { api, stamp } from "./api";
import { Btn, Empty, Link, Notice, Panel, Tag, type Run } from "./components";

type Item = components["schemas"]["ReviewItem"];
type Page = components["schemas"]["ReviewPage"];
type Scan = components["schemas"]["ScanResult"];
const statusLabel = {
  ready: "機械条件OK・人の確認待ち",
  blocked: "条件不足",
  approved: "学習登録済み",
  excluded: "除外中",
};
function ReviewCard({ item, run, done }: { item: Item; run: Run; done: () => Promise<void> }) {
  const [attest, setAttest] = useState(false);
  const [quality, setQuality] = useState("");
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  async function decide(decision: "approve" | "exclude" | "reset") {
    setPending(true);
    await run(async () => {
      await api("/learning-review/" + encodeURIComponent(item.id) + "/decision", {
        decision,
        attest,
        quality: quality ? Number(quality) : null,
        note,
      });
      await done();
    });
    setPending(false);
  }
  return (
    <article className="panel compact">
      <div className="panel-head">
        <Link to={"news/" + item.news_id}>{item.title}</Link>
        <Tag tone={item.status === "ready" ? "accent" : "gold"}>{statusLabel[item.status]}</Tag>
      </div>
      <p className="small muted spaced">
        {item.symbol} · {item.category} · 全期間確定 {item.outcomes_complete_count}/6 · 確認{" "}
        {stamp(item.checked_at)}
      </p>
      <details className="spaced">
        <summary>機械確認の内訳</summary>
        <ul>
          {item.checks.map((check) => (
            <li key={check.code}>
              {check.passed ? "✓" : "未充足"} {check.label}
            </li>
          ))}
        </ul>
      </details>
      {item.block_reasons.length > 0 && (
        <p className="small gold spaced">{item.block_reasons.join(" / ")}</p>
      )}
      {item.status === "ready" && (
        <div className="spaced">
          <ul>
            {item.human_checks.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
          <label className="check spaced">
            <input
              type="checkbox"
              checked={attest}
              onChange={(event) => setAttest(event.target.checked)}
            />
            この記事・価格・来歴の品質を自分で確認しました
          </label>
          <label className="field spaced">
            品質スコア（利用者の申告・自動採点ではありません）
            <input
              className="control"
              type="number"
              min={0.8}
              max={1}
              step={0.01}
              value={quality}
              onChange={(event) => setQuality(event.target.value)}
            />
          </label>
        </div>
      )}
      {item.status !== "approved" && (
        <>
          <label className="field spaced">
            確認・除外のメモ（任意）
            <input
              className="control"
              maxLength={500}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </label>
          <div className="actions spaced">
            {item.status === "ready" && (
              <Btn
                primary
                disabled={
                  pending || !attest || !quality || Number(quality) < 0.8 || Number(quality) > 1
                }
                onClick={() => void decide("approve")}
              >
                品質を確認して登録
              </Btn>
            )}
            {item.status === "excluded" ? (
              <Btn disabled={pending} onClick={() => void decide("reset")}>
                再確認へ戻す
              </Btn>
            ) : (
              <Btn disabled={pending} onClick={() => void decide("exclude")}>
                候補から除外
              </Btn>
            )}
          </div>
        </>
      )}
    </article>
  );
}
export function LearningReviewPanel({
  symbol,
  run,
  refresh,
}: {
  symbol: string;
  run: Run;
  refresh: () => Promise<unknown>;
}) {
  const [page, setPage] = useState<Page | null>(null);
  const [offset, setOffset] = useState(0);
  const [cursor, setCursor] = useState(0);
  const [scan, setScan] = useState<Scan | null>(null);
  const [filter, setFilter] = useState("");
  const [pending, setPending] = useState(false);
  const request = useRef(0);
  const load = useCallback(async () => {
    const current = ++request.current;
    const next = await api<Page>(
      `/learning-review?limit=10&offset=${offset}&status=${filter}&symbol=${encodeURIComponent(symbol)}`,
    );
    if (current === request.current) setPage(next);
  }, [offset, filter, symbol]);
  useEffect(() => {
    void run(load);
    return () => {
      request.current += 1;
    };
  }, [load, run]);
  async function done() {
    await load();
    await refresh();
  }
  async function scanNext(start: number) {
    setPending(true);
    await run(async () => {
      const result = await api<Scan>("/learning-review/scan", {
        symbol,
        limit: 100,
        offset: start,
      });
      setScan(result);
      setCursor(result.next_offset);
      await load();
    });
    setPending(false);
  }
  return (
    <Panel title="学習事例のレビュー待ち一覧">
      <Notice>
        自動で学習には登録しません。ボタンを押すと保存済みデータだけで機械条件を確認し、人の品質確認が必要な事例を抽出します。既存の学習登録はこの一覧から変更しません。
      </Notice>
      <p className="small muted spaced">
        対象：{symbol || "全銘柄"}
        。1回100記事ずつ確認します。SBI確認・来歴・全6期間の価格が必要です。人による記事の妥当性や価格調整の確認を機械判定だけで代替しません。
      </p>
      <div className="actions spaced">
        <Btn disabled={pending} onClick={() => void scanNext(0)}>
          {pending ? "抽出中…" : "レビュー候補を抽出"}
        </Btn>
        {scan?.has_more && (
          <Btn disabled={pending} onClick={() => void scanNext(cursor)}>
            次の100記事を確認
          </Btn>
        )}
      </div>
      {scan && (
        <p className="small spaced" role="status">
          今回 {scan.processed_news}記事・{scan.evaluated_pairs}組を確認。
          {scan.has_more ? "未確認の記事があります。" : "最後まで確認しました。"}
        </p>
      )}
      {page && (
        <>
          <p className="small muted spaced">
            ワークスペース全体：確認待ち {page.counts.ready} / 条件不足 {page.counts.blocked} /
            登録済み {page.counts.approved} / 除外 {page.counts.excluded}
          </p>
          <label className="field spaced">
            確認候補の状態
            <select
              className="control"
              aria-label="確認候補の状態"
              value={filter}
              onChange={(event) => {
                setFilter(event.target.value);
                setOffset(0);
              }}
            >
              <option value="">すべて</option>
              {Object.entries(statusLabel).map(([id, text]) => (
                <option key={id} value={id}>
                  {text}
                </option>
              ))}
            </select>
          </label>
          <div className="stack spaced">
            {page.items.length ? (
              page.items.map((item) => (
                <ReviewCard
                  key={item.id + item.status + item.checked_at}
                  item={item}
                  run={run}
                  done={done}
                />
              ))
            ) : (
              <Empty>
                該当する確認候補はありません。まだ抽出していない場合は上のボタンから確認できます。
              </Empty>
            )}
          </div>
          <div className="actions spaced">
            <Btn disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 10))}>
              前の確認候補
            </Btn>
            <span>
              {page.total}件中 {page.total ? offset + 1 : 0}–{Math.min(offset + 10, page.total)}件
            </span>
            <Btn disabled={offset + 10 >= page.total} onClick={() => setOffset(offset + 10)}>
              次の確認候補
            </Btn>
          </div>
        </>
      )}
    </Panel>
  );
}
