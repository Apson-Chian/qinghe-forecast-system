# -*- coding: utf-8 -*-
"""模型服务测试：契约校验 + 一期黄金基线（率定参数重算历史场次）。"""
import csv
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import MODEL_VERSION, app

REPO = Path(__file__).resolve().parents[3]
DATA = REPO / "data" / "数据包"
PARAMS = REPO / "config" / "params_calibrated_v1.csv"
BASELINE = {"event1": 0.9997, "event2": 0.9984, "event3": 0.9997, "event4": 0.9991}
TOL = 0.01

client = TestClient(app)


def _params():
    with open(PARAMS, encoding="utf-8-sig") as f:
        return {r["参数"].strip(): float(r["参数值"]) for r in csv.DictReader(f)}


def _event(ev):
    df = pd.read_csv(DATA / "events" / f"{ev}.csv", encoding="utf-8-sig")
    idx = pd.read_csv(DATA / "events_index.csv", encoding="utf-8-sig")
    row = idx[idx["场次编号"] == ev].iloc[0]
    state0 = {"WU": row["初始WU(mm)"], "WL": row["初始WL(mm)"],
              "WD": row["初始WD(mm)"], "S": row["初始S(mm)"],
              "QS": row["初始QS(m³/s)"], "QI": row["初始QI(m³/s)"],
              "QG": row["初始QG(m³/s)"]}
    return df, {k: float(v) for k, v in state0.items()}


def test_health():
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["version"] == MODEL_VERSION


def test_length_mismatch_422():
    r = client.post("/v1/simulate", json={
        "p_mm": [1.0], "em_mm": [1.0, 2.0], "params": _params(),
        "state0": {"WU": 1, "WL": 1, "WD": 1, "S": 1, "QS": 0, "QI": 1, "QG": 1}})
    assert r.status_code == 422


@pytest.mark.parametrize("ev,base", sorted(BASELINE.items()))
def test_golden_dc(ev, base):
    """黄金基线：率定参数重算四场，DC 不得低于基线-TOL（event4 为盲测检验场）。"""
    df, state0 = _event(ev)
    r = client.post("/v1/simulate", json={
        "p_mm": df["面雨量P(mm)"].tolist(),
        "em_mm": df["蒸发皿EM(mm)"].tolist(),
        "params": _params(), "state0": state0})
    assert r.status_code == 200
    q = np.array(r.json()["q_cms"])
    obs = df["实测流量Q(m3/s)"].to_numpy(float)
    dc = 1 - np.sum((obs - q) ** 2) / np.sum((obs - obs.mean()) ** 2)
    assert dc >= base - TOL, f"{ev}: DC={dc:.4f} 低于基线 {base}-TOL"

@pytest.mark.parametrize('field,value',[('CG',1),('K',-1),('SM',0),('X',.6)])
def test_parameter_domains(field,value):
    _,st=_event('event1')
    r=client.post('/v1/simulate',json={'p_mm':[1],'em_mm':[1],
        'params':{**_params(),field:value},'state0':st})
    assert r.status_code==422

@pytest.mark.parametrize('rain',[[0]*40,[200]+[0]*39])
def test_balance_and_nonnegative_for_dry_and_storm(rain):
    _,st=_event('event1')
    r=client.post('/v1/simulate',json={'p_mm':rain,'em_mm':[2]*40,'params':_params(),'state0':st})
    assert r.status_code==200,r.text
    assert r.json()['water_balance_max_mm']<1e-6
    assert min(r.json()['q_cms'])>=0


def test_muskingum_unstable_time_step_rejected():
    _,st=_event('event1')
    r=client.post('/v1/simulate',json={'p_mm':[1],'em_mm':[1],'params':_params(),'state0':st,'dt_hours':100})
    assert r.status_code==422
