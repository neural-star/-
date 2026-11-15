import { useState, type ReactNode } from "react";
import { BookOpen, CheckCircle2, Search } from "lucide-react";
import type { ScreenContext } from "../screen-context";
import { mode } from "../api";
import { Empty, Link, Notice, Panel, Table, Tag } from "../components";
import { ApiReference } from "../api-reference";
import "../docs.css";

interface Topic {
  id: string;
  title: string;
  description: string;
  keywords: string;
  content: ReactNode;
}

export function DocsView({ state }: Pick<ScreenContext, "state">) {
  const [query, setQuery] = useState("");
  const confirmed = state.stocks.filter((stock) => stock.status === "confirmed").length;
  const topics: Topic[] = [
    {
      id: "start",
      title: "まずはニュースを1件分析する",
      description: "ニュース → 内容を理解 → 関連銘柄 → 過去事例、の順に進みます。",
      keywords: "初めて 始め方 使い方 ダッシュボード 入力 デモ 実データ 表示モード",
      content: (
        <>
          <ol>
            <li>
              画面上部で「実データ」または「デモ（架空）」を選びます。2つのデータは別々に保存します。
            </li>
            <li>「世界のニュース」でRSSを取得するか、「ニュース入力」から記事を登録します。</li>
            <li>
              記事を開いて配信元・原文・公開日時を確認します。Groq分析は実データで利用します。
            </li>
            <li>
              「対象市場」で確認済み銘柄を準備すると、関連付け・ローカル分析・過去事例の調査に進めます。
            </li>
          </ol>
          <p className="small muted spaced">
            見た目は「表示：かんたん／標準／プロ」で変更できます。分析の採用基準やデータは変わりません。
          </p>
          <div className="actions spaced">
            <Link to="global">ニュースを探す</Link>
            <Link to="input">ニュースを入力</Link>
            <Link to="settings">表示・APIを設定</Link>
          </div>
        </>
      ),
    },
    {
      id: "groq",
      title: "Groq分析ができないとき",
      description: "実データ・キー・通信を順に確認します。キー設定済みは接続成功を意味しません。",
      keywords:
        "groq api key キー 未設定 エラー 失効 401 403 429 500 502 接続 モデル 分析 未分析 保存",
      content: (
        <>
          <ol>
            <li>画面上部を「実データ」にします。デモの記事は外部AIに送信しません。</li>
            <li>
              「設定」のGroqキー入力欄に有効なキーを入力します。この起動中だけ保持し、サーバー再起動で消去します。
            </li>
            <li>
              「使用するGroqモデル」で「モデル一覧を取得」し、モデルを選択して「モデルを適用」を押します。IDを直接入力することもできます。変更はこの起動中だけ有効で、再起動は不要です。続いて「Groq接続を確認」でキーと選択モデルの利用可否を確認します。モデル一覧を問い合わせる操作で、記事の送信やAI推論は行いません。
            </li>
            <li>
              「世界のニュース」で実際の記事を開き、「Groqで分析」を押します。タイトル・本文がGroqへ送信されます。
            </li>
            <li>
              失敗した場合は画面の原因と調査IDを確認します。キーの失効、利用枠、選択モデル、通信先への接続を確認して再実行します。
            </li>
          </ol>
          <p className="small muted spaced">
            接続確認が成功しても、記事分析時の利用枠や生成成功を保証するものではありません。環境変数のGROQ_API_KEYでも設定できます。GROQ_MODELの既定値はllama-3.3-70b-versatileです。モデルの利用可否はご自身のGroq契約で確認してください。キーはチャットやGitへ貼り付けないでください。
          </p>
          <Notice>
            概要や影響の説明はAIによる推測を含みます。「引用文字列一致」も意味や因果関係の正しさの保証ではありません。保存済み分析は再利用し、再表示のためのAPI呼び出しを抑えます。
          </Notice>
          <div className="actions spaced">
            <Link to="settings">Groqの設定へ</Link>
            <a
              className="text-btn"
              href="https://console.groq.com/docs/overview"
              target="_blank"
              rel="noreferrer"
            >
              Groq公式ドキュメント
            </a>
          </div>
        </>
      ),
    },
    {
      id: "prices",
      title: "SBI取扱銘柄と、株価データの用意",
      description: "SBIの取扱確認と株価の取得は別の操作です。SBI口座への接続機能はありません。",
      keywords:
        "SBI 証券 株価 価格 CSV JSON yfinance Yahoo キー不要 api 調整済み benchmark ベンチマーク TOPIX 取扱 銘柄一覧",
      content: (
        <>
          <ol>
            <li>
              SBI証券の公式情報で取扱いを確認します。企業名・ティッカー・市場・通貨・業種と、確認元・日時を記録してください。
            </li>
            <li>
              「対象市場」の「銘柄とSBI取扱状況をフォームで設定」で登録・編集します。企業名、銘柄ID、市場、通貨、業種、ベンチマークを入力し、SBIの確認元と実際の確認日時を記録して「確認済み」にします。CSV/JSONの一括取り込みも利用できます。
            </li>
            <li>
              銘柄詳細の「yfinanceで株価を取得」でYahoo
              Financeの日次終値を取得します。APIキーは不要です。日本株の4桁コードには.Tを自動補完し、必要なら価格取得用ティッカーを指定します。例：7203.T、AAPL、0700.HK。
            </li>
            <li>
              「ベンチマークをyfinanceで取得」で登録したベンチマークも取得します。調整済み終値が提供された場合だけ学習用候補になります。同じ市場・通貨・調整方針の系列を選んでください。CSV/JSONも引き続き使えます。
            </li>
          </ol>
          <Notice>
            yfinanceはYahoo非公式の研究・教育向けライブラリです。最大2年の日次データを要求し、調整済み列がない価格は未調整として学習対象外にします。取得当日が取引終了前なら除外します。取得成功・提供の継続・データの完全性は保証されません。Yahooの利用条件を確認してください。SBI証券から株価を自動取得する機能、口座認証、注文機能はありません。
          </Notice>
          <p className="small muted spaced">
            SBI等の画面から取得できるファイルでも、項目・利用条件・調整方針を確認し、このアプリのCSV/JSON書式へ変換してください。出典を確認できないデータを「SBIの株価」と表示しません。API側のティッカーが異なる場合は銘柄リストのprice_provider_symbolに指定できます。
          </p>
          <details className="experience-details spaced">
            <summary>取り込み書式を確認</summary>
            <div className="flow spaced">
              <p>銘柄CSVの基本列</p>
              <pre className="docs-code">
                <code>
                  symbol,name,market,country,currency,sector,benchmark,status,verification_source,verified_at
                </code>
              </pre>
              <p>価格CSVの列</p>
              <pre className="docs-code">
                <code>
                  symbol,session,close,volume,adjusted,source,available_at,historical_source
                </code>
              </pre>
              <p className="small muted">
                sessionは現地取引日、available_atは終値確定後のタイムゾーン付き利用可能時刻、adjusted=trueは調整済みを表します。過去データを今日取得しただけなら、当時入手済みとは扱いません。historical_sourceは当時の入手根拠を本当に持つ場合だけ指定します。表の値は自分の確認結果とデータで埋めてください。
              </p>
            </div>
          </details>
          <div className="actions spaced">
            <Link to="coverage">銘柄・価格を取り込む</Link>
            <a
              className="text-btn"
              href="https://www.sbisec.co.jp/"
              target="_blank"
              rel="noreferrer"
            >
              SBI証券公式サイト
            </a>
            <a
              className="text-btn"
              href="https://ranaroussi.github.io/yfinance/"
              target="_blank"
              rel="noreferrer"
            >
              yfinanceの資料
            </a>
          </div>
        </>
      ),
    },
    {
      id: "related",
      title: "関連銘柄はどのように選ばれる？",
      description:
        "登録済みの取扱確認済み銘柄から、自動で候補を探します。全世界の銘柄を自動登録する機能ではありません。",
      keywords: "自動 銘柄 選択 関連 影響 会社 ティッカー 業種 推定 検出 候補",
      content: (
        <>
          <Table
            headers={["経路", "選び方", "注意点"]}
            rows={[
              [
                "記事の関連銘柄",
                "明示的に指定した銘柄、記事中のティッカー・企業名を照合",
                "企業の別名や、名前が出ない間接的な影響は見逃す場合があります。",
              ],
              [
                "Groqの関連銘柄",
                "送信した許可銘柄から、記事の文脈と影響理由をAIが提案",
                "AIの仮説です。未確認・期限切れの銘柄は候補にできません。",
              ],
              [
                "ローカル分析の対象",
                "選択した1銘柄について分析。未指定なら一意に推定できる場合だけ自動選択",
                "候補が0件・複数件なら、自分で対象を選びます。",
              ],
            ]}
          />
          <p className="small muted spaced">
            まず自分が調べたい市場・銘柄リストを登録してください。確認済みリストが空なら、候補を選ぶ母集団も空です。Groqの仮説、語句による関連付け、学習モデルの予測は、それぞれ別の結果として確認します。
          </p>
          <div className="actions spaced">
            <Link to="coverage">候補となる銘柄を登録</Link>
            <Link to="local">分析する銘柄を選ぶ</Link>
          </div>
        </>
      ),
    },
    {
      id: "local",
      title: "ローカルAIとデータ不足の意味",
      description:
        "ローカル分析にGroqキーは不要です。分類・検索・予測・学習で外部AIを呼び出しません。",
      keywords: "AI ローカル CPU 埋め込み TF-IDF モデル ファイル オフライン データ不足 学習 未採用",
      content: (
        <>
          <ol>
            <li>
              「ニュースを分析」でニュースと確認済み銘柄を選び、「ローカルで分析」を押します。
            </li>
            <li>カテゴリー、類似記事、参照件数、利用可能な過去の反応を確認します。</li>
            <li>
              採用済みモデルと十分なデータがある場合だけ、期間別の予測を表示します。データ不足や未採用は予測を作らず表示します。
            </li>
          </ol>
          <p className="small muted spaced">
            初期状態は文字TF-IDF検索です。多言語埋め込みを使う場合は、READMEの導入手順に従いモデルファイルを準備し、NI_EMBEDDING_MODELにローカルディレクトリを設定します。導入時のダウンロードと、導入後のオフライン推論は別です。
          </p>
          <div className="actions spaced">
            <Link to="local">ローカル分析へ</Link>
            <Link to="history">過去の類似事例へ</Link>
            <Link to="training">学習状況を確認</Link>
          </div>
        </>
      ),
    },
    {
      id: "training-progress",
      title: "学習の準備状況と候補の品質確認",
      description: "予測が使えるまでの不足条件を確認し、完了した事例をまとめて探せます。",
      keywords: "学習 準備 進捗 いつ 予算 ブロック レビュー 候補 品質 確認 登録 除外",
      content: (
        <>
          <ol>
            <li>
              「学習とモデル」で対象銘柄を選び、「採用までの準備状況」を確認します。学習・校正・評価の件数、時間ブロック、残り評価予算を表示します。
            </li>
            <li>
              「レビュー候補を抽出」で保存済みデータを100記事ずつ確認します。続きがあれば「次の100記事を確認」を押します。
            </li>
            <li>
              「機械条件OK・人の確認待ち」に絞り、記事・株価・来歴を確認してください。同意と品質スコアの入力後に登録できます。品質は利用者の申告で、自動採点ではありません。
            </li>
            <li>不要な候補は除外できます。登録済みの学習記録・過去の予測は変更しません。</li>
          </ol>
          <Notice>
            最低件数の到達推定とモデル採用日は異なります。件数が揃っても、時間幅・未使用の評価期間・性能条件が必要です。採用前も「過去の類似事例」「影響期間」の参考分布を利用できます。
          </Notice>
          <div className="actions spaced">
            <Link to="training">準備状況と候補を確認</Link>
            <Link to="history">過去の反応を確認</Link>
          </div>
        </>
      ),
    },
    {
      id: "verification",
      title: "予測の保存と答え合わせ",
      description: "1・2・3・5・10・20営業日の予測を固定し、後日取得した実績と比較します。",
      keywords: "予測 保存 固定 実績 比較 結果待ち 営業日 20 日後 異常リターン 学習 MAE 誤差",
      content: (
        <>
          <ol>
            <li>
              採用済みモデルによる現在のニュースの予測が出たら、「予測を固定して保存」を押します。経過済みの期間を過去の予測として作りません。
            </li>
            <li>対象期間が経過した後、対象株とベンチマークの調整済み終値を取り込みます。</li>
            <li>
              「予測と実績」の「実績更新」で照合し、実際のリターン、異常リターン、予測誤差、方向の一致を確認します。
            </li>
            <li>
              品質と全期間の実績を確認した事例だけ、学習候補へ登録します。1件の分析だけでは学習・モデル更新を行いません。
            </li>
          </ol>
          <Notice>
            「結果待ち」は期間が未経過、「データ不足」は必要な株価等が未取得です。異常リターンは対象株とベンチマークのリターンの差であり、ニュースの因果効果を保証しません。
          </Notice>
          <p className="small muted spaced">
            引け後・休場日の記事は次の取引可能日から観測します。日次終値による近似なので、日中公開の記事には公開前の当日値動きも含まれます。保存した予測や確定済み実績は、モデル更新で書き換えません。
          </p>
          <div className="actions spaced">
            <Link to="compare">予測と実績へ</Link>
            <Link to="timeline">期間ごとの反応へ</Link>
          </div>
        </>
      ),
    },
    {
      id: "operations",
      title: "保存・更新・トラブル対応",
      description:
        "データは起動しているサーバーに保存します。Codespacesは自分の環境で更新と再起動が必要です。",
      keywords:
        "起動 再起動 バックアップ 復元 更新 Codespaces 同一オリジン エラー 障害 ログ キー 消える",
      content: (
        <>
          <ul>
            <li>
              「設定」でバックアップ・取得ジョブ・失敗履歴を確認できます。JSONエクスポートはDBの完全バックアップとは異なります。
            </li>
            <li>
              GitHubへ変更が反映されても、起動中の別環境は更新されません。サーバーを停止し、git pull
              --ff-only origin main、bash scripts/setup.sh、bash
              scripts/dev.shを実行してからブラウザを再読み込みします。
            </li>
            <li>
              Codespacesの「同一オリジン」エラーは、公開転送URLのHTTPS
              OriginをNI_TRUSTED_ORIGINへ正確に設定して再起動します。末尾のスラッシュや#settingsは含めません。転送ポートは非公開のままにしてください。
            </li>
            <li>
              サーバー再起動でGroqの一時キーは消去されます。再入力するか、環境変数で設定します。
            </li>
          </ul>
          <p className="small muted spaced">
            調査時は画面の調査ID・操作・時刻と、サーバー側ログを照合します。APIキー、認証情報、記事本文を問い合わせやGitへ貼り付けないでください。
          </p>
          <div className="actions spaced">
            <Link to="settings">運用設定・バックアップへ</Link>
          </div>
        </>
      ),
    },
    {
      id: "reference",
      title: "API・詳細仕様を確認する",
      description: "利用者向けのこのページと、開発者向けのAPI定義・運用資料を使い分けられます。",
      keywords:
        "docs ドキュメント documentation api swagger openapi 仕様 README ソース 開発 ライセンス",
      content: (
        <>
          <ApiReference />
          <div className="actions spaced">
            <a className="text-btn" href="/openapi.json" target="_blank" rel="noreferrer">
              OpenAPI JSON
            </a>
            <a
              className="text-btn"
              href="https://github.com/neural-star/-/blob/main/README.md"
              target="_blank"
              rel="noreferrer"
            >
              起動・モデル導入（README）
            </a>
            <a
              className="text-btn"
              href="https://github.com/neural-star/-/blob/main/docs/REAL_DATA_RUNBOOK.md"
              target="_blank"
              rel="noreferrer"
            >
              1市場・3銘柄の実データ運用手順
            </a>
            <a
              className="text-btn"
              href="https://github.com/neural-star/-/blob/main/docs/SPEC_STATUS.md"
              target="_blank"
              rel="noreferrer"
            >
              仕様別の実装状況
            </a>
          </div>
          <p className="small muted spaced">
            外部の資料は接続が必要です。GitHubの非公開リポジトリは閲覧権限が必要です。この使い方ページとAPI一覧の表示機能はアプリに同梱されています。
          </p>
        </>
      ),
    },
  ];
  const normalized = query.trim().toLocaleLowerCase();
  const visible = topics.filter((topic) =>
    `${topic.title} ${topic.description} ${topic.keywords}`
      .toLocaleLowerCase()
      .includes(normalized),
  );
  function jump(id: string) {
    const heading = document.getElementById("docs-" + id);
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    heading?.scrollIntoView({ block: "start", behavior: reduceMotion ? "auto" : "smooth" });
    heading?.focus({ preventScroll: true });
  }
  return (
    <div className="flow docs-view">
      <Panel
        title="知りたいことから探す"
        right={
          <Tag tone="accent">
            <BookOpen size={13} /> 使い方ガイド
          </Tag>
        }
      >
        <p className="muted">Groq分析、株価の準備、関連銘柄の選び方を、この画面で確認できます。</p>
        <label className="docs-search spaced">
          <span className="small">ドキュメントを検索</span>
          <span className="docs-search-field">
            <Search size={17} aria-hidden="true" />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              type="search"
              placeholder="例：Groq、SBI、関連銘柄、データ不足"
            />
          </span>
        </label>
        <nav className="docs-toc spaced" aria-label="使い方の目次">
          {visible.map((topic) => (
            <button
              className="docs-topic-btn"
              key={topic.id}
              type="button"
              onClick={() => jump(topic.id)}
            >
              {topic.title}
            </button>
          ))}
        </nav>
        <p className="small muted spaced" role="status">
          {visible.length}件のガイド{normalized && `：${query}`}
        </p>
      </Panel>
      <Panel
        title="このワークスペースの準備状況"
        right={<CheckCircle2 size={18} aria-hidden="true" />}
      >
        <div className="tags spaced">
          <Tag tone={mode === "real" ? "accent" : "gold"}>
            {mode === "real" ? "実データ" : "デモ・外部AI送信なし"}
          </Tag>
          <Tag tone={state.providers.groq ? "accent" : "gold"}>
            Groqキー {state.providers.groq ? "設定済み・接続結果は設定へ" : "未設定"}
          </Tag>
          <Tag tone={confirmed ? "accent" : "gold"}>取扱確認済み {confirmed}銘柄</Tag>
          <Tag>保存価格 {state.price_count}件</Tag>
        </div>
        <p className="small muted spaced">
          価格件数だけでは分析可能とは判断できません。対象株・ベンチマーク・調整方針・必要期間が揃うことが条件です。
        </p>
      </Panel>
      {visible.map((topic) => (
        <section className="panel docs-topic" key={topic.id} aria-labelledby={"docs-" + topic.id}>
          <h2 id={"docs-" + topic.id} tabIndex={-1}>
            {topic.title}
          </h2>
          <p className="muted spaced">{topic.description}</p>
          <div className="spaced">{topic.content}</div>
        </section>
      ))}
      {!visible.length && (
        <Empty>
          一致するガイドがありません。「Groq」「株価」「予測」など短い言葉で検索してください。
          <div className="actions spaced">
            <button className="btn" type="button" onClick={() => setQuery("")}>
              すべてのガイドを表示
            </button>
          </div>
        </Empty>
      )}
    </div>
  );
}
