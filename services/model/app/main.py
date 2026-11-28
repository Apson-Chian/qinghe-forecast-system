"""独立模型服务；共享请求契约，返回版本、代码指纹和守恒诊断。"""
import hashlib
from pathlib import Path
import numpy as np
from fastapi import FastAPI, HTTPException
from shared.configuration import runtime_settings
from shared.contracts import Params, State0, SimulateRequest, SimulateResponse
from .xaj import simulate

CFG = runtime_settings()['model']
MODEL_VERSION = CFG['version']
MODEL_BUILD = hashlib.sha256(b''.join(p.read_bytes() for p in sorted(Path(__file__).parent.rglob('*.py')))).hexdigest()
app = FastAPI(title='青河洪水预报·模型服务', version=MODEL_VERSION)


def balance(req, out):
    prm, st = req.params.model_dump(), req.state0.model_dump()
    p = np.asarray(req.p_mm);e=out['E'];r=out['R']
    w0=sum(min(st[k],prm[cap]) for k,cap in [('WU','WUM'),('WL','WLM'),('WD','WDM')])
    residuals=[p-e-np.diff(np.r_[w0,out['W']])-(r-prm['IM']*np.maximum(p-e,0)),
               r-out['RS_mm']-out['RI_mm']-out['RG_mm']-np.diff(np.r_[min(st['S'],prm['SM']),out['S']])]
    u=req.basin_area_km2/(3.6*req.dt_hours)
    for qkey,ikey,c in [('QS','RS_mm','CS'),('QI','RI_mm','CI'),('QG','RG_mm','CG')]:
        q=out[qkey]/u;coeff=prm[c]
        residuals.append(out[ikey]-q-coeff/(1-coeff)*np.diff(np.r_[st[qkey]/u,q]))
    i,o=out['Q_in']/u,out['Q']/u
    h=prm['KE']/req.dt_hours*(prm['X']*i+(1-prm['X'])*o)
    residuals.append(.5*(i[1:]+i[:-1]-o[1:]-o[:-1])-np.diff(h))
    return max(float(np.max(np.abs(a))) if len(a) else 0.0 for a in residuals)


@app.get('/health')
def health():
    return {'status':'ok','version':MODEL_VERSION,'model':'xaj-3source','model_build':MODEL_BUILD}


@app.post('/v1/simulate', response_model=SimulateResponse)
def simulate_route(req:SimulateRequest):
    out=simulate(req.p_mm,req.em_mm,req.params.model_dump(),req.state0.model_dump(),req.basin_area_km2,req.dt_hours)
    residual=balance(req,out)
    if not np.isfinite(residual) or residual > CFG['balance_tolerance_mm']:
        raise HTTPException(422,'分环节守恒检查未通过')
    return {**{name:out[key].tolist() for name,key in [('q_cms','Q'),('q_in_cms','Q_in'),('qs_cms','QS'),('qi_cms','QI'),('qg_cms','QG')]},
            'state_end':out['state_end'],'model_version':MODEL_VERSION,'model_build':MODEL_BUILD,
            'water_balance_max_mm':residual}
