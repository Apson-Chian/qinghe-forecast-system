"""方案切换前验证参数约束，并通过独立模型完成冻结数据回归。"""
import hashlib
import json
import pandas as pd
from shared.contracts import Params
from ..core import datapack
from ..core.config import REPO_ROOT, get_settings
from . import metrics, model_client


def validate_params(params):
    parsed = Params.model_validate(params)
    dt = get_settings()['model']['dt_hours']
    if not parsed.KE * parsed.X <= dt / 2 <= parsed.KE * (1 - parsed.X):
        raise ValueError('方案参数与计算时步不匹配：须满足 KE*X <= Δt/2 <= KE*(1-X)')


def regress(params):
    validate_params(params)
    cfg = get_settings()
    manifest = json.loads((REPO_ROOT / 'golden/manifest.json').read_text(encoding='utf-8'))
    for rel, digest in manifest.items():
        if hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest() != digest:
            raise ValueError(f'冻结回归资料已改变：{rel}')
    package = REPO_ROOT / 'data/数据包'
    index = datapack.load_event_index(package)
    results = []
    version = None
    for event, baseline in cfg['golden']['baseline_dc'].items():
        frame = pd.read_csv(package / f'events/{event}.csv', encoding='utf-8-sig')
        p = (datapack.areal_rainfall(frame).tolist() if cfg['qc']['use_station_weights']
             else frame['面雨量P(mm)'].tolist())
        out = model_client.simulate(p, frame['蒸发皿EM(mm)'].tolist(), params,
                                    index[event]['state0'], hydrology=cfg['model'])
        identity = (out['model_version'], out.get('model_build', 'unrecorded'))
        if version is not None and version != identity:
            raise ValueError('回归期间模型版本发生变化，请重新验证')
        version = identity
        dc = metrics.evaluate(frame['实测流量Q(m3/s)'].tolist(), out['q_cms'])['dc']
        threshold = baseline - cfg['golden']['tol']
        if dc is None or dc < threshold:
            raise ValueError(f'方案回归未通过：{event} DC={dc}，要求不低于 {threshold:.6f}')
        results.append({'event_id': event, 'dc': dc, 'minimum_dc': threshold})
    if not results:
        raise ValueError('未配置回归场次，不能激活方案')
    return {'model_version': version[0], 'model_build': version[1], 'events': results,
            'params_sha256': hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()}
