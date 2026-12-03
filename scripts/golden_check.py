"""从空库启动两个真实 HTTP 服务，执行黄金回归和签发/发布/复算验收。
不复用现有数据库或固定端口；进程启动失败立即退出，保留可审查的 JSON 证据。
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime,timezone
from pathlib import Path
import httpx
import yaml
REPO=Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));return sock.getsockname()[1]


def wait_health(url,process=None):
    for _ in range(100):
        if process is not None and process.poll() is not None:raise RuntimeError('服务启动进程已退出')
        try:
            r=httpx.get(url,timeout=2)
            if r.status_code==200 and r.json()['status']=='ok':return
        except httpx.HTTPError:pass
        time.sleep(.1)
    raise RuntimeError(f'服务就绪超时: {url}')


def check(base):
    cfg=yaml.safe_load((REPO/'config/settings.yaml').read_text());results=[]
    # Teaching tokens can be overridden by the same QH_AUTH_TOKENS mapping as the app.
    tokens=json.loads(os.environ.get('QH_AUTH_TOKENS','null')) or cfg['auth']['tokens']
    key=next(k for k,v in tokens.items() if v['role']=='manager')
    with httpx.Client(base_url=base,headers={'Authorization':f'Bearer {key}'},timeout=120) as c:
        def request(method,path,expected=200,**kwargs):
            r=c.request(method,path,**kwargs)
            if r.status_code!=expected:raise AssertionError(f'{method} {path}: {r.status_code} {r.text}')
            return r.json()
        ingest=request('POST','/v1/ingest',json={});assert not ingest['issues'],ingest
        default=next(s for s in request('GET','/v1/schemes') if s['status']=='active')
        candidate=request('POST','/v1/schemes',201,json={'name':'验收回归方案','params':default['params']})
        request('POST',f"/v1/schemes/{candidate['id']}/activate")
        regression=next(a['detail'] for a in reversed(request('GET','/v1/audit'))
                        if a['action']=='scheme.regression')
        assert len(regression['events'])==len(cfg['golden']['baseline_dc'])
        for ev,baseline in cfg['golden']['baseline_dc'].items():
            started=time.perf_counter()
            fc=request('POST','/v1/forecasts',201,json={'event_id':ev})
            elapsed=time.perf_counter()-started;dc=fc['metrics']['dc']
            assert dc is not None and dc>=baseline-cfg['golden']['tol'],(ev,dc)
            fid=fc['id']
            request('POST',f'/v1/forecasts/{fid}/publish',409)
            request('GET',f'/v1/products/{fid}',404)
            replay=request('POST',f'/v1/forecasts/{fid}/replay');assert replay['matches']
            signed=request('POST',f'/v1/forecasts/{fid}/issue')
            request('POST',f'/v1/forecasts/{fid}/publish')
            product=request('GET',f'/v1/products/{fid}')
            assert product['sha256']==signed['product_sha256']
            snap=request('GET',f'/v1/forecasts/{fid}/replay')['input']
            results.append({'event_id':ev,'dc':dc,'baseline_dc':baseline,'duration_s':round(elapsed,4),
                'forecast_id':fid,'snapshot_sha256':fc['snapshot_sha256'],
                'replay_max_abs_diff_cms':replay['max_abs_diff_cms'],'product_sha256':product['sha256'],
                'model_version':snap['model_version'],'model_build':snap['model_build'],
                'water_balance_max_mm':snap['water_balance_max_mm'],
                'times':snap['times'],'p_mm':snap['p_mm'],'q_obs_cms':snap['q_obs_cms'],
                'q_sim_cms':product['product']['q_sim_cms']})
            print(f'{ev}: DC={dc:.6f}, HTTP={elapsed:.4f}s, 复算/签发/发布通过',flush=True)
        ens=request('POST','/v1/ensemble',201,json={'event_id':'event2'})
        inspection=request('POST','/v1/inspections');assert not inspection['issues']
        daily=request('GET','/v1/reports/daily');assert daily['arrival_rate']==1
        return {'executed_at':datetime.now(timezone.utc).isoformat(),
            'transport':'real HTTP between two services','events':results,'ensemble_members':len(ens['members']),
            'daily':daily,'health':request('GET','/health'),'scheme_activation_regression':regression}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--url',help='验收已启动的服务（CI Compose 使用）')
    parser.add_argument('--output',default='evidence/acceptance.json');args=parser.parse_args()
    procs=[];logs=[]
    import hashlib
    manifest=json.loads((REPO/'golden/manifest.json').read_text())
    for rel,digest in manifest.items():
        if hashlib.sha256((REPO/rel).read_bytes()).hexdigest()!=digest:
            raise RuntimeError(f'黄金输入或参数已改变：{rel}')
    try:
        if args.url:result=check(args.url)
        else:
            with tempfile.TemporaryDirectory(prefix='qinghe-acceptance-') as tmp:
                model_port=free_port();app_port=free_port()
                while app_port==model_port:app_port=free_port()
                env={**os.environ,'QH_APP_DB_PATH':str(Path(tmp)/'fresh.db'),
                    'QH_MODEL_SERVICE_URL':f'http://127.0.0.1:{model_port}',
                    'QH_SCHEDULER_ENABLED':'false','QH_QC_INSPECTION_INTERVAL_S':'0','QH_ALERTS_WEBHOOK_URL':''}
                bootstrap=subprocess.run([sys.executable,'scripts/bootstrap.py'],cwd=REPO,env=env,capture_output=True,text=True)
                if bootstrap.returncode:raise RuntimeError(bootstrap.stderr)
                for service,port in [('model',model_port),('app',app_port)]:
                    log=tempfile.TemporaryFile(mode='w+');logs.append(log)
                    procs.append(subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--app-dir',
                        str(REPO/'services'/service),'--host','127.0.0.1','--port',str(port)],cwd=REPO,env=env,stdout=log,stderr=log))
                wait_health(f'http://127.0.0.1:{model_port}/health',procs[0])
                wait_health(f'http://127.0.0.1:{app_port}/health',procs[1])
                result=check(f'http://127.0.0.1:{app_port}');result['database']='isolated temporary empty database, bootstrapped automatically'
        dest=REPO/args.output;dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        print(f'验收通过，证据：{dest}');return 0
    except Exception as e:
        print(f'验收失败：{e}',file=sys.stderr)
        for log in logs:log.seek(0);print(log.read()[-5000:],file=sys.stderr)
        return 1
    finally:
        for proc in procs:proc.terminate()
        for proc in procs:
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
        for log in logs:log.close()

if __name__=='__main__':raise SystemExit(main())
