# -*- coding: utf-8 -*-
"""正向模拟主程序：串联蒸散发→产流→水源划分→汇流→河道演算。"""
import numpy as np

from .params import U_CONV, F_BASIN, DT_H
from .evapotranspiration import evapotranspire
from .runoff import runoff
from .sources import split_sources
from .routing import route, muskingum


def simulate(P, EM, prm, state0, basin_area_km2=F_BASIN, dt_hours=DT_H):
    """
    P, EM : 等长序列，时段降雨 / 蒸发皿蒸发 (mm/6h)
    prm   : 参数字典（16 个参数）
    state0: 初始状态 {"WU","WL","WD","S","QS","QI","QG"}
    返回  : dict，含 Q(出口断面流量 m³/s)、Q_in、QS/QI/QG、R、E、W、S 等过程。
    """
    u_conv = basin_area_km2 / (3.6 * dt_hours)
    P = np.asarray(P, float)
    EM = np.asarray(EM, float)
    n = len(P)
    WM = prm["WUM"] + prm["WLM"] + prm["WDM"]
    # 初始状态容错：不超过各层容量（换参数率定时保证不发散）
    WU = min(state0["WU"], prm["WUM"])
    WL = min(state0["WL"], prm["WLM"])
    WD = min(state0["WD"], prm["WDM"])
    S = min(state0["S"], prm["SM"])
    QS0 = state0.get("QS", 0.0)
    QI0, QG0 = state0["QI"], state0["QG"]
    E_a = np.zeros(n); R_a = np.zeros(n); W_a = np.zeros(n); S_a = np.zeros(n)
    RSs = np.zeros(n); RIa = np.zeros(n); RGa = np.zeros(n)
    for t in range(n):
        W0 = WU + WL + WD                       # 时段初（降雨前）蓄水
        EP = prm["K"] * EM[t]
        E, WU, WL, WD = evapotranspire(P[t], EP, WU, WL, WD, prm)
        PE = P[t] - E
        R, RIM, FR, W_over = runoff(max(PE, 0.0), W0, prm)
        # 张力水蓄水更新：W' = W0 + PE - 透水面积产流
        W_new = min(W0, WM) + PE - (R - W_over)
        W_new = min(max(W_new, 0.0), WM)
        WU = min(W_new, prm["WUM"])
        WL = min(max(W_new - WU, 0.0), prm["WLM"])
        WD = max(W_new - WU - WL, 0.0)
        RS, RI, RG, S = split_sources(R - W_over, FR, S, prm)
        RSs[t] = RS + RIM + W_over              # 不透水产流与串层溢出直接进入地表
        RIa[t], RGa[t] = RI, RG
        E_a[t], R_a[t], W_a[t], S_a[t] = E, R + RIM, W_new, S
    QS, QI, QG = route(RSs, RIa, RGa, QS0, QI0, QG0, prm, u_conv)
    Q_in = QS + QI + QG                         # 流域出口（入库断面）
    Q = muskingum(Q_in, prm["KE"], prm["X"], dt_hours)    # 演算至青河水文站
    return {"Q": Q, "Q_in": Q_in, "QS": QS, "QI": QI, "QG": QG,
            "R": R_a, "E": E_a, "W": W_a, "S": S_a,
            "RS_mm": RSs, "RI_mm": RIa, "RG_mm": RGa,
            "state_end": {"WU": WU, "WL": WL, "WD": WD, "S": S,
                          "QS": QS[-1], "QI": QI[-1], "QG": QG[-1]}}
