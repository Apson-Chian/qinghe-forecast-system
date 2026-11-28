# -*- coding: utf-8 -*-
"""一键引导：创建默认参数方案（一期率定参数 v1）+ 全量入库质控。

用法：PYTHONPATH=services/app python scripts/bootstrap.py
"""
import csv
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "services" / "app"))

from app.core.config import REPO_ROOT, get_settings
from app.core.storage import Storage
from app.services import pipeline

PARAMS_FILE = REPO_ROOT / get_settings()["data"]["calibration_params_file"]
SCHEME_NAME = get_settings()["forecast"]["default_scheme_name"]


def load_params():
    out = {}
    with open(PARAMS_FILE, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            out[row["参数"].strip()] = float(row["参数值"])
    from shared.contracts import Params
    return Params(**out).model_dump()


def main():
    cfg = get_settings()
    db = REPO_ROOT / cfg["app"]["db_path"]
    st = Storage(db)
    if not st.get_scheme_by_name_version(SCHEME_NAME, 1):
        sid = st.insert_scheme(SCHEME_NAME, 1, "available", load_params(),
                               "一期率定参数（场次1-3率定，场次4盲测 DC=0.9991）")
        if pipeline.active_scheme(st) is None:
            st.activate_scheme(sid, "bootstrap")
        st.append_audit("bootstrap", "scheme.create", f"{SCHEME_NAME}#v1")
        print(f"方案 {SCHEME_NAME}#v1 已创建并激活")
    else:
        print(f"方案 {SCHEME_NAME}#v1 已存在，跳过")
    res = pipeline.ingest_events(st, None, "bootstrap")
    print(f"入库 {res['ingested']} 场，质控问题 {len(res['issues'])} 条")
    for i in res["issues"][:10]:
        print(f"  [{i['kind']}] {i['event_id']} {i['time']} {i['column']}: {i['detail']}")
    st.close()


if __name__ == "__main__":
    main()
