# -*- coding: utf-8 -*-
"""主服务 Mock（M1 契约评审用）：按 docs/openapi.yaml 以内存数据响应。

用途：前端/联调方在真实服务完成前按契约开发；不连数据库与模型服务。
用法：python mocks/mock_app.py
"""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "app"))

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from app.core.config import get_settings

app = FastAPI(title="app-mock")
_NOW = lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")

_SCHEMES = [{
    "id": 1, "name": "calibrated-v1", "version": 1, "status": "active",
    "params": {"K": 0.7184}, "note": "一期率定参数（摘要）", "created_at": _NOW(),
}]
_FORECASTS = []
_AUDIT = []
_OBS = {}


def _audit(actor, action, target, detail=None):
    _AUDIT.append({"id": len(_AUDIT) + 1, "ts": _NOW(), "actor": actor,
                   "action": action, "target": target, "detail": detail or {}})


class IngestReq(BaseModel):
    events: list[str] | None = None


class ForecastReq(BaseModel):
    event_id: str
    scheme_id: int | None = None
    note: str | None = None


class SchemeReq(BaseModel):
    name: str
    params: dict
    note: str | None = None


@app.get("/health")
def health():
    return {"status": "ok", "db": "mock", "model_service": "mock", "scheduler": "off"}


@app.post("/v1/ingest")
def ingest(req: IngestReq, x_operator: str = Header(default="anonymous")):
    events = req.events or get_settings()["data"]["events"]
    for ev in events:
        _OBS.setdefault(ev, [{"time": f"2020-06-01 {6*i:02d}:00", "p_areal_mm": 1.0 * i,
                              "em_mm": 2.0, "q_obs_cms": 30.0 + i, "flags": []}
                             for i in range(40)])
        _audit(x_operator, "ingest", ev)
    return {"ingested": len(events), "issues": []}


@app.get("/v1/observations")
def observations(event_id: str):
    if event_id not in _OBS:
        raise HTTPException(404, "场次未入库")
    return {"event_id": event_id, "rows": _OBS[event_id], "issues": []}


@app.get("/v1/schemes")
def list_schemes():
    return _SCHEMES


@app.post("/v1/schemes", status_code=201)
def create_scheme(req: SchemeReq, x_operator: str = Header(default="anonymous")):
    ver = max([s["version"] for s in _SCHEMES if s["name"] == req.name], default=0) + 1
    sc = {"id": len(_SCHEMES) + 1, "name": req.name, "version": ver,
          "status": "available", "params": req.params, "note": req.note,
          "created_at": _NOW()}
    _SCHEMES.append(sc)
    _audit(x_operator, "scheme.create", f"{req.name}#v{ver}")
    return sc


@app.post("/v1/schemes/{scheme_id}/activate")
def activate(scheme_id: int, x_operator: str = Header(default="anonymous")):
    sc = next((s for s in _SCHEMES if s["id"] == scheme_id), None)
    if not sc:
        raise HTTPException(404)
    for s in _SCHEMES:
        s["status"] = "available" if s["name"] == sc["name"] else s["status"]
    sc["status"] = "active"
    _audit(x_operator, "scheme.activate", f"{sc['name']}#v{sc['version']}")
    return sc


@app.post("/v1/schemes/{scheme_id}/archive")
def archive(scheme_id: int, x_operator: str = Header(default="anonymous")):
    sc = next((s for s in _SCHEMES if s["id"] == scheme_id), None)
    if not sc:
        raise HTTPException(404)
    sc["status"] = "archived"
    _audit(x_operator, "scheme.archive", f"{sc['name']}#v{sc['version']}")
    return sc


@app.post("/v1/forecasts", status_code=201)
def create_forecast(req: ForecastReq, x_operator: str = Header(default="anonymous")):
    if req.event_id not in _OBS:
        raise HTTPException(404, "场次未入库")
    sc = next((s for s in _SCHEMES if s["id"] == req.scheme_id), None) \
        or next(s for s in _SCHEMES if s["status"] == "active")
    snap = json.dumps({"event_id": req.event_id, "params": sc["params"]},
                      sort_keys=True).encode()
    fc = {"id": len(_FORECASTS) + 1, "event_id": req.event_id, "scheme_id": sc["id"],
          "scheme_version": sc["version"], "status": "success", "created_at": _NOW(),
          "operator": x_operator, "model_version": "mock-0.1.0",
          "snapshot_sha256": hashlib.sha256(snap).hexdigest(),
          "metrics": {"dc": 0.99, "rmse": 3.0, "peak_err_pct": 1.0}, "error": None}
    _FORECASTS.append(fc)
    _audit(x_operator, "forecast.create", f"forecast#{fc['id']}")
    return fc


@app.get("/v1/forecasts")
def list_forecasts(event_id: str | None = None, status: str | None = None):
    out = _FORECASTS
    if event_id:
        out = [f for f in out if f["event_id"] == event_id]
    if status:
        out = [f for f in out if f["status"] == status]
    return out


@app.get("/v1/forecasts/{forecast_id}")
def get_forecast(forecast_id: int):
    fc = next((f for f in _FORECASTS if f["id"] == forecast_id), None)
    if not fc:
        raise HTTPException(404)
    return fc


@app.get("/v1/forecasts/{forecast_id}/series")
def series(forecast_id: int, include_obs: bool = True):
    fc = next((f for f in _FORECASTS if f["id"] == forecast_id), None)
    if not fc:
        raise HTTPException(404)
    rows = _OBS[fc["event_id"]]
    out = {"times": [r["time"] for r in rows],
           "q_sim_cms": [r["q_obs_cms"] * 1.02 for r in rows]}
    if include_obs:
        out["q_obs_cms"] = [r["q_obs_cms"] for r in rows]
    return out


@app.get("/v1/forecasts/{forecast_id}/replay")
def replay(forecast_id: int):
    fc = next((f for f in _FORECASTS if f["id"] == forecast_id), None)
    if not fc:
        raise HTTPException(404)
    sc = next(s for s in _SCHEMES if s["id"] == fc["scheme_id"])
    return {"snapshot_sha256": fc["snapshot_sha256"],
            "input": {"p_mm": [1.0] * 40, "em_mm": [2.0] * 40,
                      "state0": {}, "params": sc["params"]},
            "model_version": fc["model_version"], "scheme": sc,
            "audit": [a for a in _AUDIT if a["target"] == f"forecast#{fc['id']}"]}


@app.post("/v1/forecasts/{forecast_id}/issue")
def issue(forecast_id: int, x_operator: str = Header(default="anonymous"),
          x_operator_role: str = Header(default="viewer")):
    fc = next((f for f in _FORECASTS if f["id"] == forecast_id), None)
    if not fc:
        raise HTTPException(404)
    if x_operator_role not in get_settings()["roles"]["issue"]:
        raise HTTPException(403, "角色无签发权限")
    if fc["status"] != "success":
        raise HTTPException(409, "仅 success 状态可签发")
    fc["status"] = "issued"
    _audit(x_operator, "forecast.issue", f"forecast#{fc['id']}")
    return {"forecast_id": fc["id"], "status": "issued",
            "issued_at": _NOW(), "issued_by": x_operator}


@app.get("/v1/alerts")
def alerts(forecast_id: int | None = None):
    return []


@app.post("/v1/ensemble", status_code=201)
def ensemble(req: ForecastReq, x_operator: str = Header(default="anonymous")):
    if req.event_id not in _OBS:
        raise HTTPException(404)
    return {"ensemble_id": 1, "event_id": req.event_id,
            "members": [{"scenario": f"s{i}", "q_cms": [float(i)] * 40} for i in range(3)],
            "mean_cms": [1.0] * 40}


@app.get("/v1/reports/daily")
def daily():
    return {"expected_events": len(get_settings()["data"]["events"]),
            "ingested_events": len(_OBS),
            "arrival_rate": len(_OBS) / len(get_settings()["data"]["events"]),
            "forecasts": len(_FORECASTS), "alerts": 0}


@app.get("/v1/audit")
def audit(target: str | None = None):
    return [a for a in _AUDIT if not target or a["target"] == target]


if __name__ == "__main__":
    import uvicorn

    cfg = get_settings()["app"]
    uvicorn.run(app, host=cfg["host"], port=cfg["port"])
