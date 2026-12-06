import { useEffect, useState } from "react";
import type { components } from "./generated-api";
import { api } from "./api";
import { Btn, type Run } from "./components";

type ModelStatus = components["schemas"]["GroqModelStatus"];
export function GroqModelSettings({
  run,
  keyConfigured,
  revision,
  onChange,
}: {
  run: Run;
  keyConfigured: boolean;
  revision: number;
  onChange: () => void;
}) {
  const [status, setStatus] = useState<ModelStatus | null>(null);
  const [model, setModel] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setModels([]);
    setLoaded(false);
    setMessage("");
    void api<ModelStatus>("/credentials/groq/model").then(
      (value) => {
        if (active) {
          setStatus(value);
          setModel(value.model);
          setError("");
        }
      },
      () => {
        if (active)
          setError("モデルの設定状態を取得できませんでした。ページを開き直してください。");
      },
    );
    return () => {
      active = false;
    };
  }, [revision]);
  async function perform(action: () => Promise<void>) {
    setPending(true);
    setError("");
    setMessage("");
    await run(async () => {
      try {
        await action();
      } catch (e) {
        setError(e instanceof Error ? e.message : "モデルの操作に失敗しました。");
        throw e;
      }
    });
    setPending(false);
  }
  return (
    <section className="connection-check spaced" aria-label="Groqモデルの設定">
      <h3>使用するGroqモデル</h3>
      <p className="small muted spaced">
        現在：{status?.model || "読み込み中…"}（
        {status?.source === "session"
          ? "この起動中の設定"
          : status?.source === "environment"
            ? "環境変数"
            : "既定値"}
        ）
      </p>
      <p className="small muted spaced">
        一覧取得はモデル情報だけを読み込み、記事の送信・AI推論は行いません。一覧には音声などニュース分析に使えないモデルが含まれる場合があります。テキストのチャットとJSON出力に対応したモデルを選んでください。
      </p>
      <div className="actions spaced">
        <Btn
          disabled={pending || !keyConfigured}
          onClick={() =>
            void perform(async () => {
              const result = await api<{ models: string[] }>("/credentials/groq/models", {});
              setModels(result.models);
              setLoaded(true);
              setMessage(
                result.models.length
                  ? `${result.models.length}件取得しました。モデルを選んで「モデルを適用」を押してください。`
                  : "利用可能なモデルが一覧にありません。Groq側の権限を確認してください。",
              );
            })
          }
        >
          {pending ? "処理中…" : "モデル一覧を取得"}
        </Btn>
      </div>
      {!keyConfigured && (
        <p className="small gold spaced">一覧取得には、先にAPIキーの設定が必要です。</p>
      )}
      {loaded && models.length > 0 && (
        <label className="spaced">
          利用可能なモデル
          <select
            aria-label="利用可能なGroqモデル"
            value={models.includes(model) ? model : ""}
            onChange={(event) => setModel(event.target.value)}
          >
            <option value="">モデルを選択</option>
            {models.map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
        </label>
      )}
      <form
        className="fields spaced"
        onSubmit={(event) => {
          event.preventDefault();
          if (pending || !model.trim()) return;
          void perform(async () => {
            const next = await api<ModelStatus>("/credentials/groq/model", { model: model.trim() });
            setStatus(next);
            setModel(next.model);
            onChange();
            setMessage(
              "モデルを適用しました。再起動は不要です。次に「Groq接続を確認」を押してください。",
            );
          });
        }}
      >
        <label className="wide">
          モデルID（直接入力も可能）
          <input
            aria-label="GroqモデルID"
            required
            maxLength={200}
            value={model}
            onChange={(event) => setModel(event.target.value)}
            disabled={pending}
            autoComplete="off"
            spellCheck={false}
          />
        </label>
        <div className="actions wide">
          <button type="submit" className="btn primary" disabled={pending || !model.trim()}>
            モデルを適用
          </button>
          <Btn
            disabled={pending || status?.source !== "session"}
            onClick={() =>
              void perform(async () => {
                const next = await api<ModelStatus>("/credentials/groq/model/clear", {});
                setStatus(next);
                setModel(next.model);
                onChange();
                setMessage("起動時のモデル設定に戻しました。");
              })
            }
          >
            起動時のモデルに戻す
          </Btn>
        </div>
      </form>
      <p className="small muted spaced">
        変更はこのサーバーの起動中だけ有効です。次回も使う場合はGROQ_MODEL環境変数にモデルIDを設定してください。新しい分析に反映し、保存済み分析は元のモデル・結果のまま再利用します。接続確認だけではJSON分析の成功・利用枠・料金は保証されません。
      </p>
      {message && (
        <p role="status" className="small spaced">
          {message}
        </p>
      )}
      {error && (
        <p role="alert" className="small gold spaced">
          {error}
        </p>
      )}
    </section>
  );
}
