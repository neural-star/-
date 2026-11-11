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
