import { BeginnerGuide, ExperienceDetails, ProfessionalNote } from "../experience-guide";
import { useExperience } from "../experience";
import { CATEGORIES as cats } from "../contracts";
import { MarketIndices } from "../market-indices";
import type { ScreenContext } from "../screen-context";
import { api, go } from "../api";
import { Empty, Panel, Btn, Link, Tag } from "../components";
import { ArrowRight, Cpu, TrendingUp } from "lucide-react";
export function DashboardView({
  state,
  run,
  refresh,
  news,
  confirmed,
  card,
  categoryCount,
}: Pick<
  ScreenContext,
  "state" | "run" | "refresh" | "news" | "confirmed" | "card" | "categoryCount"
>) {
  const { experience } = useExperience();
  return (
    <div className="flow">
      <BeginnerGuide topic="dashboard" />
      <Panel title="採用モデルがなくても、過去の反応を調べられます">
        <p className="small muted">
          まずニュースの原文・関連銘柄を確かめ、類似事例と期間別の反応を比較します。履歴の参考分布は今回の予測ではありません。モデル採用は十分な時間幅と検証を要する長期の目標です。
        </p>
        <div className="actions spaced">
          <Link to="history">類似事例・実際の値動き</Link>
          <Link to="timeline">期間ごとの参考統計</Link>
          <Link to="training">採用条件の進捗・レビュー待ち</Link>
        </div>
      </Panel>
      {(!state.news_count || !confirmed.length || !state.providers.groq) && (
        <Panel title="次にできること" right={<Link to="docs">はじめての使い方</Link>}>
          <div className="readiness-grid">
            <div>
              <Tag tone={state.news_count ? "accent" : "gold"}>
                {state.news_count ? "記事あり" : "未準備"}
              </Tag>
              <h3 className="spaced">1. ニュースを読む</h3>
              <p className="small muted">RSSを取得するか、記事を入力して始めます。</p>
              <Link to="global">ニュースを探す</Link>
            </div>
            <div>
              <Tag tone={state.providers.groq ? "accent" : "gold"}>
                {state.providers.groq ? "キー設定済み・接続未確認" : "APIキー未設定"}
              </Tag>
              <h3 className="spaced">2. 内容と影響を整理</h3>
              <p className="small muted">Groqを使う場合はキー設定と接続確認が必要です。</p>
              <Link to="settings">Groqを設定・接続確認</Link>
            </div>
            <div>
              <Tag tone={confirmed.length ? "accent" : "gold"}>
                {confirmed.length ? `確認済み ${confirmed.length}銘柄` : "対象銘柄なし"}
              </Tag>
              <h3 className="spaced">3. 過去の反応を検証</h3>
              <p className="small muted">SBI取扱確認と、銘柄・市場の調整済み価格を準備します。</p>
              <Link to="coverage">銘柄と株価を準備</Link>
            </div>
          </div>
        </Panel>
      )}
      <ExperienceDetails title="データの準備状況">
        <div className="quad">
          {[
            ["保存ニュース", state.news_count ?? news.length, "配信元と記事版を保持"],
            ["取扱確認済み", confirmed.length, "SBI確認元・日時を記録"],
            ["品質確認済み事例", state.learning_count ?? 0, "全期間の実績確定後"],
            ["採用モデル", Object.values(state.active).filter(Boolean).length, "銘柄別・CPU推論"],
          ].map(([l, v, n]) => (
            <div className="panel stat" key={l}>
              <small>{l}</small>
              <b>{v}</b>
              <p>{n}</p>
            </div>
          ))}
        </div>
      </ExperienceDetails>
      <ProfessionalNote>
        <strong>リサーチ・コントロール</strong>
        <p>
          表示データ時点 {state.asof} · 保存記事 {state.news_count}件 · 品質確認済み{" "}
          {state.learning_count ?? 0}件 · 使用中モデル{" "}
          {Object.values(state.active).filter(Boolean).length}件
        </p>
        <p>記事版・入手時刻 → 対象市場 → 過去事例 → 期間別評価の順に検証します。</p>
        <div className="actions spaced">
          <Link to="timeline">影響期間</Link>
          <Link to="training">採用ゲート・モデル評価</Link>
          <Link to="coverage">価格と出典の管理</Link>
        </div>
      </ProfessionalNote>
      <div className="split">
        <div className="flow">
          <section className="hero">
            <div className="eyebrow">NEWS → EVIDENCE → LEARNING</div>
            <h2>{news[0]?.title || "ニュースから、市場の変化を読み解く。"}</h2>
            <p>
              {news.length
                ? "原文を確かめ、過去の実績と比較し、予測の結果を記録する。"
                : "まだニュースはありません。公開RSSを取得するか、記事を入力してリサーチを始めましょう。"}
            </p>
            <div className="actions spaced">
              <Btn primary onClick={() => go(news[0] ? "news/" + news[0].id : "input")}>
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
              news.slice(0, experience === "beginner" ? 5 : 8).map(card)
            ) : (
              <Empty>
                実データの取得値はまだありません。
                <p className="small muted spaced">
                  1. 対象市場でSBI取扱銘柄と価格を登録 → 2. ニュースを取得・入力 → 3.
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
          <Panel title="ニュースの注目銘柄" right={<Tag tone="accent">取扱確認済み</Tag>}>
            {confirmed.length ? (
              confirmed.slice(0, 6).map((s) => (
                <div className="stock-row" key={s.symbol}>
                  <div>
                    <Link to={"stock/" + s.symbol}>{s.symbol}</Link>
                    <span className="small muted">{s.name}</span>
                  </div>
                  <span>{news.filter((n) => n.symbols.includes(s.symbol)).length}件（表示中）</span>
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
          <MarketIndices run={run} />
          <Panel title="テーマ別の動向">
            {cats.map((c) => (
              <div className="theme" key={c}>
                <span>{c}</span>
                <div className="meter">
                  <i
                    style={{
                      width:
                        (categoryCount(c) / Math.max(1, state.news_count ?? news.length)) * 100 +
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
}
