# -*- coding: utf-8 -*-
"""流水线端到端测试（TestClient + 打桩模型客户端）。"""
import pytest
from conftest import params

from app.services import model_client


def test_ingest_and_observations(seeded):
    r = seeded.get("/v1/observations", params={"event_id": "event1"})
    assert r.status_code == 200
    body = r.json()
    assert len(body["rows"]) == 40
    assert body["issues"] == []


def test_ingest_missing_event(client):
    r = client.post("/v1/ingest", json={"events": ["eventX"]})
    assert r.status_code == 404


def test_forecast_success_and_replay(seeded):
    r = seeded.post("/v1/forecasts", json={"event_id": "event1"},
                    headers={"X-Operator": "tester"})
    assert r.status_code == 201
    fc = r.json()
    assert fc["status"] == "success"
    assert fc["metrics"]["dc"] == pytest.approx(1.0, abs=1e-9)
    assert len(fc["snapshot_sha256"]) == 64
    rep = seeded.get(f"/v1/forecasts/{fc['id']}/replay").json()
    assert rep["snapshot_sha256"] == fc["snapshot_sha256"]
    assert len(rep["input"]["p_mm"]) == 40
    assert rep["scheme"]["name"] == "test-scheme"
    assert any(a["action"] == "forecast.create" for a in rep["audit"])


def test_forecast_series_overlay_obs(seeded):
    fc = seeded.post("/v1/forecasts", json={"event_id": "event1"}).json()
    s = seeded.get(f"/v1/forecasts/{fc['id']}/series",
                   params={"include_obs": True}).json()
    assert len(s["times"]) == 40
    assert len(s["q_sim_cms"]) == 40
    assert len(s["q_obs_cms"]) == 40


def test_forecast_not_ingested(seeded):
    r = seeded.post("/v1/forecasts", json={"event_id": "event9"})
    assert r.status_code == 404


def test_forecast_model_down_degrades(seeded, monkeypatch):
    def down(*a, **k):
        raise model_client.ModelServiceError("连接拒绝")
    monkeypatch.setattr(model_client, "simulate", down)
    r = seeded.post("/v1/forecasts", json={"event_id": "event1"},
                    headers={"X-Operator": "tester"})
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "failed"
    assert "连接拒绝" in body["error"]
    audits = seeded.get("/v1/audit",
                        params={"target": f"forecast#{body['id']}"}).json()
    assert any(a["action"] == "forecast.failed" for a in audits)


def test_issue_role_gate(seeded):
    fc = seeded.post("/v1/forecasts", json={"event_id": "event1"}).json()
    r = seeded.post(f"/v1/forecasts/{fc['id']}/issue",
                    headers={"Authorization":"Bearer demo-forecaster-key","X-Operator-Role":"manager"})
    assert r.status_code == 403
    r = seeded.post(f"/v1/forecasts/{fc['id']}/issue",
                    headers={"X-Operator": "a", "X-Operator-Role": "manager"})
    assert r.status_code == 200 and r.json()["status"] == "issued"
    r = seeded.post(f"/v1/forecasts/{fc['id']}/issue",
                    headers={"X-Operator": "a", "X-Operator-Role": "manager"})
    assert r.status_code == 409


def test_scheme_versioning(seeded):
    r = seeded.post("/v1/schemes", json={"name": "test-scheme",
                                         "params": {**params(),"K":0.8}})
    v2 = r.json()
    assert v2["version"] == 2 and v2["status"] == "available"
    seeded.post(f"/v1/schemes/{v2['id']}/activate")
    schemes = seeded.get("/v1/schemes").json()
    actives = [s for s in schemes if s["status"] == "active"]
    assert len(actives) == 1 and actives[0]["id"] == v2["id"]
    assert seeded.post(f"/v1/schemes/{v2['id']}/archive").status_code == 409
    seeded.post(f"/v1/schemes/{schemes[0]['id']}/activate")
    seeded.post(f"/v1/schemes/{v2['id']}/archive")
    assert seeded.get("/v1/schemes").json()[
        next(i for i, s in enumerate(seeded.get("/v1/schemes").json())
             if s["id"] == v2["id"])]["status"] == "archived"


def test_daily_report(seeded):
    seeded.post("/v1/forecasts", json={"event_id": "event1"})
    d = seeded.get("/v1/reports/daily").json()
    assert d["ingested_events"] == 1
    assert d["forecasts"] >= 1
    assert 0 <= d["arrival_rate"] <= 1


def test_health(seeded):
    h = seeded.get("/health").json()
    assert h["db"] == "ok"
    assert h["scheduler"] == "off"
