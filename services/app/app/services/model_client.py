"""HTTP 模型客户端：验证响应契约，拒绝非有限值和长度错位。"""
import time
import httpx
from pydantic import ValidationError
from shared.contracts import SimulateResponse
from ..core.config import get_settings

class ModelServiceError(RuntimeError):
    forecast_id=None


def simulate(p_mm,em_mm,params,state0,*,hydrology=None):
    cfg=get_settings()['model_service'];model=hydrology or get_settings()['model']
    payload={'p_mm':list(map(float,p_mm)),'em_mm':list(map(float,em_mm)),
             'params':params,'state0':state0,'basin_area_km2':model['basin_area_km2'],'dt_hours':model['dt_hours']}
    last=None
    for attempt in range(int(cfg['retries'])+1):
        try:
            r=httpx.post(cfg['url'].rstrip('/')+'/v1/simulate',json=payload,timeout=float(cfg['timeout_s']))
            r.raise_for_status();out=SimulateResponse.model_validate(r.json()).model_dump()
            if any(len(out[k])!=len(p_mm) for k in ['q_cms','q_in_cms','qs_cms','qi_cms','qg_cms']):
                raise ValueError('模型响应长度与输入不一致')
            return out
        except (httpx.HTTPError,ValidationError,ValueError) as e:
            last=e
            if isinstance(e,httpx.HTTPStatusError) and e.response.status_code<500:break
            if attempt<int(cfg['retries']):time.sleep(float(cfg['retry_backoff_s'])*(attempt+1))
    raise ModelServiceError(f'模型调用失败: {last}')


def health():
    cfg = get_settings()['model_service']
    try:
        response = httpx.get(
            cfg['url'].rstrip('/') + '/health',
            timeout=min(float(cfg['timeout_s']), 2.0),
        )
        if response.status_code != 200:
            return 'error'
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        return 'unreachable'
    return 'ok' if isinstance(payload, dict) and payload.get('status') == 'ok' else 'error'
