import type { ScreenContext } from "../screen-context";
import { Empty, Panel, Btn, Link } from "../components";
export function WatchView({
  news,
  stocks,
  card,
  watchedNews,
  watch,
  watched,
}: Pick<ScreenContext, "news" | "stocks" | "card" | "watchedNews" | "watch" | "watched">) {
  return (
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
              <span>{news.filter((n) => n.symbols.includes(s.symbol)).length}記事</span>
              <Btn onClick={() => watch("stock", s.symbol)}>解除</Btn>
            </div>
          ))}
        {!stocks.some((s) => watched("stock", s.symbol)) && (
          <Empty>銘柄詳細からウォッチに追加できます。</Empty>
        )}
      </Panel>
    </div>
  );
}
