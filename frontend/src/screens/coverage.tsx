import { BeginnerGuide, ProfessionalNote } from "../experience-guide";
import { useExperience } from "../experience";
import { MarketIndices } from "../market-indices";
import type { ScreenContext } from "../screen-context";
import { stamp } from "../api";
import { Notice, Panel, Link, Tag, Table, Importer } from "../components";
export function CoverageView({
  state,
  run,
  refresh,
  stocks,
}: Pick<ScreenContext, "state" | "run" | "refresh" | "stocks">) {
  const { experience } = useExperience();
  return (
    <div className="flow">
      <BeginnerGuide topic="coverage" />
      <ProfessionalNote>
        <strong>データ品質・市場設定</strong>
        <p>
          登録銘柄 {stocks.length}件 · 保存価格 {state.price_count}
          件。銘柄/市場/通貨/ベンチマークの識別と、価格版の利用可能時刻を揃えてください。
        </p>
      </ProfessionalNote>
      <Notice>
        SBI証券の取扱いは自動認定しません。実際に確認した出典と日時を記録してください。ベンチマークは同じ市場・取引日の系列を登録します。
      </Notice>
      <Panel title="対象市場・銘柄">
        <Table
          headers={[
            "企業 / ティッカー",
            "市場 / 通貨",
            "業種",
            "取扱確認",
            "確認元 / 日時",
            "学習候補 / モデル",
          ]}
          rows={stocks.map((s) => [
            <Link to={"stock/" + s.symbol}>
              {s.name} / {s.symbol}
            </Link>,
            s.market + " / " + s.currency,
            s.sector,
            <Tag tone={s.status === "confirmed" ? "accent" : "gold"}>
              {s.status === "confirmed"
                ? "確認済み"
                : s.status === "unavailable"
                  ? "取扱なし"
                  : s.status === "expired"
                    ? "確認期限切れ"
                    : "未確認"}
            </Tag>,
            <>
              {s.verification_source || "未登録"}
              <br />
              {stamp(s.verified_at)}
              {s.verification_expires_at && (
                <>
                  <br />
                  期限 {stamp(s.verification_expires_at)}
                </>
              )}
            </>,
            (state.learning_counts_by_symbol?.[s.symbol] ?? 0) +
              "件 / " +
              (state.active[s.symbol] || "データ不足"),
          ])}
        />
      </Panel>
      <MarketIndices run={run} editable />
      <Panel
        title={experience === "beginner" ? "1. 会社のリストを取り込む" : "銘柄リストを登録・更新"}
      >
        <Importer kind="stocks" run={run} done={refresh} />
        <p className="small muted spaced">
          同じsymbolは更新します。対応市場:
          XNYS、XTKS、XHKG、XLON、XPAR、XSES。その他市場は追加実装が必要です。
        </p>
      </Panel>
      <Panel
        title={
          experience === "beginner"
            ? "2. 会社と市場全体の価格を取り込む"
            : "終値・ベンチマークを取り込み"
        }
      >
        <Importer kind="prices" run={run} done={refresh} />
        <p className="small muted spaced">
          計算には同一条件の調整済み終値（adjusted=true）が必要です。sessionは現地取引日、available_atは終値確定後の利用可能時刻です。株式分割・配当の扱いは出典で確認してください。
        </p>
      </Panel>
    </div>
  );
}
