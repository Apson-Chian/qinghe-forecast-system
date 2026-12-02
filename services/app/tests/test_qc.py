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


def test_duplicate_timestamp_is_disorder(patch_df):
    patch_df(_df([
        ("2023-07-16 00:00", 1.0, 2.0, 30.0),
        ("2023-07-16 00:00", 2.0, 2.0, 31.0),
    ]))

    _, issues = qc.inspect_event("evt")

    assert any(i["kind"] == "disorder" for i in issues)


def test_check_order_false_does_not_report_disorder(patch_df, monkeypatch):
    monkeypatch.setenv("QH_QC_CHECK_ORDER", "false")

    from app.core.config import reload_settings
    reload_settings()

    patch_df(_df([
        ("2023-07-16 06:00", 1.0, 2.0, 30.0),
        ("2023-07-16 00:00", 2.0, 2.0, 31.0),
    ]))

    _, issues = qc.inspect_event("evt")

    assert not any(i["kind"] == "disorder" for i in issues)
    assert any(i["kind"] == "step" for i in issues)


def test_wrong_event_length_is_detected(patch_df):
    patch_df(_df([
        ("2023-07-16 00:00", 1.0, 2.0, 30.0),
    ]))

    _, issues = qc.inspect_event("event1")

    assert any(i["kind"] == "length" for i in issues)


def test_station_nan_is_detected(patch_df, monkeypatch):
    monkeypatch.setenv("QH_QC_USE_STATION_WEIGHTS", "true")

    from app.core.config import reload_settings
    reload_settings()

    df = _df([
        ("2023-07-16 00:00", 1.0, 2.0, 30.0),
    ])

    for station in reload_settings()["qc"]["station_weights"]:
        df[f"P_{station}(mm)"] = 1.0

    first_station = next(iter(reload_settings()["qc"]["station_weights"]))
    df.loc[0, f"P_{first_station}(mm)"] = float("nan")

    patch_df(df)

    rows, issues = qc.inspect_event("evt")

    assert any(i["kind"] == "station" for i in issues)
    assert rows[0]["p_areal_mm"] is None



@pytest.mark.parametrize(
    "bad_value",
    [float("nan"), float("inf"), -999, -1.0, 501.0, "bad"],
)
def test_station_invalid_values_are_detected(patch_df, monkeypatch, bad_value):
    monkeypatch.setenv("QH_QC_USE_STATION_WEIGHTS", "true")

    from app.core.config import reload_settings
    reload_settings()

    df = _df([
        ("2023-07-16 00:00", 1.0, 2.0, 30.0),
    ])

    weights = reload_settings()["qc"]["station_weights"]

    for station in weights:
        col = f"P_{station}(mm)"
        df[col] = 1.0
        df[col] = df[col].astype(object)

    first_station = next(iter(weights))
    df.loc[0, f"P_{first_station}(mm)"] = bad_value

    patch_df(df)

    rows, issues = qc.inspect_event("evt")

    assert any(i["kind"] == "station" for i in issues)
    assert rows[0]["p_areal_mm"] is None



def test_missing_station_column_is_detected(patch_df, monkeypatch):
    monkeypatch.setenv("QH_QC_USE_STATION_WEIGHTS", "true")

    from app.core.config import reload_settings
    reload_settings()

    df = _df([
        ("2023-07-16 00:00", 1.0, 2.0, 30.0),
    ])

    weights = reload_settings()["qc"]["station_weights"]

    for station in weights:
        df[f"P_{station}(mm)"] = 1.0

    first_station = next(iter(weights))
    df = df.drop(columns=[f"P_{first_station}(mm)"])

    patch_df(df)

    rows, issues = qc.inspect_event("evt")

    assert any(i["kind"] == "station" for i in issues)
    assert rows[0]["p_areal_mm"] is None


def test_valid_boundary_values_are_accepted(patch_df):
    patch_df(_df([
        ("2023-07-16 00:00", 0.0, 0.0, 0.0),
        ("2023-07-16 06:00", 500.0, 50.0, 5000.0),
    ]))

    rows, issues = qc.inspect_event("evt")

    assert issues == []
    assert len(rows) == 2
    assert rows[0]["p_areal_mm"] == 0.0
    assert rows[1]["p_areal_mm"] == 500.0


def test_invalid_timestamp_is_reported(patch_df):
    patch_df(_df([
        ("invalid-time", 1.0, 2.0, 30.0),
    ]))

    _, issues = qc.inspect_event("evt")

    assert any(i["kind"] == "disorder" for i in issues)



@pytest.mark.parametrize(
    "weights_override",
    [
        "{青岭: 0.4, 石林: 0.5}",  # 权重总和为 0.9
        "{青岭: 0.6, 石林: 0.5}",  # 权重总和为 1.1
    ],
)
def test_invalid_station_weights_are_rejected(
    patch_df, monkeypatch, weights_override
):
    monkeypatch.setenv("QH_QC_USE_STATION_WEIGHTS", "true")

    from app.core.config import reload_settings

    reload_settings()

    monkeypatch.setenv(
        "QH_QC_STATION_WEIGHTS",
        weights_override
    )
    reload_settings()

    df = _df([
        ("2023-07-16 00:00", 1.0, 2.0, 30.0),
    ])

    for station in reload_settings()["qc"]["station_weights"]:
        df[f"P_{station}(mm)"] = 1.0

    patch_df(df)

    with pytest.raises(ValueError, match="站点权重之和必须为 1"):
        qc.inspect_event("evt")
