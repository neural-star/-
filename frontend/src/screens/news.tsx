import { BeginnerGuide, ExperienceDetails, ProfessionalNote } from "../experience-guide";
import { useExperience } from "../experience";
import type { NewsDetail } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { api, mode, stamp, go } from "../api";
import { Empty, Panel, Btn, Link, Tag, Notice } from "../components";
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
  const { experience } = useExperience();
  return detail ? (
    <div className="flow">
      <BeginnerGuide topic="news" />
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
      {experience === "beginner" && (
        <Notice>
          記事を取り込んだ時刻と、記事が公開された時刻は別です。
          {detail.provenance_status === "legacy_unverified"
            ? "旧データの入手根拠が未確認です。過去の予測に使えた情報とは判断できません。"
            : "入手の根拠は下の「記事の入手時刻と版」で確認できます。"}
        </Notice>
      )}
      <ExperienceDetails title="記事の入手時刻と版を確認">
        <NewsEvidence news={detail} />
      </ExperienceDetails>
      <ProfessionalNote>
        <strong>記事版と時点の検証</strong>
        <p>
          ニュース版 {detail.id} · 入手 {stamp(detail.observed_at || detail.created_at)} · 利用可能{" "}
          {stamp(detail.feature_at)} · 根拠状態 {detail.provenance_status || "未記録"}
        </p>
      </ProfessionalNote>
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
          <>
            {experience === "beginner" && (
              <div className="flow spaced">
                <section>
                  <h3>何が起きたか</h3>
                  <p>{detail.groq.result.summary}</p>
                </section>
                <section>
                  <h3>考えられる影響</h3>
                  <p>{detail.groq.result.economy}</p>
                </section>
                <section>
                  <h3>わからないこと・反対の要因</h3>
                  <ul>
                    {[
                      ...detail.groq.result.uncertainties,
                      ...detail.groq.result.counter_factors,
                    ].map((text, index) => (
                      <li key={index}>{text}</li>
                    ))}
                  </ul>
                  {!detail.groq.result.uncertainties.length &&
                    !detail.groq.result.counter_factors.length && (
                      <p>
                        保存済み分析には注意点の記述がありません。安全性や影響が確定した意味ではありません。
                      </p>
                    )}
                </section>
                <Notice>
                  上記はAIの分析・推測を含みます。原文の引用一致だけで、意味や因果関係が正しいとは保証できません。
                </Notice>
              </div>
            )}
            <ExperienceDetails title="引用・関連銘柄・分析の全項目を確認">
              <GroqResult analysis={detail.groq} />
            </ExperienceDetails>
          </>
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
