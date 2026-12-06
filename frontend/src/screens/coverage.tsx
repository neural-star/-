import { StockSettings } from "../stock-settings";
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
      <Panel title="SBIで取引できる銘柄の株価を準備する">
        <p className="muted">
          SBIの取扱確認と、株価の取得元は別です。このアプリはSBI証券へのログインや、SBIの株価画面からの自動取得には対応していません。
        </p>
        <ol className="spaced">
          <li>SBIの公式情報で取扱いを確認し、下の銘柄リストに確認元・確認日時を登録します。</li>
          <li>
            銘柄詳細で「yfinanceで株価を取得」を押します。APIキーは不要です。調整済み終値が提供された場合だけ学習用候補として保存します。
          </li>
          <li>
            予測・検証を行う場合は、銘柄と同じ市場・取引日のベンチマークも調整済み価格で取り込みます。
          </li>
        </ol>
        <div className="tags spaced">
          <Tag tone={state.providers.prices ? "accent" : "gold"}>
            yfinance・APIキー不要（接続は取得時に確認）
          </Tag>
          <Tag>CSV/JSON取り込みはAPIキー不要</Tag>
        </div>
        <div className="actions spaced">
          <Link to="settings">APIの設定を確認</Link>
          <Link to="docs">Docsで取得方法・データ書式を見る</Link>
        </div>
      </Panel>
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
      <Panel title="銘柄とSBI取扱状況をフォームで設定">
        <StockSettings stocks={stocks} run={run} refresh={refresh} />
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
        <p className="small muted spaced">
          価格提供元で異なるティッカーを使う場合はprice_provider_symbolに指定できます。benchmarkには、価格を取り込むベンチマークのsymbolを指定してください。取扱確認済みでも価格提供元がその銘柄に対応しているとは限りません。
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
        <p className="small gold spaced">
          未調整価格のadjustedをtrueに書き換えても、調整済み価格にはなりません。出典の実際の調整条件を確認し、銘柄とベンチマークの条件を揃えてください。
        </p>
      </Panel>
    </div>
  );
}
