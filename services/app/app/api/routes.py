"""API 层：解析契约、鉴权、状态码映射；业务流程由 services 层实现。"""
import json
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPBearer
from pydantic import BaseModel, Field, model_validator
from shared.contracts import Params
from ..core.config import get_settings
from ..services import model_client, pipeline, scheme_validation
from ..services.auth import identity, require_role

router = APIRouter()
bearer = HTTPBearer(auto_error=False)


def _db(request): return request.app.state.storage

def _write(request): return require_role(request, ['forecaster','manager','forecaster_lead'])

def _manager(request): return require_role(request, get_settings()['roles']['issue'])

def _call(fn, *args):
    try:return fn(*args)
    except FileNotFoundError as e:raise HTTPException(404,str(e)) from e
    except LookupError as e:raise HTTPException(404,str(e)) from e
    except ValueError as e:raise HTTPException(409,str(e)) from e
    except model_client.ModelServiceError as e:raise HTTPException(503,str(e)) from e


class IngestReq(BaseModel):
    events: list[str] | None = None

class ForecastReq(BaseModel):
    event_id: str = Field(min_length=1,max_length=64)
    scheme_id: int | None = Field(default=None,gt=0)
    note: str | None = Field(default=None,max_length=2000)

class SchemeReq(BaseModel):
    name: str = Field(min_length=1,max_length=80,pattern=r'^\S(?:.*\S)?$')
    params: Params
    note: str | None = Field(default=None,max_length=2000)

    @model_validator(mode='after')
    def coherent_params(self):
        scheme_validation.validate_params(self.params.model_dump())
        return self

class SchemeView(BaseModel):
    id:int
    name:str
    version:int
    status:str
    params:Params
    note:str|None
    created_at:str

class ForecastView(BaseModel):
    id:int
    event_id:str
    scheme_id:int
    scheme_version:int
    status:str
    created_at:str
    operator:str
    model_version:str
    snapshot_sha256:str
    metrics:dict[str,float|None]|None
    error:str|None
    published:bool=False

class SeriesView(BaseModel):
    times:list[str]
    q_sim_cms:list[float]
    q_obs_cms:list[float|None]|None=None

class IssueView(BaseModel):
    forecast_id:int
    status:str
    issued_at:str
    issued_by:str
    product_sha256:str

class PublishView(BaseModel):
    forecast_id:int
    status:str
    product_sha256:str
    delivered:bool
    url:str


def _scheme_view(s):
    return {**s,'params':json.loads(s['params'])}


def _forecast_view(f):
    return {**f,'metrics':json.loads(f['metrics']) if isinstance(f.get('metrics'),str) else f.get('metrics')}


@router.get('/health')
def health(request:Request):
    try:db_ok=_db(request).list_events() is not None
    except Exception:db_ok=False
    ms=model_client.health()
    result={'status':'ok' if db_ok and ms=='ok' else 'degraded','db':'ok' if db_ok else 'error',
            'model_service':ms,'scheduler':'on' if request.app.state.scheduler_running else 'off',
            'qc_inspection':'on' if request.app.state.qc_running else 'off'}
    return JSONResponse(result,status_code=200 if result['status']=='ok' else 503)


@router.post('/v1/ingest',dependencies=[Depends(bearer)])
def ingest(req:IngestReq,request:Request):
    return _call(pipeline.ingest_events,_db(request),req.events,_write(request))


@router.get('/v1/observations')
def observations(event_id:str,request:Request):
    st=_db(request);rows=st.get_observations(event_id)
    if not rows:raise HTTPException(404,'场次未入库')
    return {'event_id':event_id,'rows':[{**r,'flags':json.loads(r['flags'])} for r in rows],
            'issues':st.get_qc_issues(event_id)}


@router.get('/v1/schemes',response_model=list[SchemeView])
def schemes(request:Request):return [_scheme_view(s) for s in _db(request).list_schemes()]


@router.post('/v1/schemes',status_code=201,response_model=SchemeView,dependencies=[Depends(bearer)])
def create_scheme(req:SchemeReq,request:Request):
    actor=_manager(request);st=_db(request)
    with st.atomic():
        ver=max([s['version'] for s in st.list_schemes() if s['name']==req.name],default=0)+1
        sid=st.insert_scheme(req.name,ver,'available',req.params.model_dump(),req.note)
        st.append_audit(actor,'scheme.create',f'{req.name}#v{ver}')
    return _scheme_view(st.get_scheme(sid))


@router.post('/v1/schemes/{scheme_id}/activate',response_model=SchemeView,dependencies=[Depends(bearer)])
def activate(scheme_id:int,request:Request):
    return _scheme_view(_call(pipeline.activate_scheme,_db(request),scheme_id,_manager(request)))


@router.post('/v1/schemes/{scheme_id}/archive',response_model=SchemeView,dependencies=[Depends(bearer)])
def archive(scheme_id:int,request:Request):
    st=_db(request);actor=_manager(request)
    with st.atomic():
        sc=st.get_scheme(scheme_id)
        if not sc:raise HTTPException(404,'方案不存在')
        if sc['status']=='active':raise HTTPException(409,'请先切换默认方案，再归档旧版本')
        st.set_scheme_status(scheme_id,'archived');st.append_audit(actor,'scheme.archive',f"{sc['name']}#v{sc['version']}")
    return _scheme_view(st.get_scheme(scheme_id))


@router.post('/v1/forecasts',status_code=201,response_model=ForecastView,dependencies=[Depends(bearer)])
def create_forecast(req:ForecastReq,request:Request):
    actor=_write(request);st=_db(request)
    try:return _forecast_view(_call(pipeline.run_forecast,st,req.event_id,actor,req.scheme_id,req.note))
    except HTTPException as e:
        cause=e.__cause__
        if isinstance(cause,model_client.ModelServiceError) and cause.forecast_id:
            return JSONResponse(_forecast_view(st.get_forecast(cause.forecast_id)),status_code=503)
        raise


@router.get('/v1/forecasts',response_model=list[ForecastView])
def forecasts(request:Request,event_id:str|None=None,status:str|None=None):
    return [{**_forecast_view(f),'published':bool(_db(request).get_publication(f['id']))} for f in _db(request).list_forecasts(event_id,status)]


@router.get('/v1/forecasts/{forecast_id}',response_model=ForecastView)
def forecast(forecast_id:int,request:Request):
    fc=_db(request).get_forecast(forecast_id)
    if not fc:raise HTTPException(404,'预报不存在')
    return {**_forecast_view(fc),'published':bool(_db(request).get_publication(forecast_id))}


@router.get('/v1/forecasts/{forecast_id}/series',response_model=SeriesView,response_model_exclude_none=True)
def series(forecast_id:int,request:Request,include_obs:bool=True):
    st=_db(request)
    if not st.get_forecast(forecast_id):raise HTTPException(404,'预报不存在')
    rows=st.get_series(forecast_id)
    result={'times':[r['time'] for r in rows],'q_sim_cms':[r['q_sim_cms'] for r in rows]}
    if include_obs:result['q_obs_cms']=[r['q_obs_cms'] for r in rows]
    return result


@router.get('/v1/forecasts/{forecast_id}/evaluation.csv',response_class=Response,
    responses={200:{'content':{'text/csv':{'schema':{'type':'string'}}},'description':'逐时误差及汇总指标，UTF-8 BOM CSV'}})
def evaluation_csv(forecast_id:int,request:Request):
    import csv,io
    fc,payload=_call(pipeline.replay_material,_db(request),forecast_id)
    if payload.get('schema_version')!=2:raise HTTPException(409,'旧版快照缺少冻结观测，请重新起报')
    rows=_db(request).get_series(forecast_id)
    if not rows:raise HTTPException(409,'无可导出的过程线')
    output=io.StringIO();writer=csv.writer(output)
    writer.writerow(['time','observed_cms','simulated_cms','error_cms','absolute_error_cms'])
    for i,row in enumerate(rows):
        obs=payload['q_obs_cms'][i];sim=row['q_sim_cms']
        writer.writerow([payload['times'][i],obs,sim,sim-obs,abs(sim-obs)])
    writer.writerow([]);writer.writerow(['metric','value'])
    for key,value in json.loads(fc['metrics']).items():writer.writerow([key,value])
    return Response(('\ufeff'+output.getvalue()).encode('utf-8'),media_type='text/csv',
        headers={'Content-Disposition':f'attachment; filename="evaluation-{forecast_id}.csv"'})


@router.get('/v1/forecasts/{forecast_id}/replay')
def replay(forecast_id:int,request:Request):
    fc,payload=_call(pipeline.replay_material,_db(request),forecast_id)
    return {'snapshot_sha256':fc['snapshot_sha256'],'input':payload,'scheme':payload.get('scheme'),
            'model_version':fc['model_version'],'audit':audit(request,f'forecast#{forecast_id}')}


@router.post('/v1/forecasts/{forecast_id}/replay',dependencies=[Depends(bearer)])
def recompute(forecast_id:int,request:Request):
    return _call(pipeline.replay_forecast,_db(request),forecast_id,_write(request))


@router.post('/v1/forecasts/{forecast_id}/issue',response_model=IssueView,dependencies=[Depends(bearer)])
def issue(forecast_id:int,request:Request):
    actor=_manager(request)
    return _call(pipeline.sign_product,_db(request),forecast_id,actor,identity(request)['role'])


@router.post('/v1/forecasts/{forecast_id}/publish',response_model=PublishView,dependencies=[Depends(bearer)])
def publish(forecast_id:int,request:Request):
    return _call(pipeline.publish_product,_db(request),forecast_id,_manager(request))


@router.get('/v1/forecasts/{forecast_id}/product',dependencies=[Depends(bearer)])
def product(forecast_id:int,request:Request):
    _write(request);p=_db(request).get_product(forecast_id)
    if not p:raise HTTPException(404,'尚未签发产品')
    return {'product':json.loads(p['payload']),'sha256':p['sha256']}


@router.get('/v1/products/{forecast_id}')
def published_product(forecast_id:int,request:Request):
    st=_db(request)
    if not st.get_publication(forecast_id):raise HTTPException(404,'尚未发布')
    p=st.get_product(forecast_id)
    return JSONResponse({'product':json.loads(p['payload']),'sha256':p['sha256']},headers={
        'Content-Disposition':f'attachment; filename="forecast-{forecast_id}.json"'})


@router.get('/v1/alerts')
def alerts(request:Request,forecast_id:int|None=None):
    st=_db(request)
    return [{**a,'pushed':any(d['ok'] for d in st.list_deliveries(a['forecast_id']))} for a in st.list_alerts(forecast_id)]


@router.post('/v1/ensemble',status_code=201,dependencies=[Depends(bearer)])
def ensemble(req:ForecastReq,request:Request):
    return _call(pipeline.run_ensemble,_db(request),req.event_id,_write(request),req.scheme_id)


@router.get('/v1/ensemble/{ensemble_id}')
def get_ensemble(ensemble_id:int,request:Request):
    ens=_db(request).get_ensemble(ensemble_id)
    if not ens:raise HTTPException(404,'集合预报不存在')
    return {**ens,'members':[{**m,'q_cms':json.loads(m['q_cms'])} for m in ens['members']]}


@router.get('/v1/reports/daily')
def daily(request:Request,day:date|None=None):
    return pipeline.daily_report(_db(request),day.isoformat() if day else None)


@router.get('/v1/inspections')
def inspections(request:Request):
    return [{**r,'detail':json.loads(r['detail'])} for r in _db(request).list_inspections()]


@router.post('/v1/inspections',dependencies=[Depends(bearer)])
def inspect(request:Request):
    _write(request);return pipeline.inspect_data(_db(request))


@router.get('/v1/tasks')
def tasks(request:Request):return _db(request).list_tasks()


@router.get('/v1/notifications/qc')
def qc_notifications(request:Request):
    return _db(request).list_qc_notifications()


@router.get('/v1/audit')
def audit(request:Request,target:str|None=None):
    return [{**r,'detail':json.loads(r['detail'])} for r in _db(request).list_audit(target)]
