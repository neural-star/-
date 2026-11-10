import type { Stock } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { NewsSearch } from "../news-search";
export function GlobalView({
  state,
  run,
  refresh,
  stocks,
  query,
  setQuery,
  card,
}: Pick<ScreenContext, "state" | "run" | "refresh" | "stocks" | "query" | "setQuery" | "card">) {
  return (
    <NewsSearch
      query={query}
      onQuery={setQuery}
      stocks={stocks as Stock[]}
      sourceStatus={state.source_status || []}
      renderCard={card}
      run={run}
      refresh={refresh}
    />
  );
}
