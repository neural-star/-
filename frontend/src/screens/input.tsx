import type { ScreenContext } from "../screen-context";
import { go } from "../api";
import { Panel, NewsForm } from "../components";
export function InputView({ run, refresh }: Pick<ScreenContext, "run" | "refresh">) {
  return (
    <Panel title="ニュースを直接入力">
      <NewsForm
        run={run}
        onDone={async (n) => {
          await refresh();
          go("news/" + n.id);
        }}
      />
    </Panel>
  );
}
