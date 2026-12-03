# -*- coding: utf-8 -*-
"""M3 加固测试：调度配置解析、集合异常降级、预警推送失败不阻塞、入库幂等、/ui 可达。"""
import pytest
from conftest import params


def test_cron_kwargs_parsing():
    from app.main import _cron_kwargs
    assert _cron_kwargs("0 8 * * *") == {"minute": "0", "hour": "8",
                                         "day": "*", "month": "*",
                                         "day_of_week": "*"}
    assert _cron_kwargs("*/30 0-6 1,15 6-8 1-5")["minute"] == "*/30"
    with pytest.raises(ValueError):
        _cron_kwargs("bad cron")


def test_ensemble_no_scenario_returns_404(seeded):
    """集合情景文件仅覆盖 event2；event1 无情景应降级为 404 而非 500。"""
    r = seeded.post("/v1/ensemble", json={"event_id": "event1"},
                    headers={"X-Operator": "tester"})
    assert r.status_code == 404
    assert "event1" in r.json()["detail"]


def test_webhook_failure_does_not_block_forecast(client, monkeypatch):
    """webhook 不可达时：预报照常成功，预警入库且标记未推送。"""
    from app.core.config import reload_settings
    from app.services import model_client

    monkeypatch.setenv("QH_ALERTS_WEBHOOK_URL", "http://127.0.0.1:9/hook")
    monkeypatch.setenv("QH_ALERTS_TIMEOUT_S", "1")
    reload_settings()

    def fake_simulate(p, em, params, state0, **kwargs):
        q = [900.0] * len(p)  # 高于保证水位流量 650
        return {"q_cms": q, "q_in_cms": q, "qs_cms": q, "qi_cms": q,
                "qg_cms": q, "state_end": dict(state0),
                "model_version": "fake-1.0"}

    monkeypatch.setattr(model_client, "simulate", fake_simulate)
    from app.services import scheme_validation
    monkeypatch.setattr(scheme_validation,"regress",lambda params:{"events":[],"fixture":"阈值预警隔离"})
    h = {"X-Operator": "tester"}
    assert client.post("/v1/ingest", json={"events": ["event2"]},
                       headers=h).status_code == 200
    sid = client.post("/v1/schemes", json={"name": "alert-scheme",
                                           "params": params()},
                      headers=h).json()["id"]
    client.post(f"/v1/schemes/{sid}/activate", headers=h)

    r = client.post("/v1/forecasts", json={"event_id": "event2"}, headers=h)
    assert r.status_code == 201
    assert r.json()["status"] == "success"
    alerts = client.get("/v1/alerts").json()
    assert alerts, "洪峰超保证水位应产生预警"
    assert alerts[-1]["level"] == "guarantee"
    assert alerts[-1]["pushed"] is False


def test_ingest_idempotent(client):
    """同一场次重复入库：观测行数不变、质控问题不累积。"""
    h = {"X-Operator": "tester"}
    r1 = client.post("/v1/ingest", json={"events": ["event1"]}, headers=h)
    n1_issues = len(r1.json()["issues"])
    r2 = client.post("/v1/ingest", json={"events": ["event1"]}, headers=h)
    assert r1.status_code == r2.status_code == 200
    obs = client.get("/v1/observations?event_id=event1").json()
    assert len(obs["rows"]) == 40
    assert len(obs["issues"]) == n1_issues


def test_ui_page_served(client):
    """/ui 简版界面可达，且零外部依赖（无 CDN 资源引用）。"""
    r = client.get("/ui/")
    assert r.status_code == 200
    assert "青河流域洪水预报系统" in r.text
    assert 'src="http' not in r.text
    assert 'href="http' not in r.text
