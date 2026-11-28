# -*- coding: utf-8 -*-
"""误差指标：DC / RMSE / 洪峰相对误差（口径与一期报告一致）。"""
import numpy as np


def dc_coefficient(obs, sim):
    obs = np.asarray(obs, float)
    sim = np.asarray(sim, float)
    denom = np.sum((obs - obs.mean()) ** 2)
    if denom == 0:
        return None
    return float(1 - np.sum((obs - sim) ** 2) / denom)


def rmse(obs, sim):
    obs = np.asarray(obs, float)
    sim = np.asarray(sim, float)
    return float(np.sqrt(np.mean((obs - sim) ** 2)))


def peak_err_pct(obs, sim):
    obs = np.asarray(obs, float)
    sim = np.asarray(sim, float)
    if obs.max() == 0:
        return None
    return float((sim.max() - obs.max()) / obs.max() * 100)


def evaluate(obs, sim):
    def rounded(value,places):return round(value,places) if value is not None and np.isfinite(value) else None
    return {"dc": rounded(dc_coefficient(obs,sim),6), "rmse": rounded(rmse(obs,sim),3),
            "peak_err_pct": rounded(peak_err_pct(obs,sim),3)}
