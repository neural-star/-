import { CATEGORIES as cats } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { Empty, Notice, Panel, Link, Tag } from "../components";
import { stamp } from "../api";
export function SummaryView({
  state,
  card,
  today,
  todayNews,
}: Pick<ScreenContext, "state" | "card" | "today" | "todayNews">) {
  const summary = state.summary;
  const top = summary.top_items ?? [];
  return (
    <div className="flow">
      <Notice>
        {summary.date_jst || today}（日本時間）の公開ニュース {summary.total ?? todayNews.length}
        件。取得済みの記事だけを整理します。
        {summary.total > todayNews.length && (
          <>一覧は最新{todayNews.length}件です。全件は世界のニュースから日付で検索できます。</>
        )}
      </Notice>
      <Panel title="今日の重要ニュース TOP10（参考順位）">
        <p className="small muted">
          {summary.ranking_method || "順位の根拠はまだ取得されていません。"}{" "}
          株価影響の大きさを検証した順位ではありません。10件未満の場合は取得件数だけ表示します。
        </p>
        {top.length ? (
          top.map((news, index) => (
            <div key={news.id} className="ranked-news spaced">
              <span className="rank-number" aria-label={`${index + 1}位`}>
                {index + 1}
              </span>
              {card(news)}
            </div>
          ))
        ) : (
          <Empty>本日の順位を付けられる記事はまだありません。</Empty>
        )}
      </Panel>
      <Panel title="世界経済の総まとめ（取得済みニュースの範囲）">
        <Notice>
          地域の値は入力・配信元に由来する分類です。BBCの「世界」やNHKの「日本」は記事の影響先を確認した結果ではありません。取得していない地域の出来事は補完しません。
        </Notice>
        <div className="tags spaced">
          {Object.entries(summary.country_counts).map(([country, count]) => (
            <Tag key={country}>
              {country} {count}件
            </Tag>
          ))}
        </div>
        {summary.economy_notes?.length ? (
          <div className="stack spaced">
            {summary.economy_notes.map((note) => (
              <article className="panel compact" key={note.news_id}>
                <Tag tone="violet">保存済みAI分析・影響の仮説</Tag>
                <h3 className="spaced">
                  <Link to={"news/" + note.news_id}>{note.title}</Link>
                </h3>
                <p>{note.text}</p>
                <p className="small muted spaced">
                  {note.source} · 公開 {stamp(note.published_at)}
                </p>
              </article>
            ))}
          </div>
        ) : (
          <Empty>
            経済影響に関する保存済み分析はありません。記事ごとのGroq分析は明示操作で実行できます。新たな総括文を自動生成していません。
          </Empty>
        )}
      </Panel>
      {[...new Set(todayNews.map((n) => n.country))].map((country) => (
        <Panel key={country} title={country}>
          {todayNews.filter((n) => n.country === country).map(card)}
        </Panel>
      ))}
      {!todayNews.length && (
        <Empty>
          本日公開されたニュースはまだありません。<Link to="global">ニュースを取得する</Link>
        </Empty>
      )}
      <Panel title="本日のテーマ別件数">
        <div className="tags">
          {cats.map((category) => (
            <Tag key={category}>
              {category} {summary.category_counts[category] ?? 0}件
            </Tag>
          ))}
        </div>
      </Panel>
    </div>
  );
}
