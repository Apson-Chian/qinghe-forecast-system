"""应用服务：质控、不可变快照、预报、复算、签发和发布的业务边界。"""
import hashlib
import io
import pandas as pd
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo
import httpx
import numpy as np
from ..core import datapack
from ..core.config import get_settings
from ..core.storage import Storage
from . import metrics,model_client,qc,scheme_validation,qc_notifications


def _sha256(payload):
    return hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()).hexdigest()


def ingest_events(storage,events,actor):
    events=get_settings()['data']['events'] if events is None else events
    if not events:raise ValueError('场次列表不能为空')
    checked=[]
    for ev in dict.fromkeys(events):
        raw=datapack.event_path(ev).read_bytes()
        frame=pd.read_csv(io.BytesIO(raw),encoding='utf-8-sig')
        rows,issues=qc.inspect_event(ev,frame)
        checked.append((ev,raw,rows,issues))
    with storage.atomic():
        for ev,raw,rows,issues in checked:
            storage.upsert_event(ev,len(rows));storage.insert_observations(rows);storage.insert_qc_issues(issues)
            storage.record_ingest(ev,raw.decode('utf-8-sig'),hashlib.sha256(raw).hexdigest(),rows)
            storage.append_audit(actor,'ingest',ev,{'rows':len(rows),'issues':len(issues)})
    return {'ingested':len(checked),'issues':[i for _,_,_,issues in checked for i in issues]}


def active_scheme(storage):
    return next((s for s in storage.list_schemes() if s['status']=='active'),None)


def activate_scheme(storage, scheme_id, actor):
    scheme = storage.get_scheme(scheme_id)
    if not scheme:raise LookupError('方案不存在')
    if scheme['status']=='archived':raise ValueError('已归档方案不可激活；请创建新版本')
    try:
        result = scheme_validation.regress(json.loads(scheme['params']))
    except (ValueError, model_client.ModelServiceError) as error:
        storage.append_audit(actor, 'scheme.regression.failed', f'scheme#{scheme_id}', {'error':str(error)})
        raise
    with storage.atomic():
        current = storage.get_scheme(scheme_id)
        if current['params'] != scheme['params']:
            raise ValueError('回归期间方案已变化，请重新验证')
        storage.append_audit(actor, 'scheme.regression', f'scheme#{scheme_id}', result)
        return storage.activate_scheme(scheme_id, actor)


def _inputs(storage,event_id,scheme_id):
    with storage.atomic():return _read_inputs(storage,event_id,scheme_id)

def _read_inputs(storage,event_id,scheme_id):
    obs=storage.get_observations(event_id)
    if not obs:raise LookupError(f'场次 {event_id} 未入库')
    try:
        digest=hashlib.sha256(datapack.event_path(event_id).read_bytes()).hexdigest()
    except OSError as error:
        raise ValueError('数据文件不可用，禁止使用旧数据起报；恢复文件并重新入库后重试') from error
    source=storage.get_ingest_source(event_id)
    if not source or source['sha256'] != digest:
        raise ValueError('数据文件已变化，请重新入库并通过质控后起报')
    if storage.get_qc_issues(event_id) or any(json.loads(r['flags']) for r in obs):
        raise ValueError('数据质控未通过：必须先订正并重新入库，禁止静默补零起报')
    scheme=storage.get_scheme(scheme_id) if scheme_id is not None else active_scheme(storage)
    if not scheme or scheme['status']=='archived':raise ValueError('无可用方案，或指定方案已归档')
    idx=datapack.load_event_index()
    if event_id not in idx:raise LookupError('场次初始状态未配置')
    snapshot={'schema_version':2,'event_id':event_id,'times':[r['time'] for r in obs],
              'p_mm':[r['p_areal_mm'] for r in obs],'em_mm':[r['em_mm'] for r in obs],
              'q_obs_cms':[r['q_obs_cms'] for r in obs],'state0':idx[event_id]['state0'],
              'params':json.loads(scheme['params']),
              'scheme':{'id':scheme['id'],'name':scheme['name'],'version':scheme['version'],'params':json.loads(scheme['params'])},
              'hydrology':get_settings()['model'].copy(),
              'source':{'event_file':get_settings()['data']['event_glob'].format(event=event_id),
                        'observation_sha256':_sha256(obs),'raw':storage.get_ingest_source(event_id)}}
    return obs,scheme,snapshot


def run_forecast(storage,event_id,operator,scheme_id=None,note=None):
    started=time.perf_counter()
    obs,scheme,snapshot=_inputs(storage,event_id,scheme_id);snapshot['note']=note
    try:out=model_client.simulate(snapshot['p_mm'],snapshot['em_mm'],snapshot['params'],snapshot['state0'],hydrology=snapshot['hydrology'])
    except model_client.ModelServiceError as e:
        snapshot['model_version']='unknown';snapshot['model_build']='unknown'
        sha=_sha256(snapshot)
        with storage.atomic():
            fid=storage.insert_forecast({'event_id':event_id,'scheme_id':scheme['id'],'scheme_version':scheme['version'],
                'status':'failed','created_at':Storage._now(),'operator':operator,'model_version':'unknown',
                'snapshot_sha256':sha,'metrics':None,'error':str(e)})
            storage.insert_snapshot(fid,sha,snapshot);storage.append_audit(operator,'forecast.failed',f'forecast#{fid}',{'error':str(e)})
        e.forecast_id=fid
        raise
    q_sim=out['q_cms'];q_obs=snapshot['q_obs_cms']
    if len(q_sim)!=len(obs) or not np.all(np.isfinite(q_sim)) or min(q_sim)<0:
        raise ValueError('模型返回非法流量或长度不一致')
    mets=metrics.evaluate(q_obs,q_sim)
    snapshot['model_version']=out['model_version'];snapshot['model_build']=out.get('model_build','unrecorded')
    snapshot['water_balance_max_mm']=out.get('water_balance_max_mm')
    sha=_sha256(snapshot)
    with storage.atomic():
        fid=storage.insert_forecast({'event_id':event_id,'scheme_id':scheme['id'],'scheme_version':scheme['version'],
            'status':'success','created_at':Storage._now(),'operator':operator,'model_version':out['model_version'],
            'snapshot_sha256':sha,'metrics':mets,'error':None})
        storage.insert_snapshot(fid,sha,snapshot)
        storage.insert_series(fid,[{'time':r['time'],'q_sim_cms':q_sim[i],'q_obs_cms':q_obs[i]} for i,r in enumerate(obs)])
        storage.append_audit(operator,'forecast.create',f'forecast#{fid}',
            {'snapshot_sha256':sha,'duration_s':time.perf_counter()-started,'water_balance_max_mm':out.get('water_balance_max_mm')})
        _maybe_alert(storage,fid,max(q_sim))
    return storage.get_forecast(fid)


def _maybe_alert(storage,forecast_id,peak):
    if not get_settings()['alerts']['enabled']:return
    thr=datapack.load_flood_control()
    for level in ['guarantee','warning']:
        if peak>=thr.get(level,float('inf')):
            storage.insert_alert(forecast_id,level,thr[level],peak,False)
            storage.append_audit('system','alert.detect',f'forecast#{forecast_id}',{'level':level,'peak_cms':peak,'published':False})
            break


def replay_material(storage,fid):
    fc=storage.get_forecast(fid)
    if not fc:raise LookupError('预报不存在')
    snap=storage.get_snapshot(fc['snapshot_sha256'])
    if not snap:raise ValueError('快照缺失')
    payload=json.loads(snap['payload'])
    if _sha256(payload)!=fc['snapshot_sha256']:raise ValueError('快照完整性校验失败')
    return fc,payload


def replay_forecast(storage,fid,actor):
    fc,payload=replay_material(storage,fid)
    if payload.get('schema_version')!=2:raise ValueError('旧版快照缺少完整冻结字段，不能执行本版复算')
    original=storage.get_series(fid)
    if not original:raise ValueError('失败或未完成的预报不能比对过程线')
    out=model_client.simulate(payload['p_mm'],payload['em_mm'],payload['params'],payload['state0'],hydrology=payload['hydrology'])
    if out['model_version']!=payload['model_version'] or out.get('model_build','unrecorded')!=payload['model_build']:
        raise ValueError('当前模型版本或代码指纹不同；请部署记录版本后复算')
    diff=float(np.max(np.abs(np.asarray(out['q_cms'])-np.asarray([r['q_sim_cms'] for r in original]))))
    result={'forecast_id':fid,'snapshot_sha256':fc['snapshot_sha256'],'model_version':out['model_version'],
            'max_abs_diff_cms':diff,'matches':diff<=get_settings()['forecast']['replay_tolerance_cms'],
            'metrics':metrics.evaluate(payload['q_obs_cms'],out['q_cms']),
            'times':payload['times'],'q_cms':out['q_cms']}
    storage.append_audit(actor,'forecast.recompute',f'forecast#{fid}',{'matches':result['matches'],'max_abs_diff_cms':diff})
    return result


def sign_product(storage,fid,actor,role):
    with storage.atomic():
        fc,payload=replay_material(storage,fid)
        if payload.get('schema_version')!=2:raise ValueError('旧版预报请使用修订版重新起报后签发')
        if fc['status']!='success':raise ValueError('仅 success 预报可签发，且不可重复签发')
        product={'forecast_id':fid,'event_id':fc['event_id'],'snapshot_sha256':fc['snapshot_sha256'],
            'model_version':fc['model_version'],'model_build':payload['model_build'],'scheme':payload['scheme'],
            'metrics':json.loads(fc['metrics']),'times':payload['times'],
            'p_mm':payload['p_mm'],'q_obs_cms':payload['q_obs_cms'],
            'q_sim_cms':[r['q_sim_cms'] for r in storage.get_series(fid)],
            'signed_at':Storage._now(),'signed_by':actor}
        sha=_sha256(product);storage.insert_product(fid,product,sha,actor)
        storage.set_forecast_status(fid,'issued')
        storage.append_audit(actor,'forecast.issue',f'forecast#{fid}',{'role':role,'product_sha256':sha})
    return {'forecast_id':fid,'status':'issued','issued_at':product['signed_at'],'issued_by':actor,'product_sha256':sha}


def publish_product(storage,fid,actor):
    with storage.atomic():
        fc=storage.get_forecast(fid)
        if not fc:raise LookupError('预报不存在')
        product=storage.get_product(fid)
        if fc['status']!='issued' or not product:raise ValueError('未签发不可发布')
        payload=json.loads(product['payload'])
        if _sha256(payload)!=product['sha256']:raise ValueError('签发产品指纹错误')
        if not storage.get_publication(fid):
            storage.publish_product(fid,actor,product['sha256'])
            storage.append_audit(actor,'forecast.publish',f'forecast#{fid}',{'product_sha256':product['sha256']})
    cfg=get_settings()['alerts'];url=(cfg['webhook_url'] or '').strip()
    deliveries=storage.list_deliveries(fid)
    delivered=any(d['ok'] for d in deliveries)
    if url and not delivered:
        try:
            response=httpx.post(url,json={'product':payload,'alerts':storage.list_alerts(fid)},timeout=float(cfg['timeout_s']))
            delivered=response.is_success;detail=f'HTTP {response.status_code}'
        except httpx.HTTPError as e:detail=str(e)
        storage.append_delivery(fid,delivered,detail)
        storage.append_audit(actor,'product.deliver',f'forecast#{fid}',{'ok':delivered,'detail':detail})
    return {'forecast_id':fid,'status':'published','product_sha256':product['sha256'],'delivered':delivered,
            'url':f'/v1/products/{fid}'}


def run_ensemble(storage,event_id,operator,scheme_id=None):
    obs,scheme,payload=_inputs(storage,event_id,scheme_id)
    scenarios=[s for s in datapack.load_ensemble_scenarios() if s['base_event']==event_id]
    if not scenarios:raise LookupError(f'集合情景文件中无基准场次 {event_id}')
    n=len(obs);base=np.asarray(payload['p_mm']);members=[]
    for sc in scenarios:
        k=sc['shift'];p=np.zeros(n)
        if 0<=k<n:p[k:]=base[:n-k]
        elif -n<k<0:p[:n+k]=base[-k:]
        out=model_client.simulate((p*sc['scale']).tolist(),payload['em_mm'],payload['params'],payload['state0'])
        members.append({'scenario':sc['scenario'],'q_cms':out['q_cms']})
    matrix=np.asarray([m['q_cms'] for m in members]);mean=matrix.mean(axis=0).tolist()
    with storage.atomic():
        eid=storage.insert_ensemble(event_id,scheme['id'],operator)
        for m in members:storage.insert_ensemble_member(eid,m['scenario'],m['q_cms'])
        storage.append_audit(operator,'ensemble.create',f'ensemble#{eid}',{'members':len(members),'input':payload,'scenarios':scenarios})
    return {'ensemble_id':eid,'event_id':event_id,'members':members,'mean_cms':mean,
            'p10_cms':np.quantile(matrix,.1,axis=0).tolist(),'p90_cms':np.quantile(matrix,.9,axis=0).tolist(),
            'times':payload['times'],'q_obs_cms':payload['q_obs_cms'],'p_mm':payload['p_mm'],'note':'情景经验分位数，不是校准过的概率置信区间'}


def daily_report(storage,day=None):
    cfg=get_settings();tz=ZoneInfo(cfg['qc']['timezone']);date=day or datetime.now(tz).date().isoformat()
    def on_day(ts):return datetime.fromisoformat(ts).astimezone(tz).date().isoformat()==date
    index=datapack.load_event_index();expected=sum(index[e]['n_steps'] for e in cfg['data']['events'])
    latest={}
    for run in storage.list_ingest_runs():
        if on_day(run['ts']):latest[run['event_id']]=run
    events=list(latest.values());per_event=[];received=0;valid=0
    for ev in cfg['data']['events']:
        run=latest.get(ev,{});count=min(run.get('received_steps',0),index[ev]['n_steps']);good=min(run.get('valid_steps',0),index[ev]['n_steps'])
        received+=count;valid+=good
        per_event.append({'event_id':ev,'expected_steps':index[ev]['n_steps'],'received_steps':count,'valid_steps':good})
    return {'date':date,'timezone':str(tz),'expected_events':len(cfg['data']['events']),'ingested_events':len(events),
        'expected_steps':expected,'received_steps':received,'valid_steps':valid,
        'arrival_rate':round(received/expected,4) if expected else 0.0,'per_event':per_event,
        'forecasts':sum(on_day(f['created_at']) for f in storage.list_forecasts()),
        'alerts':sum(on_day(a['created_at']) for a in storage.list_alerts())}


def scheduled_forecast(storage,event_id,key):
    if not storage.claim_task(key):return
    try:
        fc=run_forecast(storage,event_id,get_settings()['scheduler']['operator'])
        storage.finish_task(key,fc['id'])
    except Exception as e:
        storage.finish_task(key,error=str(e));storage.append_audit('scheduler','scheduler.failed',event_id,{'error':str(e)})


def inspect_data(storage):
    """定时重新读取输入文件质控；变化时入库，问题以巡检记录及审计告警留痕。"""
    previous=storage.list_inspections();old=json.loads(previous[0]['detail']).get('fingerprints',{}) if previous else {}
    fingerprints={};issues=[];changed=[]
    for ev in get_settings()['data']['events']:
        try:
            fingerprints[ev]=hashlib.sha256(datapack.event_path(ev).read_bytes()).hexdigest()
            _,found=qc.inspect_event(ev);issues.extend(found)
            if old.get(ev)!=fingerprints[ev]:
                ingest_events(storage,[ev],'qc-scheduler');changed.append(ev)
        except Exception as e:issues.append({'event_id':ev,'kind':'unavailable','detail':str(e)})
    storage.append_inspection(len(issues),{'fingerprints':fingerprints,'issues':issues,'changed_events':changed})
    if issues:storage.append_audit('system','qc.alert','data-inspection',{'issues':issues})
    qc_notifications.notify(storage,issues,fingerprints)
    if previous and get_settings()['scheduler'].get('event_trigger',True):
        bad={i['event_id'] for i in issues}
        for ev in changed:
            if ev not in bad and ev in get_settings()['scheduler']['events']:
                scheduled_forecast(storage,ev,f'data:{ev}:{fingerprints[ev]}')
    return {'issues':issues,'changed_events':changed}
