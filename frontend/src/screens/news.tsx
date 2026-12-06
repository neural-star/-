import { useState } from "react";
import { BeginnerGuide, ExperienceDetails, ProfessionalNote } from "../experience-guide";
import { useExperience } from "../experience";
import type { GroqAnalysis } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { api, mode, changeWorkspace, stamp, go } from "../api";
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
  setSymbol,
  watch,
  watched,
}: Pick<
  ScreenContext,
  | "state"
  | "run"
  | "detail"
  | "setDetail"
  | "setNewsId"
  | "setAnalysis"
  | "setSymbol"
  | "watch"
  | "watched"
>) {
  const { experience } = useExperience();
  const [analyzing, setAnalyzing] = useState(false);
  const [analysisError, setAnalysisError] = useState<{ id: string; message: string } | null>(null);
  const eligible = state.stocks.filter((s) => s.status === "confirmed");
  const candidates = detail
    ? eligible.filter(
        (stock) =>
          [...detail.symbols, ...detail.related].includes(stock.symbol) ||
          detail.groq?.result.related_stocks.some((item) => item.symbol === stock.symbol),
      )
    : [];
  function openLocal(symbol = "") {
    if (!detail) return;
    setNewsId(detail.id);
    setSymbol(symbol);
    setAnalysis(null);
    go("local");
  }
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
      </Panel>
      <Panel title="影響を受ける可能性のある銘柄" right={<Tag>{candidates.length}候補</Tag>}>
        <p className="small muted">
          登録した取扱確認済み銘柄から、記事の企業名・ティッカー・指定銘柄を照合します。Groq分析後はAIの影響仮説も別の根拠として表示します。候補は売買推奨ではありません。
        </p>
        <div className="stack spaced">
          {candidates.map((stock) => {
            const evidence = detail.classification?.symbol_evidence?.find(
              (item) => item.symbol === stock.symbol,
            );
            const hypothesis = detail.groq?.result.related_stocks.find(
              (item) => item.symbol === stock.symbol,
            );
            const ruleRelated = [...detail.symbols, ...detail.related].includes(stock.symbol);
            const reason =
              evidence?.reason === "company_name"
                ? "記事の企業名に一致"
                : evidence?.reason === "ticker"
                  ? "記事のティッカーに一致"
                  : evidence?.reason === "explicit"
                    ? "入力時に指定"
                    : "記事との関連付け";
            return (
              <article className="candidate-card" key={stock.symbol}>
                <div className="panel-head">
                  <Link to={"stock/" + stock.symbol}>
                    {stock.name} / {stock.symbol}
                  </Link>
                  <Tag tone="accent">取扱確認済み</Tag>
                </div>
                <div className="tags spaced">
                  {ruleRelated && <Tag>{reason}</Tag>}
                  {hypothesis && <Tag tone="violet">Groqの影響仮説</Tag>}
                </div>
                {hypothesis && <p className="small spaced">{hypothesis.reason}</p>}
                <div className="actions spaced">
                  <Btn onClick={() => openLocal(stock.symbol)}>この銘柄をローカル分析</Btn>
                </div>
              </article>
            );
          })}
          {!candidates.length && (
            <Empty>
              {eligible.length
                ? "該当する候補はまだありません。経済ニュースからの間接的な影響は単語照合だけでは判断できません。Groq分析または銘柄の手動選択で確認してください。"
                : "取扱確認済みの登録銘柄がありません。まず対象市場で銘柄と確認元を登録してください。"}
              <div className="actions spaced">
                <Link to="coverage">対象銘柄を登録</Link>
                <Link to="docs">自動選択の仕組み</Link>
              </div>
            </Empty>
          )}
        </div>
        <p className="small muted spaced">
          ローカル分析の自動推定は記事との照合で1候補のときだけ選択します。複数候補やAIの仮説は、対象銘柄を確認してから分析してください。
        </p>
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
        {mode === "demo" ? (
          <Notice>
            <strong>デモの記事はGroqへ送信しません。</strong>
            <p className="small spaced">
              実際の記事を分析するには実データに切り替え、ニュースを取得・入力してください。デモの記事と価格は引き継ぎません。
            </p>
            <div className="actions spaced">
              <Btn onClick={() => run(async () => changeWorkspace("real"))}>
                実データに切り替える
              </Btn>
              <Link to="docs">Groqの使い方</Link>
            </div>
          </Notice>
        ) : !state.providers.groq && !detail.groq ? (
          <Notice>
            <strong>先にGroq APIキーを設定してください。</strong>
            <p className="small spaced">
              設定 → Groqのキーを設定 → 接続を確認 → このニュースで分析、の順に進めます。
            </p>
            <div className="actions spaced">
              <Link to="settings">APIキーを設定する</Link>
              <Link to="docs">設定方法を確認</Link>
            </div>
          </Notice>
        ) : null}
        <div className="actions spaced">
          {!detail.groq && (
            <Btn
              primary
              disabled={mode === "demo" || !state.providers.groq || analyzing}
              onClick={() => {
                if (analyzing) return;
                setAnalyzing(true);
                setAnalysisError(null);
                void run(async () => {
                  try {
                    const result = await api<GroqAnalysis>("/news/" + detail.id + "/groq", {});
                    setDetail((current) =>
                      current?.id === detail.id
                        ? { ...current, groq: result, groq_error: null }
                        : current,
                    );
                  } catch (error) {
                    const message =
                      error instanceof Error
                        ? error.message
                        : "分析に失敗しました。接続と設定を確認してください。";
                    setAnalysisError({ id: detail.id, message });
                    throw error;
                  }
                }).finally(() => setAnalyzing(false));
              }}
            >
              {analyzing
                ? "Groqで分析中…"
                : detail.groq_error || analysisError?.id === detail.id
                  ? "Groqで再試行"
                  : "Groqで分析"}
            </Btn>
          )}
          <Tag tone={state.providers.groq ? "accent" : "gold"}>
            {state.providers.groq ? "APIキー設定済み・接続は別途確認" : "APIキー未設定"}
          </Tag>
          {detail.groq && <Tag tone="accent">保存済み分析を表示中・再送信なし</Tag>}
        </div>
        {detail.groq?.stock_candidates_limited && (
          <p className="small gold spaced">
            登録した確認済み {detail.groq.stock_universe_count}
            銘柄のうち、記事との照合候補を優先した{detail.groq.stock_candidate_count}
            銘柄をGroqに送りました。全銘柄の網羅的な分析ではありません。
          </p>
        )}
        {analyzing && (
          <p className="small spaced" role="status">
            Groqの応答を待っています。このニュースの重複送信を防いでいます。
          </p>
        )}
        {!detail.groq && (analysisError?.id === detail.id || detail.groq_error) && (
          <div className="spaced">
            <Notice error>
              <strong>Groq分析を完了できませんでした</strong>
              <p className="spaced">
                {analysisError?.id === detail.id
                  ? analysisError.message
                  : detail.groq_error?.message}
              </p>
              <div className="actions spaced">
                <Link to="settings">キー・接続を確認</Link>
                <Link to="docs">エラーの対処方法</Link>
              </div>
            </Notice>
          </div>
        )}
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
              未分析。Groqが利用できない場合も、下のローカル分析は外部AIを使わず実行できます。
            </Empty>
          </div>
        )}
      </Panel>
      <div className="actions">
        <Btn primary onClick={() => openLocal()}>
          ローカルAI分析
        </Btn>
        <Btn
          onClick={() => {
            setNewsId(detail.id);
            setSymbol("");
            setAnalysis(null);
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
