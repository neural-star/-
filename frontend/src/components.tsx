import { ReactNode, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import Papa from "papaparse";
import type { News } from "./contracts";
import { api } from "./api";
export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}
export function Notice({ children, error = false }: { children: ReactNode; error?: boolean }) {
  return <div className={"notice " + (error ? "error" : "warn")}>{children}</div>;
}
export function Panel({
  title,
  children,
  right,
}: {
  title: string;
  children: ReactNode;
  right?: ReactNode;
}) {
  return (
    <section className="panel">
      <header className="panel-head">
        <h2>{title}</h2>
        {right}
      </header>
      {children}
    </section>
  );
}
export function Btn({
  children,
  onClick,
  primary = false,
  disabled = false,
}: {
  children: ReactNode;
  onClick?: () => void;
  primary?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      className={"btn " + (primary ? "primary" : "")}
      onClick={onClick}
      disabled={disabled}
    >
      {children}
    </button>
  );
}
export function Link({ to, children }: { to: string; children: ReactNode }) {
  return (
    <a className="text-btn" href={"#" + to}>
      {children}
      <ArrowUpRight size={14} />
    </a>
  );
}
export function Tag({ children, tone = "" }: { children: ReactNode; tone?: string }) {
  return <span className={"pill " + tone}>{children}</span>;
}
export function Table({ headers, rows }: { headers: string[]; rows: ReactNode[][] }) {
  return rows.length ? (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {headers.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  ) : (
    <Empty>該当データはありません。</Empty>
  );
}
export function Chart({
  series,
}: {
  series: { name: string; values: (number | null)[]; color: string }[];
}) {
  const values = series.flatMap((s) => s.values).filter((v) => v != null);
  if (!values.length) return <Empty>グラフに表示できる観測値はありません。</Empty>;
  const max = Math.max(1, ...values.map(Math.abs)),
    len = Math.max(...series.map((s) => s.values.length));
  const x = (i: number) => 45 + (i / Math.max(1, len - 1)) * 620,
    y = (v: number) => 110 - (v / max) * 75;
  return (
    <figure className="plot">
      <div className="chart-legend">
        {series.map((s) => (
          <span key={s.name} style={{ color: s.color }}>
            ━ {s.name}
          </span>
        ))}
      </div>
      <svg
        className="chart"
        viewBox="0 0 710 230"
        role="img"
        aria-label="期間別の実績・予測比較グラフ"
      >
        {[-max, 0, max].map((v) => (
          <g key={v}>
            <line x1="45" x2="680" y1={y(v)} y2={y(v)} stroke="#2a3b50" />
            <text x="2" y={y(v) + 4}>
              {v.toFixed(1)}
            </text>
          </g>
        ))}
        {series.map((s) => (
          <g key={s.name}>
            {s.values.map((v, i) =>
              v != null ? (
                <g key={i}>
                  {i > 0 && s.values[i - 1] != null && (
                    <line
                      x1={x(i - 1)}
                      x2={x(i)}
                      y1={y(s.values[i - 1]!)}
                      y2={y(v)}
                      stroke={s.color}
                      strokeWidth="2"
                    />
                  )}
                  <circle cx={x(i)} cy={y(v)} r="3" fill={s.color} />
                </g>
              ) : null,
            )}
          </g>
        ))}
        {len === 6 &&
          [1, 2, 3, 5, 10, 20].map((h, i) => (
            <text x={x(i)} y="216" textAnchor="middle" key={h}>
              {h}営業日
            </text>
          ))}
      </svg>
    </figure>
  );
}
export type Run = <T>(fn: () => Promise<T>) => Promise<T | null>;
export function Importer({
  kind,
  done,
  run,
}: {
  kind: "news" | "stocks" | "prices";
  done: () => void;
  run: Run;
}) {
  const [value, setValue] = useState(""),
    [result, setResult] = useState("");
  const examples: Record<string, string> = {
    stocks:
      "symbol,name,market,country,currency,sector,benchmark,status,verification_source,verified_at\n7203,トヨタ自動車,XTKS,日本,JPY,自動車,TOPIX,unverified,,",
    prices:
      "symbol,session,close,volume,adjusted,source,available_at\n7203,2026-11-06,3000,100000,true,ご自身の正当なデータ出典,2026-11-06T06:30:00Z",
    news: '[{"title":"記事タイトル","body":"記事本文","source":"入力元","url":"","published_at":"2026-11-08T08:00:00Z","country":"日本","symbols":[]}]',
  };
  async function submit() {
    await run(async () => {
      let data: unknown[];
      if (value.trim().startsWith("[")) {
        data = JSON.parse(value);
      } else {
        const parsed = Papa.parse<Record<string, string>>(value, {
          header: true,
          skipEmptyLines: true,
        });
        if (parsed.errors.length) throw new Error(parsed.errors[0].message);
        data = parsed.data.map((r) => {
          if (kind === "prices") {
            if (!["true", "false"].includes(r.adjusted))
              throw new Error("adjustedはtrueまたはfalseで指定してください");
            return {
              ...r,
              close: Number(r.close),
              volume: r.volume === "" ? null : Number(r.volume),
              adjusted: r.adjusted === "true",
            };
          }
          if (kind === "stocks") return { ...r, verified_at: r.verified_at || null };
          return {
            ...r,
            symbols: r.symbols ? r.symbols.split("|") : [],
            occurred_at: r.occurred_at || null,
          };
        });
      }
      const res = await api("/" + kind + "/import", data);
      setResult(`${res.count ?? res.items?.length}件を取り込みました`);
      done();
    });
  }
  return (
    <div className="stack">
      <p className="muted small">
        JSON配列／ヘッダー付きUTF-8 CSV。日時はタイムゾーン付きISO形式。ニュースのsymbolsはCSVでは |
        区切り。
      </p>
      <input
        type="file"
        accept=".json,.csv"
        aria-label={kind + "ファイル"}
        onChange={async (e) => {
          const f = e.target.files?.[0];
          if (f) setValue(await f.text());
        }}
      />
      <label className="field">
        取り込みデータ
        <textarea
          className="control import-area"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder={examples[kind]}
        />
      </label>
      <div className="actions">
        <Btn primary onClick={submit} disabled={!value.trim()}>
          検証して取り込む
        </Btn>
        <Btn onClick={() => setValue(examples[kind])}>書式例を表示</Btn>
      </div>
      {result && (
        <p role="status" className="up">
          {result}
        </p>
      )}
    </div>
  );
}
export function NewsForm({ run, onDone }: { run: Run; onDone: (n: News) => void }) {
  const [form, setForm] = useState<Record<string, string>>({
    title: "",
    body: "",
    url: "",
    source: "手動入力",
    published_at: new Date().toISOString(),
    occurred_at: "",
    country: "日本",
    sector: "未分類",
    category: "未分類",
    symbols: "",
    historical_available_at: "",
    provenance_source: "",
  });
  const [attest, setAttest] = useState(false);
  const [extractionWarning, setExtractionWarning] = useState("");
  const change = (key: string, value: string) => setForm({ ...form, [key]: value });
  return (
    <form
      className="fields"
      onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          const n = await api<News>("/news", {
            ...form,
            occurred_at: form.occurred_at || null,
            historical_available_at: attest ? form.historical_available_at : null,
            provenance_source: attest ? form.provenance_source : "",
            symbols: form.symbols
              .split(",")
              .map((s: string) => s.trim())
              .filter(Boolean),
          });
          onDone(n);
        });
      }}
    >
      <label className="wide">
        ニュースタイトル
        <input required value={form.title} onChange={(e) => change("title", e.target.value)} />
      </label>
      <label className="wide">
        原文URL（任意）
        <input type="url" value={form.url} onChange={(e) => change("url", e.target.value)} />
      </label>
      <div className="wide actions">
        <Btn
          disabled={!form.url}
          onClick={() =>
            run(async () => {
              const r = await api<{
                body: string;
                extraction_status?: string;
                warnings?: string[];
              }>("/article", { url: form.url });
              change("body", r.body);
              setExtractionWarning(
                r.extraction_status === "needs_manual_input"
                  ? "記事本文を特定できませんでした。原文を確認し、本文を直接入力してください。"
                  : "抽出した本文を原文と照合してから登録してください。",
              );
            })
          }
        >
          許可済み配信元から本文を取得
        </Btn>
        <span className="small muted">BBC／NHKのみ。取得条件を確認してください。</span>
      </div>
      {extractionWarning && (
        <div className="wide" role="status">
          <Notice>{extractionWarning}</Notice>
        </div>
      )}
      <label className="wide">
        本文・要約
        <textarea required value={form.body} onChange={(e) => change("body", e.target.value)} />
      </label>
      {["source", "published_at", "occurred_at", "country", "sector", "symbols"].map((k, i) => (
        <label key={k}>
          {
            [
              "配信元",
              "公開日時（タイムゾーン付きISO）",
              "発生日時（不明なら空欄）",
              "国・地域",
              "業種",
              "関連ティッカー（カンマ区切り）",
            ][i]
          }
          <input
            required={k === "source" || k === "published_at"}
            value={form[k]}
            onChange={(e) => change(k, e.target.value)}
          />
        </label>
      ))}
      <label>
        カテゴリー
        <select value={form.category} onChange={(e) => change("category", e.target.value)}>
          {[
            "未分類",
            "金融政策",
            "半導体・AI",
            "企業決算",
            "エネルギー",
            "地政学",
            "M&A",
            "規制・法律",
            "その他",
          ].map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
      </label>
      <div className="wide stack">
        <label className="check">
          <input type="checkbox" checked={attest} onChange={(e) => setAttest(e.target.checked)} />
          過去時点でこの本文が利用できた履歴の根拠を申告する
        </label>
        <p className="small muted">
          通常の取り込みでは現在の入手時刻を記録します。過去時点の本文を保存した証拠がある場合だけ、時刻と出典を入力してください。公開日時だけでは過去の本文の利用可能性を証明できません。
        </p>
        {attest && (
          <div className="fields">
            <label>
              本文を利用できた過去日時（タイムゾーン付きISO）
              <input
                required
                value={form.historical_available_at}
                onChange={(e) => change("historical_available_at", e.target.value)}
              />
            </label>
            <label>
              履歴の根拠・保存版の出典
              <input
                required
                value={form.provenance_source}
                onChange={(e) => change("provenance_source", e.target.value)}
                placeholder="保存した記事版の記録など"
              />
            </label>
          </div>
        )}
      </div>
      <div className="wide">
        <button className="btn primary" type="submit">
          ニュースを登録
        </button>
      </div>
    </form>
  );
}
