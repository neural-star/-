import React, { useEffect, useState } from "react";
import { api, mode, Row, stamp } from "./api";
import { Btn, Empty, Notice, Panel, Run, Table, Tag } from "./components";

const resultLabel = (status: string) =>
  (
    ({
      success: "成功",
      partial: "一部失敗",
      warning: "要確認",
      blocked: "実行条件未達",
      running: "実行中",
      failed: "失敗",
      skipped: "未実行",
    }) as Record<string, string>
  )[status] || "未確認";
const freshnessLabel = (value: string) =>
  (
    ({
      recent: "公表から72時間以内",
      stale: "古い記事（72時間超）",
      empty: "配信記事なし",
    }) as Record<string, string>
  )[value] || "未確認";

const defaults = {
  enabled: false,
  interval_minutes: 30,
  providers: ["bbc", "nhk"],
  reconcile: true,
  price_symbols: [],
  price_request_limit: 10,
  model_symbols: [],
  auto_train: false,
  auto_adopt: false,
};

export function OperationsView({ run, stocks }: { run: Run; stocks: Row[] }) {
  const [status, setStatus] = useState<Row | null>(null);
  const [config, setConfig] = useState<Row>(defaults);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  async function load() {
    const data = await api("/operations/status");
    setStatus(data);
    setConfig({ ...defaults, ...data.settings });
  }
  useEffect(() => {
    let mounted = true;
    api("/operations/status")
      .then((data) => {
        if (mounted) {
          setStatus(data);
          setConfig({ ...defaults, ...data.settings });
        }
      })
      .catch((e) => {
        if (mounted) setError(e.message);
      });
    return () => {
      mounted = false;
    };
  }, []);
  async function action(path: string, body: Row, success: string) {
    await run(async () => {
      setMessage("");
      await api(path, body);
      await load();
      setMessage(success);
    });
  }
  return (
    <>
      <Panel
        title="定期取得・実績照合"
        right={
          <Tag tone={status?.enabled ? "accent" : ""}>
            {status?.enabled ? "有効" : "停止中"}
          </Tag>
        }
      >
        <p className="small muted">
          有効にすると、アプリの起動中に選択した収集・照合処理を実行します。PC停止中は処理できません。株価収集・再学習・モデル採用は下の条件を個別に有効化した場合だけ行います。
        </p>
        {mode === "demo" && (
          <div className="spaced">
            <Notice>
              デモでは外部データを取り込みません。実データモードに切り替えて設定してください。
            </Notice>
          </div>
        )}
        {error && (
          <div className="spaced">
            <Notice error>{error}</Notice>
            <Btn
              onClick={() =>
                run(async () => {
                  await load();
                  setError("");
                })
              }
            >
              状態を再取得
            </Btn>
          </div>
        )}
        <form
          className="fields spaced"
          onSubmit={(e) => {
            e.preventDefault();
            action(
              "/operations/settings",
              config,
              "定期取得の設定を保存しました",
            );
          }}
        >
          <label className="check">
            <input
              type="checkbox"
              checked={config.enabled}
              disabled={mode === "demo"}
              onChange={(e) =>
                setConfig({ ...config, enabled: e.target.checked })
              }
            />
            定期取得を有効にする
          </label>
          <label>
            取得間隔（分・最低5分）
            <input
              type="number"
              min="5"
              step="1"
              value={config.interval_minutes}
              onChange={(e) =>
                setConfig({
                  ...config,
                  interval_minutes: Number(e.target.value),
                })
              }
            />
          </label>
          <fieldset className="provider-options">
            <legend>ニュース配信元</legend>
            {["bbc", "nhk"].map((provider) => (
              <label className="check" key={provider}>
                <input
                  type="checkbox"
                  checked={config.providers.includes(provider)}
                  onChange={(e) =>
                    setConfig({
                      ...config,
                      providers: e.target.checked
                        ? [...config.providers, provider]
                        : config.providers.filter(
                            (p: string) => p !== provider,
                          ),
                    })
                  }
                />
                {provider.toUpperCase()}
              </label>
            ))}
          </fieldset>
          <label className="check">
            <input
              type="checkbox"
              checked={config.reconcile}
              onChange={(e) =>
                setConfig({ ...config, reconcile: e.target.checked })
              }
            />
            保存済み価格で予測の実績を照合する
          </label>
          <label>
            自動価格取得の24時間上限（最大25）
            <input
              type="number"
              min="1"
              max="25"
              value={config.price_request_limit}
              onChange={(e) =>
                setConfig({
                  ...config,
                  price_request_limit: Number(e.target.value),
                })
              }
            />
          </label>
          <fieldset className="provider-options wide">
            <legend>定期価格収集の対象（確認済み銘柄）</legend>
            {stocks
              .filter((s) => s.status === "confirmed")
              .map((stock) => (
                <label className="check" key={stock.symbol}>
                  <input
                    type="checkbox"
                    checked={config.price_symbols.includes(stock.symbol)}
                    disabled={mode === "demo"}
                    onChange={(e) =>
                      setConfig({
                        ...config,
                        price_symbols: e.target.checked
                          ? [...config.price_symbols, stock.symbol]
                          : config.price_symbols.filter(
                              (s: string) => s !== stock.symbol,
                            ),
                      })
                    }
                  />
                  {stock.symbol}
                </label>
              ))}
            <p className="small muted">
              1回1銘柄、24時間で最大10リクエスト。Alpha
              Vantageのキーが必要です。未調整価格のため学習・異常リターンには使わず、調整済み価格とベンチマークは別途取り込みます。
            </p>
          </fieldset>
          <fieldset className="provider-options wide">
            <legend>再学習の対象（確認済み銘柄）</legend>
            {stocks
              .filter((s) => s.status === "confirmed")
              .map((stock) => (
                <label className="check" key={stock.symbol}>
                  <input
                    type="checkbox"
                    checked={config.model_symbols.includes(stock.symbol)}
                    disabled={mode === "demo"}
                    onChange={(e) =>
                      setConfig({
                        ...config,
                        model_symbols: e.target.checked
                          ? [...config.model_symbols, stock.symbol]
                          : config.model_symbols.filter(
                              (s: string) => s !== stock.symbol,
                            ),
                      })
                    }
                  />
                  {stock.symbol}
                </label>
              ))}
            <label className="check">
              <input
                type="checkbox"
                checked={config.auto_train}
                disabled={mode === "demo"}
                onChange={(e) =>
                  setConfig({
                    ...config,
                    auto_train: e.target.checked,
                    auto_adopt: e.target.checked ? config.auto_adopt : false,
                  })
                }
              />
              データ数・品質・更新間隔を満たしたら再学習する
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={config.auto_adopt}
                disabled={mode === "demo" || !config.auto_train}
                onChange={(e) =>
                  setConfig({ ...config, auto_adopt: e.target.checked })
                }
              />
              評価の採用条件を満たしたモデルを自動採用する
            </label>
          </fieldset>
          <div className="wide actions">
            <button className="btn primary" type="submit">
              定期取得の設定を保存
            </button>
            <Btn
              disabled={mode === "demo" || status?.running}
              onClick={() =>
                action("/operations/run", {}, "取得・照合処理を実行しました")
              }
            >
              今すぐ取得・照合
            </Btn>
            <Btn onClick={() => run(load)}>状態を更新</Btn>
          </div>
        </form>
        {status && (
          <p className="small muted spaced">
            最終試行 {stamp(status.scheduler?.last_attempt_at)} · 次回予定{" "}
            {stamp(status.next_run_at || status.scheduler?.next_run_at)} ·
            連続失敗 {status.scheduler?.consecutive_failures ?? 0}回 ·
            連続要確認 {status.scheduler?.consecutive_warnings ?? 0}回
            {status.running ? " · 実行中" : ""}
          </p>
        )}
        {message && (
          <p className="up small spaced" role="status">
            {message}
          </p>
        )}
        <div className="spaced">
          <Table
            headers={["開始 / 完了", "結果", "処理内容"]}
            rows={(status?.jobs || []).map((job: Row) => [
              <>
                {stamp(job.started_at)}
                <br />
                {stamp(job.finished_at)}
              </>,
              resultLabel(job.status),
              <div className="stack">
                {(job.steps || []).map((step: Row, i: number) => (
                  <div key={i}>
                    <strong>{step.task}</strong> · {resultLabel(step.status)}
                    {step.count != null ? ` · ${step.count}件` : ""}
                    {step.new_count != null && (
                      <span>（新規 {step.new_count}件）</span>
                    )}
                    {step.freshness && (
                      <p className="small muted">
                        取得確認時点の鮮度: {freshnessLabel(step.freshness)} ·
                        最新記事公開 {stamp(step.latest_published_at)}
                        {step.age_hours != null && (
                          <> · 公表から{step.age_hours}時間</>
                        )}
                      </p>
                    )}
                    {step.note && <p className="small muted">{step.note}</p>}
                    {step.warning && (
                      <p className="gold small">{step.warning}</p>
                    )}
                    {step.error && (
                      <p
                        className={
                          step.status === "blocked"
                            ? "gold small"
                            : "down small"
                        }
                      >
                        {step.error}
                      </p>
                    )}
                  </div>
                ))}
              </div>,
            ])}
          />
        </div>
      </Panel>
      <Panel
        title="DBの検査・バックアップ"
        right={
          <Tag tone={status?.integrity?.status === "ok" ? "accent" : "gold"}>
            {status?.integrity?.status === "ok"
              ? "整合性確認済み"
              : "確認待ち / 要確認"}
          </Tag>
        }
      >
        <p className="small muted">
          現在のワークスペースのDBを、モデルを含めてサーバー側に保存します。復元はアプリを停止し、READMEの復元手順を使用してください。
        </p>
        <div className="actions spaced">
          <Btn
            primary
            onClick={() =>
              action(
                "/operations/backup",
                {},
                "整合性とチェックサム付きのバックアップを作成しました",
              )
            }
          >
            DBバックアップを作成
          </Btn>
        </div>
        <p className="small muted spaced">
          整合性検査 {stamp(status?.integrity?.checked_at)}
        </p>
        <Table
          headers={["作成日時", "モード", "サイズ", "識別子 / SHA-256"]}
          rows={(status?.backups || []).map((backup: Row) => [
            stamp(backup.created_at),
            backup.workspace === "demo" ? "デモ（架空）" : "実データ",
            `${((backup.bytes || 0) / 1024).toFixed(1)} KB`,
            <>
              <code>{backup.id}</code>
              <br />
              <code className="small">{backup.sha256}</code>
            </>,
          ])}
        />
      </Panel>
    </>
  );
}
