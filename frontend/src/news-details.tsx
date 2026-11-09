import React from "react";
import { Row, stamp } from "./api";
import { Empty, Link, Notice, Panel, Table, Tag } from "./components";

const provenance = (value?: string) =>
  value === "user_attested"
    ? "利用者が履歴の根拠を申告"
    : value === "synthetic"
      ? "合成デモ"
      : value === "legacy_unverified"
        ? "旧データ・入手時刻の確認が必要"
        : "取得時刻を記録";
export function NewsEvidence({ news }: { news: Row }) {
  return (
    <Panel title="記事の入手時刻と版">
      <p className="small muted">
        公開日時は記事が公表された時刻、入手日時はこのアプリに取り込んだ時刻です。過去の記事を後から取り込んだだけでは、当時の予測に使えた根拠にはなりません。
      </p>
      <div className="tags spaced">
        <Tag>{provenance(news.provenance_status)}</Tag>
        <Tag>入手 {stamp(news.observed_at || news.created_at)}</Tag>
        <Tag>
          特徴量利用可能{" "}
          {stamp(news.feature_at || news.observed_at || news.created_at)}
        </Tag>
      </div>
      <div className="spaced">
        <Table
          headers={["版の識別子", "入手日時", "利用可能日時", "根拠の状態"]}
          rows={(news.revisions || []).map((revision: Row) => [
            <code>{revision.id?.slice(0, 12) || "—"}</code>,
            stamp(revision.observed_at),
            stamp(revision.feature_at),
            provenance(revision.provenance_status),
          ])}
        />
      </div>
    </Panel>
  );
}
const asTexts = (value: unknown): string[] =>
  Array.isArray(value)
    ? (value.filter((v) => typeof v === "string") as string[])
    : typeof value === "string"
      ? [value]
      : [];
function TextList({ value }: { value: unknown }) {
  const texts = asTexts(value);
  return texts.length ? (
    <ul>
      {texts.map((text, i) => (
        <li key={i}>{text}</li>
      ))}
    </ul>
  ) : (
    <p className="muted small">取得できた記述はありません。</p>
  );
}
export function GroqResult({ analysis }: { analysis: Row }) {
  const result = analysis.result || {};
  return (
    <div className="analysis-text spaced">
      <section>
        <h3>概要</h3>
        <TextList value={result.summary} />
      </section>
      <section className="evidence-facts">
        <div className="panel-head">
          <h3>記事内で確認した事実</h3>
          <Tag tone="accent">原文と照合</Tag>
        </div>
        <TextList value={result.facts} />
      </section>
      <Notice>
        以下はAIによる解釈・推測です。原文で確認できる事実や、実際の市場反応とは区別してください。
      </Notice>
      <section>
        <h3>なぜ重要か</h3>
        <TextList value={result.importance} />
      </section>
      <section>
        <h3>経済・市場への影響の可能性</h3>
        <TextList value={result.economy} />
      </section>
      <section>
        <h3>関連銘柄と影響の仮説</h3>
        <div className="stack spaced">
          {Array.isArray(result.related_stocks) &&
          result.related_stocks.length ? (
            result.related_stocks.map((stock: Row, i: number) => (
              <article className="panel compact" key={stock.symbol || i}>
                <div className="panel-head">
                  <Link to={"stock/" + stock.symbol}>{stock.symbol}</Link>
                  <Tag
                    tone={
                      stock.direction === "上昇"
                        ? "up"
                        : stock.direction === "下落"
                          ? "down"
                          : ""
                    }
                  >
                    {stock.direction || "方向不明"}
                  </Tag>
                </div>
                <p>{stock.reason || "根拠の記述なし"}</p>
                <p className="small muted spaced">
                  想定期間 {stock.horizon || "未指定"}
                </p>
              </article>
            ))
          ) : (
            <Empty>関連する確認済み銘柄の記述はありません。</Empty>
          )}
        </div>
      </section>
      <section>
        <h3>反対方向に作用する要因</h3>
        <TextList value={result.counter_factors} />
      </section>
      <section>
        <h3>不確実性</h3>
        <TextList value={result.uncertainties} />
      </section>
      <p className="small muted">
        配信元 {analysis.source || "未記録"} · 対象記事公開{" "}
        {stamp(analysis.published_at)}
        <br />
        {analysis.model} · 分析 {stamp(analysis.analyzed_at)}
      </p>
    </div>
  );
}
