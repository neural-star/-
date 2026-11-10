import type { NewsDetail } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { api, mode, stamp, go } from "../api";
import { Empty, Panel, Btn, Link, Tag } from "../components";
import { ExternalLink } from "lucide-react";
import { NewsEvidence, GroqResult } from "../news-details";
export function NewsView({
  state,
  run,
  detail,
  setDetail,
  setNewsId,
  setAnalysis,
  watch,
  watched,
}: Pick<
  ScreenContext,
  "state" | "run" | "detail" | "setDetail" | "setNewsId" | "setAnalysis" | "watch" | "watched"
>) {
  return detail ? (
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
            <a className="btn" href={detail.url} target="_blank" rel="noreferrer">
              原文を確認
              <ExternalLink size={14} />
            </a>
          )}
          <Btn onClick={() => watch("news", detail.id)}>
            {watched("news", detail.id) ? "ウォッチ解除" : "ウォッチに保存"}
          </Btn>
        </div>
        <div className="tags spaced">
          {[...new Set([...detail.symbols, ...detail.related])].map((s: string) => (
            <Link key={s} to={"stock/" + s}>
              {s}
            </Link>
          ))}
        </div>
      </Panel>
      <NewsEvidence news={detail} />
      <Panel title="Groq ニュース分析" right={<Tag tone="violet">外部AI・推測を含む</Tag>}>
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
                setDetail(await api<NewsDetail>("/news/" + detail.id));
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
}
