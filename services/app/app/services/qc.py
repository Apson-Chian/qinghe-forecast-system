# -*- coding: utf-8 -*-
"""数据质量巡检（UC5）：缺测/负值/越界/乱序/步长检查，只标记不改值。

规则与阈值全部来自 config/settings.yaml 的 qc 段。
"""
from datetime import datetime
import math

import pandas as pd

from ..core.config import get_settings
from ..core import datapack

COLS = {"p": "面雨量P(mm)", "em": "蒸发皿EM(mm)", "q": "实测流量Q(m3/s)"}


def _parse_time(s):
    return datetime.strptime(str(s).strip(), "%Y-%m-%d %H:%M")


def inspect_event(event_id: str, df=None):
    """返回 (rows, issues)。rows 为可入库观测（带 flags），issues 为质控问题。"""
    cfg = get_settings()["qc"]
    bounds = cfg["bounds"]
    markers = set(float(m) for m in cfg["missing_markers"])
    step_h = int(cfg["step_hours"])
    df = datapack.load_event_df(event_id) if df is None else df
    if df.empty:raise ValueError("场次无数据")
    rows, issues = [], []
    if not math.isclose(sum(cfg.get("station_weights", {}).values()), 1.0):
        raise ValueError("站点权重之和必须为 1")

    def add_issue(kind, time, column, detail):
        issues.append({"event_id": event_id, "kind": kind, "time": time,
                       "column": column, "detail": detail})

    length_bad = False
    if event_id in get_settings()["data"]["events"]:
        expected = datapack.load_event_index()[event_id]["n_steps"]
        length_bad = len(df) != expected
        if length_bad:add_issue("length",None,"时间",f"应有 {expected} 行，实际 {len(df)} 行")
    prev_t = None
    for i, r in df.iterrows():
        t = str(r["时间"]).strip()
        flags = ["length"] if length_bad else []
        vals = {}
        for key, col in COLS.items():
            raw = r[col]
            if pd.isna(raw):
                add_issue("missing", t, col, "空值")
                flags.append("missing")
                vals[key] = None
                continue
            try:
                v = float(raw)
            except (TypeError,ValueError):
                v = float("nan")
            if not math.isfinite(v):
                add_issue("missing", t, col, f"非有限数或无法解析: {raw}")
                flags.append("missing"); vals[key] = None
                continue
            if v in markers:
                add_issue("missing", t, col, f"缺测标记 {v}")
                flags.append("missing")
                vals[key] = None
                continue
            lo, hi = bounds[f"{key}_mm" if key != "q" else "q_cms"]
            if v < 0:
                add_issue("negative", t, col, f"负值 {v}")
                flags.append("negative")
            elif not (lo <= v <= hi):
                add_issue("out_of_range", t, col, f"越界 {v} ∉ [{lo},{hi}]")
                flags.append("out_of_range")
            vals[key] = v
        try:
            cur_t = _parse_time(t)
            if prev_t is not None:
                if cfg.get("check_order", True) and cur_t <= prev_t:
                    add_issue("disorder", t, "时间", f"时间回退或重复：{t}")
                    flags.append("disorder")
                elif (cur_t - prev_t).total_seconds() != step_h * 3600:
                    add_issue("step", t, "时间",
                              f"间隔非 {step_h}h：{(cur_t - prev_t).total_seconds()/3600:g}h")
                    flags.append("step")
            prev_t = cur_t
        except ValueError:
            add_issue("disorder", t, "时间", f"时间无法解析：{t}")
            flags.append("disorder")
        weights = cfg.get("station_weights", {})
        station_cols = [f"P_{station}(mm)" for station in weights]
        if cfg.get("use_station_weights", True):
            rainfall = 0.0
            valid = True
            for station, weight in weights.items():
                raw = r.get(f"P_{station}(mm)")
                try:v = float(raw)
                except (TypeError,ValueError):v=float('nan')
                if not math.isfinite(v) or v in markers or not bounds['p_mm'][0] <= v <= bounds['p_mm'][1]:
                    add_issue("station",t,f"P_{station}(mm)",f"站点雨量不可用: {raw}")
                    flags.append("station");valid=False
                else:rainfall += weight*v
            vals['p'] = rainfall if valid else None
        rows.append({"event_id": event_id, "t_idx": i, "time": t,
                     "p_areal_mm": vals["p"],
                     "em_mm": vals["em"],
                     "q_obs_cms": vals["q"],
                     "flags": flags})
    return rows, issues
