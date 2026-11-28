"""二期修订回归：验证曾经可绕过或没有真正执行的业务路径。"""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
import pytest
from conftest import params
from app.core import datapack
from app.core.storage import Storage
from app.services import pipeline, model_client, metrics


def forecast(c):
    r=c.post('/v1/forecasts',json={'event_id':'event1'})
    assert r.status_code==201,r.text
    return r.json()['id']


def test_forged_role_is_not_authorization(seeded):
    fid=forecast(seeded)
    assert seeded.post(f'/v1/forecasts/{fid}/issue',headers={
        'Authorization':'','X-Operator-Role':'manager'}).status_code==401
    assert seeded.post(f'/v1/forecasts/{fid}/issue',headers={
        'Authorization':'Bearer demo-forecaster-key','X-Operator-Role':'manager'}).status_code==403


def test_publish_requires_signature_and_product_is_immutable(seeded):
    fid=forecast(seeded)
    assert seeded.get(f'/v1/products/{fid}').status_code==404
    assert seeded.post(f'/v1/forecasts/{fid}/publish').status_code==409
    assert seeded.post(f'/v1/forecasts/{fid}/issue').status_code==200
    before=seeded.get(f'/v1/forecasts/{fid}/product').json()
    seeded.post('/v1/ingest',json={'events':['event1']})
    for _ in range(2):assert seeded.post(f'/v1/forecasts/{fid}/publish').status_code==200
    assert seeded.get(f'/v1/products/{fid}').json()==before
    assert seeded.get(f'/v1/forecasts/{fid}').json()['published'] is True
    audit=seeded.get('/v1/audit').json()
    assert sum(a['action']=='forecast.publish' for a in audit)==1


def test_recompute_uses_frozen_observation_and_state(seeded,monkeypatch):
    fid=forecast(seeded)
    monkeypatch.setattr(datapack,'load_event_index',lambda: (_ for _ in ()).throw(AssertionError('读取了当前索引')))
    r=seeded.post(f'/v1/forecasts/{fid}/replay')
    assert r.status_code==200,r.text
    assert r.json()['matches'] and r.json()['max_abs_diff_cms']==0
    raw=seeded.get(f'/v1/forecasts/{fid}/replay').json()['input']['source']['raw']
    assert '实测流量' in raw['csv_text'] and len(raw['sha256'])==64


def test_recompute_detects_model_drift(seeded,monkeypatch):
    fid=forecast(seeded);original=model_client.simulate
    def drift(*args,**kwargs):return {**original(*args,**kwargs),'model_version':'new-version'}
    monkeypatch.setattr(model_client,'simulate',drift)
    assert seeded.post(f'/v1/forecasts/{fid}/replay').status_code==409


@pytest.mark.parametrize('bad',[-999,float('nan'),float('inf'),'bad'])
def test_missing_value_preserved_and_blocks_forecast(seeded,monkeypatch,bad):
    df=datapack.load_event_df('event1');df['蒸发皿EM(mm)']=df['蒸发皿EM(mm)'].astype(object)
    df.loc[0,'蒸发皿EM(mm)']=bad
    monkeypatch.setattr(datapack.Path,'read_bytes',lambda p:df.to_csv(index=False).encode())
    r=seeded.post('/v1/ingest',json={'events':['event1']})
    assert r.status_code==200 and r.json()['issues']
    assert seeded.get('/v1/observations?event_id=event1').json()['rows'][0]['em_mm'] is None
    assert seeded.post('/v1/forecasts',json={'event_id':'event1'}).status_code==409
    daily=seeded.get('/v1/reports/daily').json()
    assert daily['received_steps']==39 and daily['valid_steps']==39


def test_missing_station_column_is_qc_failure(seeded,monkeypatch):
    df=datapack.load_event_df('event1').drop(columns=['P_青岭(mm)'])
    monkeypatch.setattr(datapack.Path,'read_bytes',lambda p:df.to_csv(index=False).encode())
    assert seeded.post('/v1/ingest',json={'events':['event1']}).json()['issues']
    assert seeded.post('/v1/forecasts',json={'event_id':'event1'}).status_code==409


def test_invalid_parameters_rejected_at_scheme_boundary(client):
    for candidate in [{'K':.7},{**params(),'CG':1},{**params(),'KI':.8,'KG':.8}]:
        assert client.post('/v1/schemes',json={'name':'bad','params':candidate}).status_code==422


def test_global_default_and_archival_gate(seeded):
    old=seeded.get('/v1/schemes').json()[0]['id']
    new=seeded.post('/v1/schemes',json={'name':'another','params':params()}).json()['id']
    assert seeded.post(f'/v1/schemes/{new}/activate').status_code==200
    assert sum(s['status']=='active' for s in seeded.get('/v1/schemes').json())==1
    assert seeded.post(f'/v1/schemes/{new}/archive').status_code==409
    assert seeded.post(f'/v1/schemes/{old}/archive').status_code==200
    assert seeded.post('/v1/forecasts',json={'event_id':'event1','scheme_id':old}).status_code==409
    assert seeded.post(f'/v1/schemes/{old}/activate').status_code==409


def test_failure_rolls_back_whole_forecast(seeded,monkeypatch):
    before=seeded.get('/v1/forecasts').json()
    def fail(*args):raise RuntimeError('disk failure')
    monkeypatch.setattr(Storage,'insert_series',fail)
    with pytest.raises(RuntimeError,match='disk failure'):forecast(seeded)
    assert seeded.get('/v1/forecasts').json()==before


def test_database_prevents_snapshot_rewrite(tmp_path):
    st=Storage(tmp_path/'immutable.db');st.insert_snapshot(1,'hash',{'a':1})
    for sql in ['UPDATE input_snapshots SET payload=\'{}\'','DELETE FROM input_snapshots']:
        with pytest.raises(sqlite3.IntegrityError,match='immutable'):st._q(sql)
    st.close()


def test_scheduler_idempotency(seeded):
    st=seeded.app.state.storage
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _:pipeline.scheduled_forecast(st,'event1','test:minute:event1'),range(2)))
    assert len(st.list_forecasts())==1
    assert st.list_tasks()[0]['status']=='success'


def test_no_webhook_before_signature(seeded,monkeypatch):
    monkeypatch.setattr(pipeline.httpx,'post',lambda *a,**k: (_ for _ in ()).throw(AssertionError('提前推送')))
    forecast(seeded)


def test_constant_observation_metrics_are_json_safe():
    assert metrics.evaluate([0,0],[0,0])=={'dc':None,'rmse':0,'peak_err_pct':None}


def test_sqlite_online_backup_includes_wal(tmp_path):
    import importlib.util
    module_path=__import__('pathlib').Path(__file__).resolve().parents[3]/'scripts'/'backup_db.py'
    spec=importlib.util.spec_from_file_location('backup_db',module_path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    st=Storage(tmp_path/'live.db');st.append_audit('test','backup.check','db')
    module.backup(st.db_path,tmp_path/'backup.db')
    restored=Storage(tmp_path/'backup.db')
    assert restored.list_audit()[0]['action']=='backup.check'
    restored.close();st.close()


def test_model_client_retries_twice_then_raises(monkeypatch):
    calls=[]
    def down(*a,**k):
        calls.append(1);raise model_client.httpx.ConnectError('down')
    monkeypatch.setattr(model_client.httpx,'post',down)
    monkeypatch.setattr(model_client.time,'sleep',lambda _:None)
    with pytest.raises(model_client.ModelServiceError):model_client.simulate([1],[1],params(),{})
    assert len(calls)==3


def test_independent_qc_scheduler_runs_when_forecast_disabled(client,monkeypatch):
    from threading import Event
    from types import SimpleNamespace
    from app.main import _start_scheduler
    from app.core.config import get_settings
    observed=Event();cfg=get_settings()
    monkeypatch.setitem(cfg['qc'],'inspection_interval_s',.05)
    monkeypatch.setattr(pipeline,'inspect_data',lambda st:observed.set())
    app=SimpleNamespace(state=SimpleNamespace(storage=client.app.state.storage))
    assert _start_scheduler(app) is False
    try:assert observed.wait(2) and app.state.qc_running
    finally:app.state.scheduler.shutdown()


def test_data_change_triggers_one_idempotency_key(seeded,tmp_path,monkeypatch):
    import shutil
    from app.core.config import reload_settings
    from conftest import DATA_PACK
    target=tmp_path/'pack';shutil.copytree(DATA_PACK,target)
    monkeypatch.setenv('QH_DATA_PACKAGE_DIR',str(target));reload_settings()
    keys=[];monkeypatch.setattr(pipeline,'scheduled_forecast',lambda st,ev,key:keys.append(key))
    st=seeded.app.state.storage
    pipeline.inspect_data(st)
    path=target/'events/event1.csv';df=pd.read_csv(path,encoding='utf-8-sig')
    df.loc[0,'P_青岭(mm)']+=1;df.to_csv(path,index=False,encoding='utf-8-sig')
    pipeline.inspect_data(st);pipeline.inspect_data(st)
    assert len(keys)==1 and keys[0].startswith('data:event1:')


def test_evaluation_export_uses_frozen_observations(seeded):
    fid=forecast(seeded)
    r=seeded.get(f'/v1/forecasts/{fid}/evaluation.csv')
    assert r.status_code==200 and 'text/csv' in r.headers['Content-Type']
    assert 'absolute_error_cms' in r.text and 'dc,1.0' in r.text
    assert len(r.text.splitlines())==46


def test_concurrent_audit_and_transactional_write(tmp_path):
    st=Storage(tmp_path/'threads.db')
    def write(i):
        st.append_audit('test','concurrent',str(i))
        with st.atomic():st.insert_scheme(f's{i}',1,'available',params(),None)
    with ThreadPoolExecutor(4) as pool:list(pool.map(write,range(20)))
    assert len(st.list_audit())==20 and len(st.list_schemes())==20
    st.close()
