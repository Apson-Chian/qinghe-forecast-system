"""最终异常回归：方案切换、输入新鲜度和质控通知。"""
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
import httpx
import pandas as pd
import pytest
from conftest import params, DATA_PACK
from app.core import datapack
from app.core.config import get_settings, reload_settings, REPO_ROOT
from app.services import pipeline, model_client, scheme_validation, qc_notifications


def scheme(client, name='待验证'):
    r=client.post('/v1/schemes',json={'name':name,'params':params()})
    assert r.status_code==201,r.text
    return r.json()['id']


def regression_outputs(monkeypatch, bad=False, drift=False):
    events=iter(get_settings()['golden']['baseline_dc'])
    calls=[]
    def simulate(*args,**kwargs):
        event=next(events);calls.append(event)
        q=pd.read_csv(DATA_PACK/f'events/{event}.csv',encoding='utf-8-sig')['实测流量Q(m3/s)'].tolist()
        return {'q_cms':[0]*len(q) if bad else q,'model_version':'test',
                'model_build':event if drift else 'same-build'}
    monkeypatch.setattr(model_client,'simulate',simulate)
    return calls


def test_create_rejects_params_incompatible_with_time_step(client):
    r=client.post('/v1/schemes',json={'name':'不合格','params':{**params(),'KE':.1}})
    assert r.status_code==422
    assert client.get('/v1/schemes').json()==[]


def test_legacy_invalid_scheme_cannot_replace_default(client):
    st=client.app.state.storage;old=scheme(client,'原默认');st.activate_scheme(old,'fixture')
    invalid=st.insert_scheme('旧库不合格方案',1,'available',{**params(),'KE':.1},None)
    assert client.post(f'/v1/schemes/{invalid}/activate').status_code==409
    assert st.get_scheme(old)['status']=='active'


def test_activation_checks_all_events_and_records_evidence(client,monkeypatch):
    sid=scheme(client);calls=regression_outputs(monkeypatch)
    assert client.post(f'/v1/schemes/{sid}/activate').status_code==200
    assert calls==list(get_settings()['golden']['baseline_dc'])
    audit=client.get('/v1/audit').json()
    result=next(x['detail'] for x in audit if x['action']=='scheme.regression')
    assert len(result['events'])==4 and len(result['params_sha256'])==64


@pytest.mark.parametrize('failure',['low_dc','model_down','model_drift'])
def test_failed_regression_keeps_old_default(client,monkeypatch,failure):
    st=client.app.state.storage;old=scheme(client,'原默认');st.activate_scheme(old,'fixture');sid=scheme(client)
    regression_outputs(monkeypatch,bad=failure=='low_dc',drift=failure=='model_drift')
    if failure=='model_down':
        def down(*a,**k):raise model_client.ModelServiceError('temporary outage')
        monkeypatch.setattr(model_client,'simulate',down)
    r=client.post(f'/v1/schemes/{sid}/activate')
    assert r.status_code==(503 if failure=='model_down' else 409)
    assert st.get_scheme(old)['status']=='active' and st.get_scheme(sid)['status']=='available'


def test_changed_golden_input_prevents_activation(client,tmp_path,monkeypatch):
    for folder in ['data','config','golden']:shutil.copytree(REPO_ROOT/folder,tmp_path/folder)
    path=tmp_path/'data/数据包/events/event1.csv';path.write_bytes(path.read_bytes()+b'\n')
    monkeypatch.setattr(scheme_validation,'REPO_ROOT',tmp_path)
    sid=scheme(client)
    assert client.post(f'/v1/schemes/{sid}/activate').status_code==409
    assert client.app.state.storage.get_scheme(sid)['status']=='available'


@pytest.mark.parametrize('change',['missing','modified','malformed'])
def test_stale_data_blocks_new_forecast_but_allows_replay(seeded,tmp_path,monkeypatch,change):
    fid=seeded.post('/v1/forecasts',json={'event_id':'event1'}).json()['id']
    target=tmp_path/'pack';shutil.copytree(DATA_PACK,target)
    monkeypatch.setenv('QH_DATA_PACKAGE_DIR',str(target));reload_settings()
    path=target/'events/event1.csv';raw=path.read_bytes()
    if change=='missing':path.unlink()
    elif change=='malformed':path.write_text('broken\n1\n',encoding='utf-8')
    else:path.write_bytes(raw+b'\n')
    if change!='modified':seeded.post('/v1/inspections')
    assert seeded.post('/v1/forecasts',json={'event_id':'event1'}).status_code==409
    assert seeded.post(f'/v1/forecasts/{fid}/replay').status_code==200
    path.write_bytes(raw)
    assert seeded.post('/v1/ingest',json={'events':['event1']}).status_code==200
    assert seeded.post('/v1/forecasts',json={'event_id':'event1'}).status_code==201


ISSUES=[{'event_id':'event1','kind':'missing','detail':'存在缺测'}]


def setup_notification(client,monkeypatch,responder):
    monkeypatch.setitem(get_settings()['qc_notifications'],'webhook_url','http://notification.invalid/hook')
    calls=[]
    def send(*a,**k):calls.append(k['json']);return responder()
    monkeypatch.setattr(qc_notifications.httpx,'post',send)
    return client.app.state.storage,calls


def test_qc_notification_is_delivered_once_under_concurrent_inspection(client,monkeypatch):
    st,calls=setup_notification(client,monkeypatch,lambda:httpx.Response(200,json={'errcode':0}))
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _:qc_notifications.notify(st,ISSUES,{}),range(2)))
    row=client.get('/v1/notifications/qc').json()[0]
    assert row['status']=='delivered' and row['attempts']==1 and len(calls)==1
    assert calls[0]['event']=='qc.alert' and 'event1' in calls[0]['text']['content']


def test_qc_notification_failure_retries_after_interval(client,monkeypatch):
    responses=iter([httpx.Response(503),httpx.Response(200)])
    st,calls=setup_notification(client,monkeypatch,lambda:next(responses))
    qc_notifications.notify(st,ISSUES,{})
    qc_notifications.notify(st,ISSUES,{})
    assert len(calls)==1 and st.list_qc_notifications()[0]['status']=='failed'
    st._q('UPDATE qc_notifications SET last_attempt_epoch=last_attempt_epoch-61');st._commit()
    qc_notifications.notify(st,ISSUES,{})
    assert len(calls)==2 and st.list_qc_notifications()[0]['status']=='delivered'


def test_unconfigured_notification_is_visible_and_can_be_sent_later(client,monkeypatch):
    st=client.app.state.storage
    qc_notifications.notify(st,ISSUES,{})
    assert st.list_qc_notifications()[0]['status']=='unconfigured'
    st,calls=setup_notification(client,monkeypatch,lambda:httpx.Response(200))
    qc_notifications.notify(st,ISSUES,{})
    assert len(calls)==1 and st.list_qc_notifications()[0]['status']=='delivered'


@pytest.mark.parametrize('response',[httpx.Response(200,json={'errcode':40001}),'bad_url',None])
def test_qc_notification_handles_receiver_error_and_network_failure(client,monkeypatch,response):
    def responder():
        if response=='bad_url':raise httpx.InvalidURL('invalid configured URL')
        if response is None:raise httpx.ConnectError('unreachable')
        return response
    st,_=setup_notification(client,monkeypatch,responder)
    qc_notifications.notify(st,ISSUES,{})
    assert st.list_qc_notifications()[0]['status']=='failed'
    assert st.list_audit()[-1]['action']=='qc.notify'


def test_recovered_qc_issue_stops_pending_retry(client):
    st=client.app.state.storage
    qc_notifications.notify(st,ISSUES,{})
    qc_notifications.notify(st,[],{})
    assert st.list_qc_notifications()[0]['status']=='resolved'


def test_same_qc_failure_after_recovery_creates_new_delivery(client,monkeypatch):
    st,calls=setup_notification(client,monkeypatch,lambda:httpx.Response(200))
    qc_notifications.notify(st,ISSUES,{})
    qc_notifications.notify(st,[],{})
    qc_notifications.notify(st,ISSUES,{})
    assert len(calls)==2 and st.list_qc_notifications()[0]['status']=='delivered'
