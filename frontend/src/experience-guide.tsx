import { useState, type ReactNode } from "react";
import { useExperience } from "./experience";
import { Link, Notice, Panel } from "./components";

/** Keep the child tree mounted when switching modes, including unfinished forms. */
export function ExperienceDetails({ title, children }: { title: string; children: ReactNode }) {
  const { experience } = useExperience();
  const [expanded, setExpanded] = useState(false);
  const beginner = experience === "beginner";
  return (
    <details
      className={beginner ? "experience-details" : "experience-details-inline"}
      open={beginner ? expanded : true}
      onToggle={(event) => {
        if (beginner) setExpanded(event.currentTarget.open);
      }}
    >
      <summary hidden={!beginner}>{title}</summary>
      <div className={beginner ? "spaced" : undefined}>{children}</div>
    </details>
  );
}

export function BeginnerGuide({
  topic,
}: {
  topic: "dashboard" | "news" | "local" | "history" | "timeline" | "training" | "coverage";
}) {
  const { experience } = useExperience();
  if (experience !== "beginner") return null;
  if (topic === "dashboard")
    return (
      <Panel title="はじめての方へ：ニュースを調べる4ステップ">
        <ol className="experience-steps">
          <li className="experience-step">
            <span className="experience-step-index">1</span>
            <div>
              <Link to="global">気になるニュースを探す</Link>
              <p>キーワードやカテゴリーで絞り込めます。</p>
            </div>
          </li>
          <li className="experience-step">
            <span className="experience-step-index">2</span>
            <div>
              <strong>記事の内容と出典を確認</strong>
              <p>ニュースの見出しを押し、原文と関連する会社を確認します。</p>
            </div>
          </li>
          <li className="experience-step">
            <span className="experience-step-index">3</span>
            <div>
              <Link to="history">似たニュースの後を調べる</Link>
              <p>過去の株価反応は、今回も同じになる保証ではありません。</p>
            </div>
          </li>
          <li className="experience-step">
            <span className="experience-step-index">4</span>
            <div>
              <Link to="local">過去の反応を比較して記録する</Link>
              <p>
                採用前は参考分布と類似事例を調べます。条件を満たした採用モデルがある場合だけ予測を保存できます。
              </p>
            </div>
          </li>
        </ol>
        <p className="small muted spaced">
          最初はニュースを読むだけでも使えます。分析に必要な会社と価格は
          <Link to="coverage">対象市場</Link>から準備します。
        </p>
      </Panel>
    );
  const help = {
    news: [
      "この記事の読み方",
      "原文に書かれた内容と、AIの見立てを分けて確認しましょう。AIの分析は、外部サービスを使うボタンを押したときだけ実行します。",
    ],
    local: [
      "この画面でできること",
      "ニュースと会社を選ぶと、保存したデータだけで影響を調べます。データが足りないときは予測を作りません。予測を保存した後は「予測と実績」で答え合わせできます。",
    ],
    history: [
      "過去の例の見方",
      "実際の値動きと、市場全体を差し引いた値動きを比べます。似た記事でも別の要因があるため、同じ結果になるとは限りません。",
    ],
    timeline: [
      "市場全体との差を、期間ごとに比べます",
      "「異常リターン」は、会社の株価の変化から同じ期間の市場全体の変化を引いた値です。ニュースだけの効果を証明するものではありません。営業日は、その市場で取引があった日を数えます。",
    ],
    training: [
      "モデルの更新は、十分な結果が揃ってから",
      "過去の答えが揃ったニュースから学び、新しい方法が比較に合格したときだけ使い始めます。下の「採用しない理由」がある間は無理に更新する必要はありません。",
    ],
    coverage: [
      "分析の前に、会社と価格を準備します",
      "①SBI証券の取扱いを確認した会社を登録し、②その会社と市場全体の比較用データを取り込みます。確認ができていない会社は、購入できると判断しません。",
    ],
  }[topic];
  return (
    <div className="experience-guide">
      <Notice>
        <strong>{help[0]}</strong>
        <p className="spaced">{help[1]}</p>
      </Notice>
    </div>
  );
}

export function ProfessionalNote({ children }: { children: ReactNode }) {
  const { experience } = useExperience();
  return experience === "professional" ? (
    <aside className="experience-professional-note" aria-label="プロ向けの確認事項">
      {children}
    </aside>
  ) : null;
}
