# -*- coding: utf-8 -*-
"""环节二：蓄满产流（流域蓄水容量曲线 B，不透水面积比 IM）。"""


def runoff(PE, W, prm):
    """PE: 时段净雨(mm); W: 时段初（降雨前）流域土壤蓄水(mm)
    返回 (R, RIM, FR, W_over)；W_over 为超过 WM 的串层溢出（正常为 0）。"""
    WM = prm["WUM"] + prm["WLM"] + prm["WDM"]
    B, IM = prm["B"], prm["IM"]
    W_over = max(W - WM, 0.0)
    W = min(W, WM)
    if PE <= 0.0:
        return W_over, 0.0, 0.0, W_over
    WMM = WM * (1.0 + B)
    A0 = WMM * (1.0 - (1.0 - W / WM) ** (1.0 / (1.0 + B)))
    if PE + A0 < WMM:                     # 流域未全蓄满，部分面积产流
        R = PE - WM + W + WM * (1.0 - (PE + A0) / WMM) ** (1.0 + B)
    else:                                 # 全流域蓄满
        R = PE - (WM - W)
    R = max(R, 0.0) + W_over
    RIM = PE * IM                         # 不透水面积直接产流
    FR = max(R - W_over, 0.0) / PE        # 透水面积产流面积比
    return R, RIM, FR, W_over
