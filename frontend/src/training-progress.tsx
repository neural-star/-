import { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "./generated-api";
import { api, stamp } from "./api";
import { Btn, Empty, Link, Notice, Panel, Tag, type Run } from "./components";

type Readiness = components["schemas"]["TrainingReadiness"];
export function TrainingProgress({
  symbol,
  revision,
  run,
}: {
  symbol: string;
  revision: string;
  run: Run;
}) {
  const [result, setResult] = useState<Readiness | null>(null);
  const [failed, setFailed] = useState(false);
  const request = useRef(0);
  const load = useCallback(async () => {
    const current = ++request.current;
    setFailed(false);
    try {
      const next = await api<Readiness>("/training/readiness/" + encodeURIComponent(symbol));
      if (current === request.current) setResult(next);
    } catch (error) {
      if (current === request.current) setFailed(true);
      throw error;
    }
  }, [symbol]);
  useEffect(() => {
    if (symbol) void run(load);
    return () => {
      request.current += 1;
    };
  }, [symbol, revision, load, run]);
  return (
    <Panel title="採用までの準備状況" right={<Tag>精度は未評価</Tag>}>
      <p className="small muted">
        基準は緩めず、実際に学習で使う時系列分割・パージの件数を確認します。この確認では学習や評価予算の消費は行いません。
      </p>
      {!symbol ? (
        <Empty>上で対象銘柄を選ぶと不足条件を確認できます。</Empty>
      ) : failed ? (
        <Empty>
          準備状況を取得できませんでした。画面上のエラー内容を確認して再試行してください。
          <Btn onClick={() => run(load)}>準備状況を再確認</Btn>
        </Empty>
      ) : result?.symbol === symbol ? (
        <>
          <p className="spaced">
            <Tag tone={result.status === "ready_for_training" ? "accent" : "gold"}>
              {result.status === "ready_for_training"
                ? "データ条件は準備済み・採用は未判定"
                : "データ・評価期間を蓄積中"}
            </Tag>
          </p>
          <div className="readiness-checks spaced">
            {result.checks.map((check) => (
              <div key={check.code}>
                <div className="panel-head">
                  <span>{check.label}</span>
                  <strong>
                    {check.current} / {check.required}
                  </strong>
                </div>
                <progress max={1} value={check.progress} aria-label={check.label} />
                <span className="small muted">{check.passed ? "件数条件を満たす" : "不足"}</span>
              </div>
            ))}
          </div>
          <p className="small muted spaced">
            評価候補予算は全銘柄で共通：{result.campaign.used} / {result.campaign.limit}
            回使用。自動リセットしません。
          </p>
          <Notice>
            評価側の40営業日ブロック20個には、最短でも
            {result.evaluation_window.minimum_span_sessions}
            営業日に相当する時間幅が必要です。記事を増やすだけでは満たせません。基準を満たしても性能評価に合格するとは限りません。
          </Notice>
          {result.blockers.length > 0 && (
            <details className="spaced">
              <summary>不足・重複の理由を確認（{result.blockers.length}件）</summary>
              <ul>
                {result.blockers.map((value, index) => (
                  <li key={index}>{value}</li>
                ))}
              </ul>
            </details>
          )}
          <p className="small spaced">
            直近30暦日に実績が確定した完了イベント：{result.recent_30_calendar_days}件
          </p>
          {result.count_estimate ? (
            <p className="small muted">
              件数だけの到達推定：{result.count_estimate.date}。{result.count_estimate.note}
            </p>
          ) : result.checks.find((check) => check.code === "events")?.passed ? (
            <p className="small muted">
              イベントの最低件数には到達しています。他の条件も確認してください。
            </p>
          ) : (
            <p className="small muted">
              件数の到達推定：観測不足・一括取り込み等のため算出しません。
            </p>
          )}
          <p className="small muted">{result.note}</p>
          <p className="small muted">
            確認 {stamp(result.asof)} · {result.policy_version}
          </p>
          <div className="actions spaced">
            <Btn onClick={() => run(load)}>準備状況を再確認</Btn>
            <Link to="history">過去の反応を見る</Link>
            <Link to="timeline">参考分布・期間比較</Link>
          </div>
        </>
      ) : (
        <Empty>準備状況を確認中…</Empty>
      )}
    </Panel>
  );
}
