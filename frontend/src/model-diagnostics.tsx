import { useExperience } from "./experience";
import { Row, stamp } from "./api";
import { Notice, Table, Tag } from "./components";

const number = (value: number | null | undefined, digits = 3) =>
  value == null ? "—" : value.toFixed(digits);
const percent = (value: number | null | undefined) =>
  value == null ? "—" : (value * 100).toFixed(1) + "%";
const metricsRow = (name: string, metric: Row) => [
  name,
  metric.count ?? "—",
  metric.observations ?? "—",
  number(metric.mae),
  number(metric.rmse),
  percent(metric.direction_accuracy),
  percent(metric.coverage),
];
export function ModelDiagnostics({ report }: { report: Row }) {
  const walk = report.walk_forward;
  const { experience } = useExperience();
  return (
    <details className="model-diagnostics spaced" open={experience === "professional" || undefined}>
      <summary>時間順の評価・期間別・カテゴリー別の内訳</summary>
      <div className="stack spaced">
        <Notice>
          {report.protocol?.note ||
            "このモデルは追加の評価条件を記録する前の版です。実市場性能の最終検証を完了したと解釈しないでください。"}
        </Notice>
        <div className="tags">
          <Tag>
            時系列の基準{" "}
            {report.protocol?.time_axis === "feature_at" ? "本文の利用可能時刻" : "記録なし"}
          </Tag>
          <Tag>
            評価期間の再利用{" "}
            {report.protocol?.evaluation_reuse_allowed === false ? "禁止" : "記録なし"}
          </Tag>
          <Tag>
            独立した最終検証 {report.protocol?.final_holdout_claim ? "別途結果を確認" : "未完了"}
          </Tag>
        </div>
        {report.adoption_rule && (
          <p className="small muted">
            採用比較: {report.adoption_rule.baseline} · 必要なMAE改善率{" "}
            {percent(report.adoption_rule.minimum_improvement)} · 最低診断数{" "}
            {report.adoption_rule.minimum_diagnostic_folds} ·{" "}
            {report.adoption_rule.passed ? "採用条件に適合" : "採用条件に未適合"}
          </p>
        )}
        {report.gate && (
          <section>
            <h4>採用判定と改善幅の不確実性</h4>
            <p className="small muted">
              {report.gate.assumptions ||
                "検証可能なブロック数と開発診断を満たしたときだけ採用を検討します。"}
            </p>
            <div className="tags spaced">
              <Tag>時系列ブロック {report.gate.block_count ?? "未記録"}</Tag>
              <Tag>診断での勝利 {report.gate.diagnostic_wins ?? "未記録"}</Tag>
            </div>
            {report.gate.campaign && (
              <p className="small muted spaced">
                候補の検査予算 {report.gate.campaign.number} / {report.gate.campaign.limit} ·
                1候補の片側水準 {percent(report.gate.campaign.alpha)} · 全体予算{" "}
                {percent(report.gate.campaign.family_alpha)}
                。予算内での近似的な補正であり、実市場の誤採用率を保証しません。
              </p>
            )}
            {(report.adoption_rule?.reasons || []).length > 0 && (
              <ul className="small gold spaced">
                {report.adoption_rule.reasons.map((reason: string) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            )}
            <Table
              headers={["比較基準", "正規化改善幅", "片側下限", "判定"]}
              rows={Object.entries(report.gate.comparisons || {}).map(([name, value]) => {
                const c = value as Row;
                return [
                  name,
                  number(c.mean),
                  number(c.lower_bound),
                  c.passed ? "条件適合" : "条件未達",
                ];
              })}
            />
          </section>
        )}
        <section>
          <h4>ウォークフォワード診断</h4>
          <p className="small muted spaced">
            {walk?.purpose || "追加の時間順診断は記録されていません。"} · {walk?.status || "未記録"}
          </p>
          <div className="spaced">
            <Table
              headers={[
                "診断",
                "学習 / 評価件数",
                "学習ラベル利用期限",
                "評価期間",
                "新モデル MAE pp",
                "過去平均 MAE pp",
              ]}
              rows={(walk?.folds || []).map((fold: Row, index: number) => [
                index + 1,
                `${fold.train_count} / ${fold.test_count}`,
                stamp(fold.train_label_end),
                <>
                  {stamp(fold.test_start)}
                  <br />〜 {stamp(fold.test_end)}
                </>,
                number(fold.candidate?.mae),
                number(fold.past_mean?.mae),
              ])}
            />
          </div>
        </section>
        <section>
          <h4>期間別の評価</h4>
          <p className="small muted">誤差はパーセントポイント。観測数は各期間の計算数です。</p>
          <div className="spaced">
            <Table
              headers={[
                "期間",
                "事例数",
                "観測数",
                "MAE pp",
                "RMSE pp",
                "方向一致率",
                "区間カバレッジ",
              ]}
              rows={Object.entries(report.per_horizon || {}).map(([horizon, metric]) =>
                metricsRow(horizon + "営業日", metric as Row),
              )}
            />
          </div>
        </section>
        <section>
          <h4>カテゴリー別の評価</h4>
          <p className="small muted">
            少数の事例の成績だけで予測精度を判断しないでください。カテゴリーの評価指標と、モデル適用に必要な最低学習件数は別の条件です。
          </p>
          <div className="spaced">
            <Table
              headers={[
                "カテゴリー",
                "事例数",
                "観測数",
                "MAE pp",
                "RMSE pp",
                "方向一致率",
                "区間カバレッジ",
              ]}
              rows={Object.entries(report.per_category || {}).map(([category, metric]) =>
                metricsRow(category, metric as Row),
              )}
            />
          </div>
        </section>
      </div>
    </details>
  );
}
