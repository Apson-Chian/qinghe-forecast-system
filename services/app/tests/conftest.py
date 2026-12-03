# -*- coding: utf-8 -*-
"""应用服务测试夹具：临时库 + 真实数据包路径 + 可打桩的模型客户端。"""
import csv
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "services" / "app"))

DATA_PACK = REPO / "data" / "数据包"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("QH_APP_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("QH_SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("QH_QC_INSPECTION_INTERVAL_S", "0")
    monkeypatch.setenv("QH_DATA_PACKAGE_DIR", str(DATA_PACK))
    monkeypatch.setenv("QH_ALERTS_ENABLED", "true")
    monkeypatch.setenv("QH_QC_NOTIFICATIONS_WEBHOOK_URL", "")
    from app.core.config import reload_settings
    reload_settings()
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app,headers={"Authorization":"Bearer demo-manager-key"}) as c:
        yield c


@pytest.fixture()
def seeded(client, monkeypatch):
    """入库 event1 并把模型客户端打桩为'完美预报'（模拟=实测）。"""
    from app.services import model_client

    def fake_simulate(p, em, params, state0, **kwargs):
        import pandas as pd
        df = pd.read_csv(DATA_PACK / "events" / "event1.csv", encoding="utf-8-sig")
        q = df["实测流量Q(m3/s)"].tolist()
        return {"q_cms": q, "q_in_cms": q, "qs_cms": q, "qi_cms": q, "qg_cms": q,
                "state_end": dict(state0), "model_version": "fake-1.0"}

    monkeypatch.setattr(model_client, "simulate", fake_simulate)
    # 本夹具仅隔离下游业务；真实激活门禁由test_final_hardening单独覆盖。
    from app.services import scheme_validation
    monkeypatch.setattr(scheme_validation,"regress",lambda params:{"events":[],"fixture":"业务隔离"})
    r = client.post("/v1/ingest", json={"events": ["event1"]},
                    headers={"X-Operator": "tester"})
    assert r.status_code == 200
    sid = client.post("/v1/schemes", json={"name": "test-scheme",
                                           "params": params()},
                      headers={"X-Operator": "tester"}).json()["id"]
    client.post(f"/v1/schemes/{sid}/activate", headers={"X-Operator": "tester"})
    return client


def params():
    with open(REPO/"config"/"params_calibrated_v1.csv",encoding="utf-8-sig") as f:
        return {r["参数"].strip():float(r["参数值"]) for r in csv.DictReader(f)}
