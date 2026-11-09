"""CPU-only local inference/training. This module performs no HTTP requests.
Artifacts are JSON coefficients/vocabulary, never externally supplied pickle files.
"""
import os
import re
import hashlib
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


def feature_time(news):
    """Earliest evidenced time this exact text could have been used, never its headline date alone."""
    value = news.get('feature_at') or news.get('observed_at') or news.get('created_at')
    return max(ts(news['published_at']), ts(value)) if value else None


def article_identity(news):
    # Older migrated articles used raw URLs while new records use hashed IDs.
    # Canonicalizing URL identity here keeps revisions together across that upgrade.
    if news.get('url'):
        return hashlib.sha256(news['url'].split('#')[0].encode()).hexdigest()
    return news.get('article_id') or news['id']


def related(news, stocks):
    t = content(news).lower()
    def matches(stock):
        symbol = re.escape(stock['symbol'].lower())
        # A one-letter US ticker must not match an arbitrary substring of an English word.
        ticker = re.search(r'(?<![a-z0-9])' + symbol + r'(?![a-z0-9])', t)
        return ticker or stock['name'].lower() in t or stock['symbol'] in news.get('symbols', [])
    return [s['symbol'] for s in stocks if s['status'] == 'confirmed' and matches(s)]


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
    peers = [n for n in all_records(db, 'news') if n['id'] != news['id'] and ts(n['published_at']) < ts(news['published_at']) and feature_time(n) is not None and feature_time(n) <= ts(asof)]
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
    representatives = {}
    approved = {r['news_id']: r for r in all_records(db, 'learning') if r['symbol'] == stock['symbol'] and r['quality'] >= settings(db)['quality'] and r.get('stock_signature', stock_signature(stock)) == stock_signature(stock)}
    for news in all_records(db, 'news'):
        if news['id'] not in approved:
            continue
        available = feature_time(news)
        if stock['symbol'] not in news.get('symbols', []) or available is None or available >= ts(cutoff):
            continue
        event = approved[news['id']].get('outcome_snapshot') or actuals(db, stock, news, cutoff)
        if available >= ts(event['schedule']['target_closes']['1']):
            continue
        if all(x['status'] == '確定' and ts(x['available_at']) <= ts(cutoff) for x in event['outcomes']):
            article_id = article_identity(news)
            row = {'news_id': news['id'], 'article_id': article_id, 'text': content(news), 'category': classify(news), 'published_at': news['published_at'], 'feature_at': available.isoformat(),
                         'label_available_at': max(ts(x['available_at']) for x in event['outcomes']).isoformat(),
                         'target_at': event['schedule']['target_closes']['20'],
                         'y': [x['abnormal_return'] for x in event['outcomes']]}
            previous = representatives.get(article_id)
            if previous is None or (ts(row['feature_at']), row['news_id']) > (ts(previous['feature_at']), previous['news_id']):
                representatives[article_id] = row
    return sorted(representatives.values(), key=lambda r: (ts(r['feature_at']), r['news_id']))


def metrics(y, predicted, lower=None, upper=None):
    y, predicted = np.asarray(y), np.asarray(predicted)
    err = y - predicted
    return {'count': len(y), 'observations': int(y.size), 'mae': float(np.mean(np.abs(err))), 'mse': float(np.mean(err**2)),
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


def fit_regression(rows):
    v = TfidfVectorizer(analyzer='char', ngram_range=(2, 4), max_features=6000)
    x = v.fit_transform([r['text'] for r in rows])
    y = np.asarray([r['y'] for r in rows])
    ridge = Ridge(alpha=2.0, solver='lsqr').fit(x, y)
    return v, x, y, ridge


def label_end(row):
    return max(ts(row['label_available_at']), ts(row['target_at']))


def walk_forward(rows):
    """Fixed-model diagnostics on development data only; never used to tune against the holdout."""
    folds = []
    for start, end in [(0.4, 0.6), (0.6, 0.8), (0.8, 1.0)]:
        test = rows[int(len(rows)*start):int(len(rows)*end)]
        if len(test) < 3:
            continue
        boundary = ts(test[0]['feature_at'])
        fitting = [r for r in rows[:int(len(rows)*start)] if label_end(r) < boundary]
        if len(fitting) < 10:
            continue
        v, _, y, model = fit_regression(fitting)
        actual = np.asarray([r['y'] for r in test])
        predicted = model.predict(v.transform([r['text'] for r in test]))
        mean = np.tile(y.mean(axis=0), (len(test), 1))
        folds.append({'train_count': len(fitting), 'test_count': len(test),
                      'train_ids': [r['news_id'] for r in fitting], 'test_ids': [r['news_id'] for r in test],
                      'train_label_end': max(label_end(r) for r in fitting).isoformat(),
                      'test_start': boundary.isoformat(), 'test_end': max(label_end(r) for r in test).isoformat(),
                      'candidate': metrics(actual, predicted), 'past_mean': metrics(actual, mean)})
    return {'folds': folds, 'status': '診断済み' if len(folds) >= 2 else '複数期間の診断データ不足',
            'purpose': '開発期間の固定モデル診断。最終的な実市場性能の証明ではありません。'}


def check_unused_evaluation(db, stock, test):
    start = min(ts(r['feature_at']) for r in test)
    end = max(label_end(r) for r in test)
    ids = {r['news_id'] for r in test}
    article_ids = {r.get('article_id', r['news_id']) for r in test}
    known_articles = {n['id']: article_identity(n) for n in all_records(db, 'news')}
    usages = all_records(db, 'evaluation_usage')
    # Older installed versions have models but no evaluation ledger; their inspected
    # test blocks must not become 'untouched' merely because the app was upgraded.
    for model in all_records(db, 'models'):
        if not model.get('evaluation_usage_id') and model.get('test_start') and model.get('data_end'):
            usages.append({'symbol': model['symbol'], 'start': model['test_start'],
                           'end': model['data_end'], 'news_ids': model.get('test_ids', []), 'article_ids': model.get('test_article_ids', [])})
    for usage in usages:
        if usage['symbol'] != stock['symbol']:
            continue
        overlap = start <= ts(usage['end']) and end >= ts(usage['start'])
        used_articles = set(usage.get('article_ids', [])) | {known_articles.get(n, n) for n in usage['news_ids']}
        if overlap or ids.intersection(usage['news_ids']) or article_ids.intersection(used_articles):
            raise ValueError('評価期間は過去の候補評価で使用済みです。不採用候補も含め、新しい未使用の期間が必要です')
    return start, end


def train(db, stock, cutoff):
    cfg = settings(db)
    rows = dataset(db, stock, cutoff)
    if len(rows) < cfg['minimum']:
        raise ValueError(f"データ不足: 時点証拠と全期間実績を満たす完了事例{len(rows)}件 / 最低{cfg['minimum']}件（結果確定後に初取得した記事は除外）")
    # Last 20% is the untouched test block. Purge overlapping label windows.
    split = int(len(rows) * .8)
    test = rows[split:]
    boundary = min(ts(r['feature_at']) for r in test)
    train_rows = [r for r in rows[:split] if max(ts(r['label_available_at']), ts(r['target_at'])) < boundary]
    # Reserve tail of training for interval calibration; never calibrate on test outcomes.
    cal_start = max(1, int(len(train_rows) * .8))
    calibration = train_rows[cal_start:]
    if not calibration:
        raise ValueError('時間分離後の区間校正データが不足しています')
    cal_boundary = min(ts(r['feature_at']) for r in calibration)
    fitting = [r for r in train_rows[:cal_start] if max(ts(r['label_available_at']), ts(r['target_at'])) < cal_boundary]
    if len(fitting) < 10 or len(calibration) < 3 or len(test) < 5:
        raise ValueError('時間分離・20営業日のパージ後のデータ不足。より長期間の事例が必要です')
    evaluation_start, evaluation_end = check_unused_evaluation(db, stock, test)
    diagnostics = walk_forward(train_rows)
    v, x, y, ridge = fit_regression(fitting)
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
    report['per_category'] = {}
    for category in sorted({r['category'] for r in test}):
        indexes = [i for i, r in enumerate(test) if r['category'] == category]
        report['per_category'][category] = metrics(ytest[indexes], proposed[indexes], proposed[indexes]-radius, proposed[indexes]+radius)
    report['walk_forward'] = diagnostics
    baseline_mae = min(report['previous']['mae'], report['past_mean']['mae'])
    eligible = bool(len(diagnostics['folds']) >= 2 and np.all(np.isfinite(proposed)) and report['candidate']['mae'] < baseline_mae * (1 - cfg['improvement']))
    report['adoption_rule'] = {'minimum_improvement': cfg['improvement'], 'baseline': '旧モデルおよび過去平均の両方', 'minimum_diagnostic_folds': 2, 'passed': eligible}
    report['protocol'] = {'time_axis': 'feature_at', 'purged': True, 'evaluation_reuse_allowed': False,
                          'final_holdout_claim': False, 'note': '候補採用判定用の未使用期間。独立した最終検証の完了は主張しません。'}
    id = 'local-' + uid()[:12]
    artifact = {'vocabulary': {k: int(n) for k,n in v.vocabulary_.items()}, 'idf': v.idf_.tolist(), 'coef': ridge.coef_.tolist(), 'intercept': ridge.intercept_.tolist(), 'radius': radius.tolist()}
    categories = {c: sum(r['category']==c for r in fitting) for c in {r['category'] for r in fitting}}
    model = {'id': id, 'symbol': stock['symbol'], 'created_at': cutoff, 'status': 'candidate' if eligible else 'rejected',
             'eligible': eligible, 'stock_signature': stock_signature(stock), 'report': report, 'artifact': artifact, 'category_counts': categories,
             'data_start': fitting[0]['feature_at'], 'data_end': max(max(ts(r['label_available_at']), ts(r['target_at'])) for r in rows).isoformat(),
             'training_ids': [r['news_id'] for r in fitting], 'calibration_ids': [r['news_id'] for r in calibration],
             'test_ids': [r['news_id'] for r in test], 'test_article_ids': [r.get('article_id', r['news_id']) for r in test], 'test_start': boundary.isoformat(), 'reference_model': active_id,
             'counts': {'fitting': len(fitting), 'calibration': len(calibration), 'test': len(test), 'purged': len(rows)-len(fitting)-len(calibration)-len(test)}}
    usage_id = uid()
    put(db, 'evaluation_usage', usage_id, {'id': usage_id, 'symbol': stock['symbol'], 'model_id': id,
        'start': evaluation_start.isoformat(), 'end': evaluation_end.isoformat(),
        'news_ids': [r['news_id'] for r in test], 'article_ids': [r.get('article_id', r['news_id']) for r in test], 'evaluated_at': cutoff, 'status': model['status']})
    model['evaluation_usage_id'] = usage_id
    put(db, 'models', id, model)
    return model


def analyze(db, news, stock, cutoff):
    category = classify(news)
    aid = get(db, 'active', stock['symbol'])
    model = get(db, 'models', aid) if aid else None
    available = feature_time(news)
    reason = None
    if not model:
        reason = '学習・採用済みモデルがありません'
    elif model.get('stock_signature') != stock_signature(stock):
        reason = '市場・通貨・ベンチマークが学習時と異なります。再学習が必要です'
    elif available is not None and ts(model['data_end']) >= available:
        reason = 'モデルの学習期間以降のニュースを選択してください（未来情報の混入防止）'
    elif model['category_counts'].get(category, 0) < settings(db)['category_minimum']:
        reason = 'このカテゴリーの学習事例が不足しています'
    if available is None or available > ts(cutoff):
        reason = 'この記事本文の利用可能時刻を確認できません'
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
