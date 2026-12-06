import { GroqModelSettings } from "./groq-model-settings";
import { useEffect, useState } from "react";
import type { components } from "./generated-api";
import { api, stamp } from "./api";
import { Link } from "./components";
import type { Run } from "./components";

type KeyStatus = components["schemas"]["GroqKeyStatus"];

/** Only transient input state; never write a key to storage, URLs or logs. */
export function GroqKeySettings({ run, refresh }: { run: Run; refresh: () => Promise<unknown> }) {
  const [status, setStatus] = useState<KeyStatus | null>(null);
  const [key, setKey] = useState("");
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  const [loadError, setLoadError] = useState("");
  const [reload, setReload] = useState(0);
  const [check, setCheck] = useState<{ model: string; checked_at: string } | null>(null);
  const [checkError, setCheckError] = useState("");
  useEffect(() => {
    let active = true;
    void api<KeyStatus>("/credentials/groq").then(
      (result) => {
        if (active) {
          setStatus(result);
          setLoadError("");
        }
      },
      () => {
        if (active) setLoadError("キーの設定状態を取得できませんでした。");
      },
    );
    return () => {
      active = false;
    };
  }, [reload]);
  return (
    <section className="spaced" aria-label="Groqキーの一時設定">
      <h3>Groqのキーを設定</h3>
      <p className="small muted spaced">
        ニュースを外部AIで分析するときだけ必要です。ローカル分析には不要です。
        チャットに貼ったキーは失効・再発行し、新しいキーをこの画面で入力してください。
      </p>
      {loadError && (
        <p role="alert">
          {loadError}{" "}
          <button type="button" className="text-btn" onClick={() => setReload((v) => v + 1)}>
            状態を再取得
          </button>
        </p>
      )}
      <p className="small spaced" role="status">
        {status == null
          ? "設定状態を読み込み中…"
          : status.source === "session"
            ? "この起動中の一時キーを使用します。接続・利用枠は未確認です。"
            : status.source === "environment"
              ? "起動時の環境変数に設定されたキーを使用します。接続は未確認です。"
              : "キーは未設定です。"}
      </p>
      <form
        className="fields spaced"
        onSubmit={(event) => {
          event.preventDefault();
          if (!key || pending) return;
          const value = key;
          setKey("");
          setMessage("");
          setPending(true);
          setCheck(null);
          setCheckError("");
          void run(async () => {
            setStatus(await api<KeyStatus>("/credentials/groq", { api_key: value }));
            setMessage(
              "この起動中だけ設定しました。設定操作ではGroqへの接続・分析は行っていません。",
            );
            setReload((value) => value + 1);
            await refresh();
          }).finally(() => setPending(false));
        }}
      >
        <label className="wide">
          新しいGroq APIキー
          <input
            type="password"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            name="groq-session-key"
            value={key}
            maxLength={200}
            required
            disabled={pending}
            aria-describedby="groq-key-retention"
            onChange={(event) => {
              setKey(event.target.value);
              setMessage("");
            }}
          />
        </label>
        <p className="small muted wide" id="groq-key-retention">
          キーはアプリのメモリーでのみ保持し、サーバー停止で消えます。アプリはブラウザーの保存領域・DB・設定ファイルへ書き込みません。
          入力欄は送信時に消去します。次回起動でも使う場合はGROQ_API_KEY環境変数を設定してください。
        </p>
        <div className="actions wide">
          <button type="submit" className="btn primary" disabled={pending || !key}>
            この起動中だけ設定
          </button>
          <button
            type="button"
            className="btn"
            disabled={pending || status?.source !== "session"}
            onClick={() => {
              setPending(true);
              setMessage("");
              setKey("");
              setCheck(null);
              setCheckError("");
              void run(async () => {
                setStatus(await api<KeyStatus>("/credentials/groq/clear", {}));
                setMessage(
                  "一時設定を解除しました。起動時の環境変数がある場合は、そのキーに戻ります。",
                );
                setReload((value) => value + 1);
                await refresh();
              }).finally(() => setPending(false));
            }}
          >
            一時設定を解除
          </button>
        </div>
      </form>
      {message && (
        <p className="small spaced" role="status">
          {message}
        </p>
      )}
      <GroqModelSettings
        run={run}
        keyConfigured={!!status?.configured}
        revision={reload}
        onChange={() => {
          setCheck(null);
          setCheckError("");
        }}
      />
      <div className="connection-check spaced">
        <h3>Groqへの接続を確認</h3>
        <p className="small muted spaced">
          設定したキーでモデル一覧を取得します。記事の送信やAI推論は行いません。接続できても、分析用の利用枠や回答の成功は保証されません。
        </p>
        <div className="actions spaced">
          <button
            type="button"
            className="btn"
            disabled={pending || !status?.configured}
            onClick={() => {
              setPending(true);
              setCheck(null);
              setCheckError("");
              void run(async () => {
                try {
                  setCheck(
                    await api<{ model: string; checked_at: string }>("/credentials/groq/check", {}),
                  );
                } catch (error) {
                  setCheckError(
                    error instanceof Error ? error.message : "接続を確認できませんでした。",
                  );
                  throw error;
                }
              }).finally(() => setPending(false));
            }}
          >
            {pending ? "処理中…" : "Groq接続を確認"}
          </button>
          <Link to="global">実データのニュースを選ぶ</Link>
          <Link to="docs">設定・エラーの対処</Link>
        </div>
        {check && (
          <p role="status" className="small up spaced">
            接続を確認しました：{check.model} がモデル一覧にあります（{stamp(check.checked_at)}
            ）。次に実データのニュース詳細で「Groqで分析」を押してください。AI推論はまだ実行していません。
          </p>
        )}
        {checkError && (
          <p className="small gold spaced">接続を確認できませんでした：{checkError}</p>
        )}
      </div>
      <p className="small muted spaced">
        実データのニュース詳細でGroq分析を実行すると、記事がGroqへ送信され、契約に応じて利用枠や料金が発生します。デモでは送信しません。
      </p>
    </section>
  );
}
