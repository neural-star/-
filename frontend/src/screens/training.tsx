import { TrainingProgress } from "../training-progress";
import { LearningReviewPanel } from "../learning-review";
import { BeginnerGuide, ExperienceDetails, ProfessionalNote } from "../experience-guide";
import { useExperience } from "../experience";
import { CATEGORIES as cats } from "../contracts";
import { useState, useEffect, useCallback } from "react";
import type { Page } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { api, Row, stamp } from "../api";
import { Empty, Notice, Panel, Btn, Link, Tag, Table } from "../components";
import { ModelDiagnostics } from "../model-diagnostics";
export function TrainingView({
  state,
  run,
  refresh,
  confirmed,
  symbol,
  setSymbol,
  setMessage,
}: Pick<
  ScreenContext,
  "state" | "run" | "refresh" | "confirmed" | "symbol" | "setSymbol" | "setMessage"
>) {
  const [models, setModels] = useState<Row[]>([]);
  const [runs, setRuns] = useState<Row[]>([]);
  const [modelTotal, setModelTotal] = useState(0);
  const [runTotal, setRunTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [runOffset, setRunOffset] = useState(0);
  const limit = 25;
  const load = useCallback(async () => {
    const [m, r] = await Promise.all([
      api<Page<Row>>(`/models?limit=${limit}&offset=${offset}`),
      api<Page<Row>>(`/training-runs?limit=${limit}&offset=${runOffset}`),
    ]);
    setModels(m.items);
    setModelTotal(m.total);
    setRuns(r.items);
    setRunTotal(r.total);
  }, [offset, runOffset]);
  useEffect(() => {
    void run(load);
  }, [load, run]);
  const { experience } = useExperience();
  return (
    <div className="flow">
      <BeginnerGuide topic="training" />
      <ProfessionalNote>
        <strong>評価・採用ワークベンチ</strong>
        <p>
          市場の時点整合性、パージ済み診断、期間別の悪化、改善幅の片側下限、検査予算をモデルごとに確認します。表示モードで採用条件は変更しません。
        </p>
      </ProfessionalNote>
      <Panel
        title={
          experience === "beginner" ? "学習に使える結果は、どれだけある？" : "学習データの蓄積"
        }
      >
        <div className="trio">
          <div className="stat">
            <small>品質確認済み候補</small>
            <b>{state.learning_count ?? 0}</b>
          </div>
          <div className="stat">
            <small>最低件数 / 銘柄</small>
            <b>{state.settings.minimum}</b>
          </div>
          <div className="stat">
            <small>カテゴリー最低件数</small>
            <b>{state.settings.category_minimum}</b>
          </div>
        </div>
        <ExperienceDetails title="学習と評価の分け方を確認">
          <p className="muted small spaced">
            時間順に学習・区間校正・評価を分離し、20営業日分の観測窓と価格の利用可能時刻をパージします。手動で学習し、改善条件を満たす場合のみ採用できます。
          </p>
        </ExperienceDetails>
        <div className="fields spaced">
          <label>
            対象銘柄
            <select value={symbol} onChange={(e) => setSymbol(e.target.value)}>
              <option value="">銘柄を選択</option>
              {confirmed.map((s) => (
                <option key={s.symbol}>{s.symbol}</option>
              ))}
            </select>
          </label>
        </div>
        <div className="actions spaced">
          <Btn
            primary
            disabled={!symbol}
            onClick={() =>
              run(async () => {
                const result = await api("/models/train/" + symbol, {});
                await refresh();
                await load();
                setMessage(
                  result.eligible
                    ? "学習・採用条件の評価が完了しました"
                    : "学習しましたが採用条件は未達です。モデルの理由を確認してください。",
                );
              })
            }
          >
            CPUで学習・比較評価
          </Btn>
          <Link to="settings">再学習条件を変更</Link>
        </div>
        <Table
          headers={["カテゴリー", "候補数"]}
          rows={cats.map((c) => [c, state.learning_counts_by_category?.[c] ?? 0])}
        />
      </Panel>
      <TrainingProgress key={symbol + state.asof} symbol={symbol} revision={state.asof} run={run} />
      <LearningReviewPanel key={symbol} symbol={symbol} run={run} refresh={refresh} />
      <Panel
        title={
          experience === "beginner" ? "学習した方法と、使えるかの確認" : "モデルのバージョンと評価"
        }
      >
        {models.length ? (
          models.map((m: Row) => (
            <article className="model-card" key={m.id}>
              <div className="panel-head">
                <h3>
                  {m.id} · {m.symbol}
                </h3>
                <Tag tone={state.active[m.symbol] === m.id ? "accent" : "gold"}>
                  {state.active[m.symbol] === m.id
                    ? "使用中"
                    : m.status === "rejected"
                      ? "改善条件未達"
                      : m.status === "insufficient_evidence"
                        ? "評価データ不足・採用不可"
                        : m.status === "candidate"
                          ? "採用候補"
                          : m.status === "adopted"
                            ? "採用済み"
                            : m.status}
                </Tag>
              </div>
              <p className="small muted">
                学習 {m.counts.fitting}件 / 区間校正 {m.counts.calibration}件 / 評価 {m.counts.test}
                件 / パージ {m.counts.purged}件
              </p>
              <p className="small muted">
                データ {stamp(m.data_start)} 〜 {stamp(m.data_end)} · 評価開始 {stamp(m.test_start)}
              </p>
              <ExperienceDetails title="予測誤差などの数値を詳しく確認">
                <Table
                  headers={["比較モデル", "MAE pp", "RMSE pp", "方向一致率", "区間カバレッジ"]}
                  rows={["candidate", "past_mean", "nearest_news", "previous"].map((k) => [
                    (
                      {
                        candidate: "新モデル",
                        past_mean: "過去平均",
                        nearest_news: "類似ニュース",
                        previous: "旧モデル／初回は過去平均",
                      } as Row
                    )[k],
                    m.report[k]?.mae == null ? "未評価" : m.report[k].mae.toFixed(3),
                    m.report[k]?.rmse == null ? "未評価" : m.report[k].rmse.toFixed(3),
                    m.report[k]?.direction_accuracy == null
                      ? "未評価"
                      : (m.report[k].direction_accuracy * 100).toFixed(1) + "%",
                    m.report[k]?.coverage == null
                      ? "—"
                      : (m.report[k].coverage * 100).toFixed(1) + "%",
                  ])}
                />
              </ExperienceDetails>
              <ExperienceDetails title="評価の細かな内訳を見る">
                <ModelDiagnostics report={m.report} />
              </ExperienceDetails>
              {m.report?.adoption_rule?.reasons?.length > 0 && (
                <Notice>採用しない理由: {m.report.adoption_rule.reasons.join(" / ")}</Notice>
              )}
              <div className="actions spaced">
                <Btn
                  primary
                  disabled={
                    !m.eligible || state.active[m.symbol] === m.id || m.status === "adopted"
                  }
                  onClick={() =>
                    run(async () => {
                      await api("/models/" + m.id + "/activate", {});
                      await refresh();
                      await load();
                    })
                  }
                >
                  改善を確認して採用
                </Btn>
                {m.status === "adopted" && state.active[m.symbol] !== m.id && (
                  <Btn
                    onClick={() =>
                      run(async () => {
                        await api("/models/" + m.id + "/rollback", {});
                        await refresh();
                        await load();
                      })
                    }
                  >
                    このモデルへロールバック
                  </Btn>
                )}
              </div>
            </article>
          ))
        ) : (
          <Empty>
            学習済みモデルはありません。過去事例の価格を取り込み、品質確認後に学習候補へ登録してください。
          </Empty>
        )}
        <div className="actions spaced" aria-label="モデルのページ">
          <Btn disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}>
            前のモデル
          </Btn>
          <span className="small muted">
            {modelTotal}件中 {modelTotal ? offset + 1 : 0}–{Math.min(offset + limit, modelTotal)}件
          </span>
          <Btn disabled={offset + limit >= modelTotal} onClick={() => setOffset(offset + limit)}>
            次のモデル
          </Btn>
        </div>
      </Panel>
      <Panel title="学習の実行履歴">
        <Table
          headers={["実行日時", "銘柄", "状態", "詳細"]}
          rows={runs.map((r: Row) => [stamp(r.at), r.symbol, r.status, r.error || r.model_id])}
        />
        <div className="actions spaced" aria-label="学習履歴のページ">
          <Btn
            disabled={runOffset === 0}
            onClick={() => setRunOffset(Math.max(0, runOffset - limit))}
          >
            前の履歴
          </Btn>
          <span className="small muted">
            {runTotal}件中 {runTotal ? runOffset + 1 : 0}–{Math.min(runOffset + limit, runTotal)}件
          </span>
          <Btn
            disabled={runOffset + limit >= runTotal}
            onClick={() => setRunOffset(runOffset + limit)}
          >
            次の履歴
          </Btn>
        </div>
      </Panel>
    </div>
  );
}
