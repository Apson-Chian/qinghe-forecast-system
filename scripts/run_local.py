"""本机一条命令自举并启动服务；Ctrl+C 关闭两个子进程。"""
import os
import subprocess
import sys
import time
from pathlib import Path
import yaml
REPO=Path(__file__).resolve().parents[1]

def main():
    cfg=yaml.safe_load((REPO/'config/settings.yaml').read_text());procs=[]
    env={**os.environ,'QH_MODEL_SERVICE_URL':os.environ.get('QH_MODEL_SERVICE_URL',f"http://127.0.0.1:{cfg['model_service']['port']}")}
    try:
        subprocess.run([sys.executable,'scripts/bootstrap.py'],cwd=REPO,env=env,check=True)
        for service,port in [('model',cfg['model_service']['port']),('app',cfg['app']['port'])]:
            procs.append(subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--app-dir',
                str(REPO/'services'/service),'--host','127.0.0.1','--port',str(port)],cwd=REPO,env=env))
        print(f"界面 http://127.0.0.1:{cfg['app']['port']}/ui/；Ctrl+C 停止",flush=True)
        while all(p.poll() is None for p in procs):time.sleep(.2)
        raise RuntimeError('服务退出；检查端口占用或上方启动日志')
    except KeyboardInterrupt:return 0
    finally:
        for proc in procs:
            if proc.poll() is None:proc.terminate()
        for proc in procs:
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()

if __name__=='__main__':raise SystemExit(main())
