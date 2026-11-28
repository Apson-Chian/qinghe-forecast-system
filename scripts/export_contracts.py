"""确定性导出两个服务的完整 OpenAPI；--check 用于 CI 检测 schema 漂移。"""
import argparse
import json
import subprocess
import sys
from pathlib import Path
import yaml
REPO=Path(__file__).resolve().parents[1]

def exported(service):
    r=subprocess.run([sys.executable,'-c','import json;from app.main import app;print(json.dumps(app.openapi(),ensure_ascii=False))'],
        cwd=REPO/'services'/service,capture_output=True,text=True,check=True)
    return json.loads(r.stdout)

def main():
    p=argparse.ArgumentParser();p.add_argument('--check',action='store_true');a=p.parse_args()
    for service,name in [('app','openapi.yaml'),('model','openapi-model.yaml')]:
        spec=exported(service);path=REPO/'docs'/name
        if a.check:assert yaml.safe_load(path.read_text())==spec,f'{name} 已漂移，请重新导出'
        else:path.write_text(yaml.safe_dump(spec,allow_unicode=True,sort_keys=False))
if __name__=='__main__':main()
