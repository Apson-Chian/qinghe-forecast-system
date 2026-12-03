"""质控异常通知：内容去重、投递状态及失败重试；不发送预报产品。"""
import hashlib
import json
import httpx
from ..core.config import get_settings


def notify(storage, issues, fingerprints):
    cfg = get_settings()['qc_notifications']
    if not issues or not cfg['enabled']:
        storage.resolve_qc_notifications(None)
        return
    affected = sorted({i['event_id'] for i in issues})
    material = {'issues': issues, 'fingerprints': {e: fingerprints.get(e) for e in affected}}
    key = hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    storage.resolve_qc_notifications(key)
    content = '青河数据质控告警\n' + '\n'.join(
        f"{i['event_id']}：{i['kind']}，{i['detail']}" for i in issues)
    payload = {'msgtype': 'text', 'text': {'content': content},
               'event': 'qc.alert', 'notification_key': key, 'issues': issues}
    url = cfg['webhook_url'].strip()
    nid = storage.enqueue_qc_notification(key, payload, bool(url))
    if not url or not storage.claim_qc_notification(nid, float(cfg['retry_interval_s'])):
        return
    try:
        response = httpx.post(url, json=payload, timeout=float(cfg['timeout_s']))
        ok = response.is_success
        detail = f'HTTP {response.status_code}'
        # 常见群机器人以HTTP 200携带业务错误码，不能误判送达。
        if ok:
            try:
                result = response.json()
            except ValueError:
                result = None
            if isinstance(result, dict) and result.get('errcode', 0) != 0:
                ok = False
                detail = f"接收方错误码 {result['errcode']}"
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        ok = False
        detail = f'通知请求失败：{type(error).__name__}'
    storage.finish_qc_notification(nid, ok, detail)
    storage.append_audit('system', 'qc.notify', f'notification#{nid}', {'ok': ok, 'detail': detail})
