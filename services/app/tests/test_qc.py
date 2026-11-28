# -*- coding: utf-8 -*-
"""质控规则单测：缺测/负值/越界/乱序/步长（阈值全部来自配置）。"""
import pandas as pd
import pytest

from app.core import datapack
from app.services import qc


def _df(rows):
    base = {"时间": [], "面雨量P(mm)": [], "蒸发皿EM(mm)": [], "实测流量Q(m3/s)": []}
    for t, p, em, q in rows:
        base["时间"].append(t)
        base["面雨量P(mm)"].append(p)
        base["蒸发皿EM(mm)"].append(em)
        base["实测流量Q(m3/s)"].append(q)
    return pd.DataFrame(base)


@pytest.fixture()
def patch_df(monkeypatch):
    from app.core.config import reload_settings
    monkeypatch.setenv("QH_QC_USE_STATION_WEIGHTS","false")
    reload_settings()
    def _patch(df):
        monkeypatch.setattr(datapack, "load_event_df", lambda ev: df)
    yield _patch
    monkeypatch.undo()
    reload_settings()


def test_missing_marker(patch_df):
    patch_df(_df([("2023-07-16 00:00", -999, 2.0, 30.0),
                  ("2023-07-16 06:00", 1.0, 2.0, 31.0)]))
    _, issues = qc.inspect_event("evt")
    assert [i["kind"] for i in issues] == ["missing"]
    assert "-999" in issues[0]["detail"]


def test_missing_nan(patch_df):
    patch_df(_df([("2023-07-16 00:00", float("nan"), 2.0, 30.0)]))
    _, issues = qc.inspect_event("evt")
    assert issues[0]["kind"] == "missing"


def test_negative(patch_df):
    patch_df(_df([("2023-07-16 00:00", -1.5, 2.0, 30.0)]))
    _, issues = qc.inspect_event("evt")
    assert issues[0]["kind"] == "negative"


def test_out_of_range(patch_df):
    patch_df(_df([("2023-07-16 00:00", 9999.0, 2.0, 30.0)]))
    _, issues = qc.inspect_event("evt")
    assert issues[0]["kind"] == "out_of_range"


def test_disorder(patch_df):
    patch_df(_df([("2023-07-16 06:00", 1.0, 2.0, 30.0),
                  ("2023-07-16 00:00", 1.0, 2.0, 30.0)]))
    _, issues = qc.inspect_event("evt")
    assert any(i["kind"] == "disorder" for i in issues)


def test_step(patch_df):
    patch_df(_df([("2023-07-16 00:00", 1.0, 2.0, 30.0),
                  ("2023-07-16 03:00", 1.0, 2.0, 30.0)]))
    _, issues = qc.inspect_event("evt")
    assert any(i["kind"] == "step" for i in issues)


def test_clean(patch_df):
    patch_df(_df([("2023-07-16 00:00", 1.0, 2.0, 30.0),
                  ("2023-07-16 06:00", 2.0, 2.0, 31.0)]))
    rows, issues = qc.inspect_event("evt")
    assert issues == []
    assert len(rows) == 2 and rows[0]["flags"] == []


def test_real_event1_is_clean():
    rows, issues = qc.inspect_event("event1")
    assert len(rows) == 40
    assert issues == []
