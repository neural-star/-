"""CPU-only local inference/training. This module performs no HTTP requests.
Artifacts are JSON coefficients/vocabulary, never externally supplied pickle files.
"""
import os
from pathlib import Path
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import Ridge
from .db import all_records, get, put, uid, now, settings
from .market import actuals, HORIZONS, ts

CATEGORIES = {'金融政策': ['金利', '日銀', '利上げ', '利下げ', 'federal', 'interest rate'],
              '半導体・AI': ['半導体', 'ai', 'chip', 'semiconductor'], '企業決算': ['決算', '利益', 'earnings', 'profit'],
              'エネルギー': ['原油', '石油', 'oil', 'energy'], '地政学': ['戦争', '軍', 'war', 'conflict'],
              'M&A': ['買収', '合併', 'acquisition', 'merger'], '規制・法律': ['規制', '関税', 'tariff', 'regulation']}


def content(news):
    return news['title'] + '\n' + news.get('body', '')


def classify(news):
    t = content(news).lower()
    scores = {cat: sum(word in t for word in words) for cat, words in CATEGORIES.items()}
    return max(scores, key=scores.get) if max(scores.values()) else 'その他'


def sentiment(news):
    t = content(news).lower()
    positive = sum(w in t for w in ['利益拡大', '増益', '好調', '成長', '受注増加', 'profit rises', 'growth', 'surge'])
    negative = sum(w in t for w in ['利益減少', '減益', '不調', '減速', '受注低下', 'loss', 'decline', 'slump'])
    return 'positive' if positive > negative else 'negative' if negative > positive else 'unknown'


def stock_signature(stock):
    return [stock['symbol'], stock['market'], stock['currency'], stock['benchmark']]


def related(news, stocks):
    t = content(news).lower()
    return [s['symbol'] for s in stocks if s['status'] == 'confirmed' and (s['symbol'].lower() in t or s['name'].lower() in t or s['symbol'] in news.get('symbols', []))]


_SEMANTIC = {}

def semantic_model():
    path = os.environ.get('NI_EMBEDDING_MODEL', '')
    if not path:
        return None
    p = Path(path).resolve()
    if not p.is_dir():
        raise ValueError('ローカル埋め込みモデルのディレクトリがありません')
    if str(p) not in _SEMANTIC:
        os.environ['HF_HUB_OFFLINE'] = '1'
        os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
        os.environ['TRANSFORMERS_OFFLINE'] = '1'
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as e:
            raise ValueError('uv sync --locked --extra semantic の実行が必要です') from e
        _SEMANTIC[str(p)] = SentenceTransformer(str(p), device='cpu', local_files_only=True, trust_remote_code=False)
    return _SEMANTIC[str(p)]


def similar(db, news, asof):
    peers = [n for n in all_records(db, 'news') if n['id'] != news['id'] and ts(n['published_at']) < ts(news['published_at']) and ts(n['published_at']) <= ts(asof)]
    if not peers:
        return {'method': '未計算', 'items': []}
    texts = [content(news)] + [content(n) for n in peers]
    model = semantic_model()
    if model:
        vectors = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        scores = vectors[1:] @ vectors[0]
        method = 'ローカル多言語埋め込み・コサイン類似度'
    else:
        vectors = TfidfVectorizer(analyzer='char', ngram_range=(2, 4), max_features=12000).fit_transform(texts)
        scores = (vectors[1:] @ vectors[0].T).toarray().ravel()
        method = '文字TF-IDF（語句の近さ。意味検索モデル未導入）'
    order = np.argsort(-scores)[:8]
    return {'method': method, 'items': [{**peers[i], 'similarity': round(float(scores[i]), 4)} for i in order if scores[i] > 0]}


def dataset(db, stock, cutoff):
    rows = []
    approved = {r['news_id']: r for r in all_records(db, 'learning') if r['symbol'] == stock['symbol'] and r['quality'] >= settings(db)['quality'] and r.get('stock_signature', stock_signature(stock)) == stock_signature(stock)}
    for news in all_records(db, 'news'):
        if news['id'] not in approved:
            continue
        if stock['symbol'] not in news.get('symbols', []) or ts(news['published_at']) >= ts(cutoff):
            continue
        event = approved[news['id']].get('outcome_snapshot') or actuals(db, stock, news, cutoff)
        if all(x['status'] == '確定' and ts(x['available_at']) <= ts(cutoff) for x in event['outcomes']):
            rows.append({'news_id': news['id'], 'text': content(news), 'category': classify(news), 'published_at': news['published_at'],
                         'label_available_at': max(ts(x['available_at']) for x in event['outcomes']).isoformat(),
                         'target_at': event['schedule']['target_closes']['20'],
                         'y': [x['abnormal_return'] for x in event['outcomes']]})
    return sorted(rows, key=lambda r: (ts(r['published_at']), r['news_id']))


def metrics(y, predicted, lower=None, upper=None):
    y, predicted = np.asarray(y), np.asarray(predicted)
    err = y - predicted
    return {'count': len(y), 'mae': float(np.mean(np.abs(err))), 'mse': float(np.mean(err**2)),
            'rmse': float(np.sqrt(np.mean(err**2))), 'direction_accuracy': float(np.mean(np.sign(y) == np.sign(predicted))),
            'coverage': float(np.mean((y >= lower) & (y <= upper))) if lower is not None else None}


def vectorizer(artifact):
    v = TfidfVectorizer(analyzer='char', ngram_range=(2, 4), vocabulary=artifact['vocabulary'])
    # Fit only to initialize internal transformer, then restore the training-only IDF.
    v.fit(['初期化 dummy'])
    v.idf_ = np.asarray(artifact['idf'])
    return v


def predict_artifact(artifact, texts):
    x = vectorizer(artifact).transform(texts)
    return np.asarray(x @ np.asarray(artifact['coef']).T) + np.asarray(artifact['intercept'])


def train(db, stock, cutoff):
    cfg = settings(db)
    rows = dataset(db, stock, cutoff)
    if len(rows) < cfg['minimum']:
        raise ValueError(f"データ不足: 完了事例{len(rows)}件 / 最低{cfg['minimum']}件")
    # Last 20% is the untouched test block. Purge overlapping label windows.
    split = int(len(rows) * .8)
    test = rows[split:]
    boundary = min(ts(r['published_at']) for r in test)
    train_rows = [r for r in rows[:split] if max(ts(r['label_available_at']), ts(r['target_at'])) < boundary]
    # Reserve tail of training for interval calibration; never calibrate on test outcomes.
    cal_start = max(1, int(len(train_rows) * .8))
    calibration = train_rows[cal_start:]
    if not calibration:
        raise ValueError('時間分離後の区間校正データが不足しています')
    cal_boundary = min(ts(r['published_at']) for r in calibration)
    fitting = [r for r in train_rows[:cal_start] if max(ts(r['label_available_at']), ts(r['target_at'])) < cal_boundary]
    if len(fitting) < 10 or len(calibration) < 3 or len(test) < 5:
        raise ValueError('時間分離・20営業日のパージ後のデータ不足。より長期間の事例が必要です')
    v = TfidfVectorizer(analyzer='char', ngram_range=(2, 4), max_features=6000)
    x = v.fit_transform([r['text'] for r in fitting]); y = np.array([r['y'] for r in fitting])
    ridge = Ridge(alpha=2.0, solver='lsqr').fit(x, y)
    ycal = np.array([r['y'] for r in calibration]); ytest = np.array([r['y'] for r in test])
    errors = np.abs(ycal - ridge.predict(v.transform([r['text'] for r in calibration])))
    # Finite-sample split-conformal radius. Coverage is marginal, not a confidence score.
    level = min(1., np.ceil((len(calibration)+1)*.9)/len(calibration))
    radius = np.quantile(errors, level, axis=0, method='higher')
    proposed = ridge.predict(v.transform([r['text'] for r in test]))
    mean = np.tile(y.mean(axis=0), (len(test), 1))
    testx = v.transform([r['text'] for r in test]); sims = (testx @ x.T).toarray()
    nearest = y[np.argmax(sims, axis=1)]
    active_id = get(db, 'active', stock['symbol'])
    active = get(db, 'models', active_id) if active_id else None
    if active and ts(active['data_end']) >= boundary:
        raise ValueError('既存モデルの学習範囲と評価期間が重複します。新しい未使用の評価期間が必要です')
    reference = predict_artifact(active['artifact'], [r['text'] for r in test]) if active else mean
    report = {'candidate': metrics(ytest, proposed, proposed-radius, proposed+radius), 'past_mean': metrics(ytest, mean),
              'nearest_news': metrics(ytest, nearest), 'previous': metrics(ytest, reference),
              'per_horizon': {str(h): metrics(ytest[:, i], proposed[:, i], proposed[:, i]-radius[i], proposed[:, i]+radius[i]) for i,h in enumerate(HORIZONS)}}
    baseline_mae = report['previous']['mae']
    eligible = report['candidate']['mae'] < baseline_mae * (1 - cfg['improvement'])
    id = 'local-' + uid()[:12]
    artifact = {'vocabulary': {k: int(n) for k,n in v.vocabulary_.items()}, 'idf': v.idf_.tolist(), 'coef': ridge.coef_.tolist(), 'intercept': ridge.intercept_.tolist(), 'radius': radius.tolist()}
    categories = {c: sum(r['category']==c for r in fitting) for c in {r['category'] for r in fitting}}
    model = {'id': id, 'symbol': stock['symbol'], 'created_at': cutoff, 'status': 'candidate' if eligible else 'rejected',
             'eligible': eligible, 'stock_signature': stock_signature(stock), 'report': report, 'artifact': artifact, 'category_counts': categories,
             'data_start': fitting[0]['published_at'], 'data_end': max(max(ts(r['label_available_at']), ts(r['target_at'])) for r in rows).isoformat(),
             'training_ids': [r['news_id'] for r in fitting], 'calibration_ids': [r['news_id'] for r in calibration],
             'test_ids': [r['news_id'] for r in test], 'test_start': boundary.isoformat(), 'reference_model': active_id,
             'counts': {'fitting': len(fitting), 'calibration': len(calibration), 'test': len(test), 'purged': len(rows)-len(fitting)-len(calibration)-len(test)}}
    put(db, 'models', id, model)
    return model


def analyze(db, news, stock, cutoff):
    category = classify(news)
    aid = get(db, 'active', stock['symbol'])
    model = get(db, 'models', aid) if aid else None
    reason = None
    if not model:
        reason = '学習・採用済みモデルがありません'
    elif model.get('stock_signature') != stock_signature(stock):
        reason = '市場・通貨・ベンチマークが学習時と異なります。再学習が必要です'
    elif ts(model['data_end']) >= ts(news['published_at']):
        reason = 'モデルの学習期間以降のニュースを選択してください（未来情報の混入防止）'
    elif model['category_counts'].get(category, 0) < settings(db)['category_minimum']:
        reason = 'このカテゴリーの学習事例が不足しています'
    if ts(news['published_at']) > ts(cutoff):
        reason = '未来の公表日時のニュースは分析できません'
    sched = actuals(db, stock, news, cutoff)['schedule']
    values = predict_artifact(model['artifact'], [content(news)])[0] if not reason else [None]*6
    forecasts=[]
    for i,h in enumerate(HORIZONS):
        elapsed = ts(sched['target_closes'][str(h)]) <= ts(cutoff)
        value = float(values[i]) if values[i] is not None and not elapsed else None
        radius = model['artifact']['radius'][i] if value is not None else None
        forecasts.append({'horizon': h, 'value': value, 'lower': value-radius if radius is not None else None,
                          'upper': value+radius if radius is not None else None, 'status': '期間経過（予測不可）' if elapsed else reason or '予測可能'})
    return {'category': category, 'sentiment': sentiment(news), 'model_version': aid, 'data_range': [model['data_start'], model['data_end']] if model else None,
            'reference_count': model['category_counts'].get(category, 0) if model else 0, 'forecasts': forecasts,
            'reason': reason, 'schedule': sched, 'similar': similar(db, news, cutoff),
            'explanation': 'CPU上の文字TF-IDF＋Ridge回帰。銘柄別に時間分離して学習。区間は校正用データから推定した90%周辺予測区間で、個別の確信度ではありません。'}
