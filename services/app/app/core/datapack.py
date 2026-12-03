# -*- coding: utf-8 -*-
"""数据包访问：路径全部来自配置，读取事件/索引/防汛特征值/集合情景。"""
import csv
from pathlib import Path

import pandas as pd

from .config import get_settings, REPO_ROOT



def package_dir() -> Path:
    p = Path(get_settings()["data"]["package_dir"])
    return p if p.is_absolute() else (REPO_ROOT / p).resolve()


def event_path(event_id: str) -> Path:
    if event_id not in get_settings()["data"]["events"]:
        raise FileNotFoundError(f"未配置场次 {event_id}")
    rel = get_settings()["data"]["event_glob"].format(event=event_id)
    return package_dir() / rel


def load_event_df(event_id: str) -> pd.DataFrame:
    return pd.read_csv(event_path(event_id), encoding="utf-8-sig")


def areal_rainfall(df: pd.DataFrame):
    import numpy as np
    weights = get_settings()["qc"]["station_weights"]
    if not np.isclose(sum(weights.values()),1.0):raise ValueError("泰森权重之和必须为 1")
    w = np.array(list(weights.values()))
    p = np.array([df[f"P_{s}(mm)"].to_numpy(float) for s in weights])
    return w @ p


def load_event_index(directory=None) -> dict:
    idx = pd.read_csv((Path(directory) if directory is not None else package_dir()) / "events_index.csv", encoding="utf-8-sig")
    out = {}
    for _, r in idx.iterrows():
        out[r["场次编号"]] = {
            "usage": r["用途"], "n_steps": int(r["时段数"]),
            "state0": {"WU": float(r["初始WU(mm)"]), "WL": float(r["初始WL(mm)"]),
                       "WD": float(r["初始WD(mm)"]), "S": float(r["初始S(mm)"]),
                       "QS": float(r["初始QS(m³/s)"]), "QI": float(r["初始QI(m³/s)"]),
                       "QG": float(r["初始QG(m³/s)"])},
        }
    return out


def load_flood_control() -> dict:
    """防汛特征值：{warning: 流量, guarantee: 流量}（阈值配置化来源之一）。"""
    path = package_dir() / get_settings()["data"]["flood_control_file"]
    out = {}
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            key = row["项目"].strip()
            if key == "警戒水位":
                out["warning"] = float(row["相应流量(m³/s)"])
            elif key == "保证水位":
                out["guarantee"] = float(row["相应流量(m³/s)"])
    return out


def load_ensemble_scenarios() -> list[dict]:
    path = package_dir() / get_settings()["data"]["ensemble_file"]
    out = []
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            out.append({"scenario": row["情景编号"].strip(),
                        "base_event": row["基准场次"].strip(),
                        "scale": float(row["降雨缩放系数"]),
                        "shift": int(row["雨型时移(时段)"])})
    return out
