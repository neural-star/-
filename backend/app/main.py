import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
import numpy as np
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .db import connect, all_records, get, put, uid, now, dumps, settings, notify
from .schemas import NewsIn, StockIn, PriceIn, AnalyzeIn, SettingsIn, URLIn
from .market import actuals, ts, calendar, HORIZONS
from . import ml, providers

app = FastAPI(title='NEWS INTELLIGENCE', version='1.0.0')


@app.middleware('http')
async def local_guard(request: Request, call_next):
    host = request.url.hostname
    if host not in ('127.0.0.1', 'localhost', 'testserver', '::1'):
        return JSONResponse({'detail': 'ローカルアクセス専用です'}, status_code=403)
    origin = request.headers.get('origin')
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        if (origin and urlsplit(origin).netloc != request.headers.get('host')) or request.headers.get('sec-fetch-site') == 'cross-site':
            return JSONResponse({'detail': '同一オリジンからの操作のみ許可されています'}, status_code=403)
        if request.headers.get('content-type', '').split(';')[0] != 'application/json':
            return JSONResponse({'detail': 'application/jsonが必要です'}, status_code=415)
        if int(request.headers.get('content-length', '0')) > 12_000_000:
            return JSONResponse({'detail': '入力サイズ上限12MB'}, status_code=413)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
    return response


@app.exception_handler(ValueError)
async def value_error(request, error):
    return JSONResponse({'detail': str(error)}, status_code=400)


def workspace(value):
    if value not in ('real', 'demo'):
        raise HTTPException(400, 'モードはrealまたはdemoです')
    return value


def required(db, kind, id):
    item = get(db, kind, id)
    if item is None:
        raise HTTPException(404, '対象が見つかりません')
    return item


def confirmed(db, symbol):
    stock = required(db, 'stocks', symbol)
    if stock['status'] != 'confirmed':
        raise ValueError('SBI証券の取扱確認が必要です')
    return stock


def add_news(db, n):
    data = n.model_dump(mode='json') if isinstance(n, NewsIn) else NewsIn.model_validate(n).model_dump(mode='json')
    # Identical imported articles are idempotent; editing the body creates a new record.
    fingerprint = hashlib.sha256(dumps([data['url'],data['title'],data['published_at'],data['body']]).encode()).hexdigest()
    existing = get(db,'news',fingerprint)
    if existing:
        return existing
    data['published_at']=ts(data['published_at']).isoformat()
    if data['occurred_at']:
        data['occurred_at']=ts(data['occurred_at']).isoformat()
    data.update(id=fingerprint, created_at=now())
    put(db,'news',fingerprint,data)
    watched = all_records(db,'watch')
    if any(w['kind']=='stock' and w['target'] in data['symbols'] for w in watched):
        notify(db,'ウォッチ銘柄の新着ニュース: '+data['title'],'news/'+fingerprint)
    return data


def model_public(model):
    return {k:v for k,v in model.items() if k!='artifact'}


@app.get('/api/health')
def health():
    return {'status':'ok', 'time':now()}


@app.get('/api/state')
def state(x_workspace: str = Header('real')):
    mode=workspace(x_workspace)
    with connect(mode) as db:
        if mode=='demo':
            from .demo import seed
            seed(db)
        news=sorted(all_records(db,'news'),key=lambda n:ts(n['published_at']),reverse=True)
        stocks=all_records(db,'stocks')
        models=all_records(db,'models')
        return {'mode':mode,'news':news,'stocks':stocks,'watch':all_records(db,'watch'),
                'notifications':all_records(db,'notifications')[-50:][::-1], 'settings':settings(db),
                'models':[model_public(m) for m in models], 'active':{s['symbol']:get(db,'active',s['symbol']) for s in stocks},
                'learning':all_records(db,'learning'), 'training_runs':all_records(db,'runs'),
                'price_count':db.execute('SELECT count(*) FROM prices').fetchone()[0],
                'providers':{'groq':bool(os.environ.get('GROQ_API_KEY')),'prices':bool(os.environ.get('ALPHAVANTAGE_API_KEY')),
                             'semantic_configured':bool(os.environ.get('NI_EMBEDDING_MODEL')),
                             'feeds':list(providers.FEEDS)}, 'asof':now()}


@app.post('/api/news')
def create_news(item: NewsIn, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        return add_news(db,item)


@app.post('/api/news/import')
def import_news(items: list[NewsIn], x_workspace: str = Header('real')):
    if len(items)>1000:
        raise ValueError('一度に1000件までです')
    with connect(workspace(x_workspace)) as db:
        return {'items':[add_news(db,n) for n in items]}


@app.post('/api/article')
def article(item: URLIn):
    try:
        return providers.article(item.url)
    except ValueError:
        raise
    except Exception:
        raise HTTPException(502,'記事取得に失敗しました。接続・配信元の取得条件を確認し、本文を直接入力してください。')


@app.post('/api/sync/{provider}')
def sync(provider: str, x_workspace: str = Header('real')):
    if workspace(x_workspace)=='demo':
        raise ValueError('デモに外部の実データは取り込みません')
    if provider not in providers.FEEDS:
        raise HTTPException(404,'未対応の配信元')
    try:
        items=providers.rss(provider)
        with connect('real') as db:
            for n in items:
                n['category']=ml.classify(n)
                n['symbols']=ml.related(n,all_records(db,'stocks'))
                add_news(db,n)
        return {'count':len(items)}
    except Exception:
        raise HTTPException(502,'ニュース取得に失敗しました。ネットワーク許可・配信元の提供状況を確認してください。')


@app.get('/api/news/{id}')
def news_detail(id: str, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        n=required(db,'news',id)
        return {**n,'groq':get(db,'groq',id),'groq_error':get(db,'groq_error',id),'related':ml.related(n,all_records(db,'stocks'))}


@app.post('/api/news/{id}/groq')
def groq_analysis(id: str, x_workspace: str = Header('real')):
    if workspace(x_workspace)=='demo':
        raise ValueError('デモモードでは外部AIに送信しません')
    with connect('real') as db:
        n=required(db,'news',id)
        cache=get(db,'groq',id)
        if cache:
            return cache
        stocks=[s for s in all_records(db,'stocks') if s['status']=='confirmed']
        try:
            result=providers.groq(n,stocks)
            put(db,'groq',id,result); put(db,'groq_error',id,None)
            return result
        except Exception as e:
            error=str(e) if isinstance(e,ValueError) else 'Groq接続失敗。APIキー、モデル名、利用枠とネットワークを確認してください。'
            put(db,'groq_error',id,{'message':error,'at':now()})
            # Persist error before returning, without exposing request headers or URLs.
            return JSONResponse({'detail':error},status_code=502)


@app.post('/api/stocks/import')
def import_stocks(items: list[StockIn], x_workspace: str = Header('real')):
    if not 1<=len(items)<=10000:
        raise ValueError('銘柄は1〜10000件です')
    with connect(workspace(x_workspace)) as db:
        for s in items:
            put(db,'stocks',s.symbol,s.model_dump(mode='json'))
        return {'count':len(items)}


@app.get('/api/stocks/{symbol}')
def stock_detail(symbol: str, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        s=required(db,'stocks',symbol)
        prices=[dict(r) for r in db.execute('SELECT * FROM prices WHERE symbol=? AND available_at<=? ORDER BY session DESC LIMIT 120',(symbol,now()))][::-1]
        return {**s,'prices':prices,'news':[n for n in all_records(db,'news') if symbol in n['symbols']]}


def add_prices(db, items):
    cutoff=ts(now())
    for p in items:
        if ts(p.available_at)>cutoff:
            raise ValueError('未来の利用可能時刻の価格は取り込めません')
        if p.session>cutoff.date():
            raise ValueError('未来の価格は取り込めません')
        # Enforce calendar and close-time availability, including benchmark series.
        stocks=[s for s in all_records(db,'stocks') if p.symbol in (s['symbol'],s['benchmark'])]
        if not stocks:
            raise ValueError('先に銘柄とベンチマークの対応を登録してください')
        markets={s['market'] for s in stocks}
        if len(markets)!=1:
            raise ValueError('ベンチマークは市場ごとに別の識別子を使用してください')
        cal=calendar(next(iter(markets)),p.session.year)
        day=p.session.isoformat()
        if not cal.is_session(day) or ts(p.available_at)<cal.session_close(day):
            raise ValueError('休場日または終値確定前の価格利用可能時刻です')
        db.execute('''INSERT INTO prices VALUES(?,?,?,?,?,?,?) ON CONFLICT(symbol,session) DO UPDATE SET
                   close=excluded.close,volume=excluded.volume,adjusted=excluded.adjusted,source=excluded.source,available_at=excluded.available_at''',
                   (p.symbol,day,p.close,p.volume,int(p.adjusted),p.source,ts(p.available_at).isoformat()))


@app.post('/api/prices/import')
def import_prices(items: list[PriceIn], x_workspace: str = Header('real')):
    if not 1<=len(items)<=20000:
        raise ValueError('価格は1〜20000件です')
    with connect(workspace(x_workspace)) as db:
        add_prices(db,items)
        return {'count':len(items)}


@app.post('/api/stocks/{symbol}/prices')
def fetch_prices(symbol: str, x_workspace: str = Header('real')):
    if workspace(x_workspace)=='demo':
        raise ValueError('デモに実データは取り込みません')
    with connect('real') as db:
        confirmed(db,symbol)
        try:
            prices=[PriceIn.model_validate(p) for p in providers.alpha_prices(symbol)]
            add_prices(db,prices)
            return {'count':len(prices),'note':'未調整価格のため学習・異常リターン計算には使用しません'}
        except ValueError:
            raise
        except Exception:
            raise HTTPException(502,'株価取得失敗。提供状況・APIキー・ネットワークを確認してください。')


@app.post('/api/local/analyze')
def analyze(item: AnalyzeIn, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        n=required(db,'news',item.news_id)
        symbol=item.symbol
        if not symbol:
            candidates=ml.related(n,all_records(db,'stocks'))
            if len(candidates)!=1:
                raise ValueError('関連銘柄を一意に推定できません。取扱確認済みの銘柄を選択してください。候補: '+', '.join(candidates))
            symbol=candidates[0]
        return {**ml.analyze(db,n,confirmed(db,symbol),now()),'symbol':symbol}


@app.get('/api/history/{news_id}/{symbol}')
def history(news_id: str, symbol: str, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        n=required(db,'news',news_id); s=confirmed(db,symbol)
        sims=ml.similar(db,n,now())
        return {**sims,'current':actuals(db,s,n,now()),'items':[{**c,'event':actuals(db,s,c,now())} for c in sims['items'] if symbol in c['symbols']]}


@app.post('/api/predictions')
def save_prediction(item: AnalyzeIn, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        db.execute('BEGIN IMMEDIATE')
        n=required(db,'news',item.news_id); s=confirmed(db,item.symbol)
        created=now(); result=ml.analyze(db,n,s,created)
        if not any(f['value'] is not None for f in result['forecasts']):
            raise ValueError('保存できる予測がありません。データ不足・期間経過・未採用モデルを確認してください。')
        id=uid(); prediction={'id':id,'news':n,'stock':s,'created_at':created,**result}
        db.execute('INSERT INTO predictions VALUES(?,?)',(id,dumps(prediction)))
        return prediction


def comparison(db):
    result=[]
    for row in db.execute('SELECT data FROM predictions ORDER BY rowid DESC'):
        p=json.loads(row[0]); event=actuals(db,p['stock'],p['news'],now())
        frozen=get(db,'outcomes',p['id'],{})
        for f,outcome in zip(p['forecasts'],event['outcomes']):
            key=str(f['horizon'])
            if f['value'] is not None and outcome['status']=='確定' and key not in frozen:
                frozen[key]=outcome
                put(db,'outcomes',p['id'],frozen)
                watched=all_records(db,'watch')
                if any(w['target'] in (p['news']['id'],p['stock']['symbol']) for w in watched):
                    notify(db,f"{p['stock']['symbol']} {key}営業日の実績が確定しました",'compare')
        entries=[]
        for f,outcome in zip(p['forecasts'],event['outcomes']):
            o=frozen.get(str(f['horizon']),outcome)
            actual=o['abnormal_return']; value=f['value']
            entries.append({**f,**o,'status':f['status'] if value is None else o['status'],
                            'error':value-actual if value is not None and actual is not None else None,
                            'direction_match':bool(np.sign(value)==np.sign(actual)) if value is not None and actual is not None else None,
                            'in_interval':bool(f['lower']<=actual<=f['upper']) if value is not None and actual is not None else None})
        result.append({**p,'comparison':entries})
    return result


@app.get('/api/predictions')
def predictions(x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        items=comparison(db)
        pairs=[c for p in items for c in p['comparison'] if c['error'] is not None]
        report=ml.metrics([c['abnormal_return'] for c in pairs],[c['value'] for c in pairs],
                          [c['lower'] for c in pairs],[c['upper'] for c in pairs]) if pairs else None
        return {'items':items,'metrics':report,'unit':'news × symbol × horizon（期間間は独立ではありません）'}


class LearnIn(AnalyzeIn):
    quality: float = Field(ge=0.8,le=1)


@app.post('/api/learning')
def approve_learning(item: LearnIn, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        n=required(db,'news',item.news_id); s=confirmed(db,item.symbol)
        event=actuals(db,s,n,now())
        if not all(o['status']=='確定' for o in event['outcomes']):
            raise ValueError('全期間の調整済み価格とベンチマークが確定するまで学習候補に登録できません')
        id=item.news_id+':'+item.symbol
        put(db,'learning',id,{'id':id,**item.model_dump(),'approved_at':now(),'outcome_snapshot':event,'stock_signature':ml.stock_signature(s)})
        return {'status':'品質確認済み学習候補に登録','count':len(all_records(db,'learning'))}


@app.post('/api/models/train/{symbol}')
def train(symbol: str, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        db.execute('BEGIN IMMEDIATE')
        s=confirmed(db,symbol); stamp=now(); id=uid()
        models=[m for m in all_records(db,'models') if m['symbol']==symbol]
        if models and (ts(stamp)-ts(models[-1]['created_at'])).total_seconds()<settings(db)['interval_days']*86400:
            raise ValueError('設定されたモデル更新間隔を経過していません')
        try:
            model=ml.train(db,s,stamp)
            put(db,'runs',id,{'id':id,'at':stamp,'symbol':symbol,'status':model['status'],'model_id':model['id']})
            return model_public(model)
        except Exception as e:
            message=str(e) if isinstance(e,ValueError) else '学習処理に失敗しました。入力データを確認してください。'
            put(db,'runs',id,{'id':id,'at':stamp,'symbol':symbol,'status':'failed','error':message})
            return JSONResponse({'detail':message},status_code=400)


@app.post('/api/models/{id}/activate')
def activate(id: str, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        m=required(db,'models',id); confirmed(db,m['symbol'])
        if not m['eligible'] or get(db,'active',m['symbol'])!=m['reference_model']:
            raise ValueError('改善条件を満たしていないか、比較対象のモデルが変更されています')
        m['status']='adopted'; put(db,'models',id,m); put(db,'active',m['symbol'],id)
        put(db,'audit',uid(),{'action':'activate','model':id,'at':now()})
        return {'active':id}


@app.post('/api/models/{id}/rollback')
def rollback(id: str, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        m=required(db,'models',id); confirmed(db,m['symbol'])
        if m['status']!='adopted':
            raise ValueError('過去に採用済みのモデルのみ復元できます')
        put(db,'active',m['symbol'],id); put(db,'audit',uid(),{'action':'rollback','model':id,'at':now()})
        return {'active':id}


@app.get('/api/timeline')
def timeline(symbol: str, category: str='', direction: str='all', x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        s=confirmed(db,symbol); data=[]
        for n in all_records(db,'news'):
            if symbol not in n['symbols'] or (category and ml.classify(n)!=category):
                continue
            g=actuals(db,s,n,now())
            # News polarity uses a local, explicit lexical rule, not realized returns.
            if direction in ('positive','negative') and ml.sentiment(n)!=direction: continue
            data.append(g)
        stats=[]
        for i,h in enumerate(HORIZONS):
            vals=[g['outcomes'][i]['abnormal_return'] for g in data if g['outcomes'][i]['abnormal_return'] is not None]
            stats.append({'horizon':h,'count':len(vals),'mean':float(np.mean(vals)) if vals else None,
                          'median':float(np.median(vals)) if vals else None,'std':float(np.std(vals)) if vals else None,
                          'p10':float(np.quantile(vals,.1)) if vals else None,'p90':float(np.quantile(vals,.9)) if vals else None})
        return {'items':stats,'note':'方向はニュース内の語句によるローカル仮分類です。文脈判定に限界があり、実際のリターンの正負・因果効果・将来予測とは異なります。'}


class WatchIn(BaseModel):
    kind: str = Field(pattern='^(news|stock)$')
    target: str


@app.post('/api/watch')
def watch(item: WatchIn, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        required(db,'news' if item.kind=='news' else 'stocks',item.target)
        id=item.kind+':'+item.target
        if get(db,'watch',id):
            db.execute('DELETE FROM records WHERE kind=? AND id=?',('watch',id))
        else:
            put(db,'watch',id,{'id':id,**item.model_dump(),'created_at':now()})
        return {'ok':True}


@app.post('/api/notifications/read')
def read_notifications(x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        for n in all_records(db,'notifications'):
            n['read']=True; put(db,'notifications',n['id'],n)
    return {'ok':True}


@app.post('/api/settings')
def save_settings(item: SettingsIn, x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        put(db,'settings','main',item.model_dump())
    return item


@app.get('/api/export')
def export(x_workspace: str = Header('real')):
    with connect(workspace(x_workspace)) as db:
        return {'mode':x_workspace,'news':all_records(db,'news'),'stocks':all_records(db,'stocks'),
                'predictions':[json.loads(r[0]) for r in db.execute('SELECT data FROM predictions')],
                'models':[model_public(m) for m in all_records(db,'models')],'learning':all_records(db,'learning'),
                'prices':[dict(r) for r in db.execute('SELECT * FROM prices')],'audit':all_records(db,'audit')}


DIST=Path(__file__).resolve().parents[2]/'frontend'/'dist'
if DIST.exists():
    app.mount('/assets',StaticFiles(directory=DIST/'assets'),name='assets')
    @app.get('/{path:path}')
    def frontend(path: str):
        if path.startswith('api/'):
            raise HTTPException(404,'APIが見つかりません')
        return FileResponse(DIST/'index.html')
