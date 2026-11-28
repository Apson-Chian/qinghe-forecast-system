# -*- coding: utf-8 -*-
"""环节一：三层蒸散发（上层 WU / 下层 WL / 深层 WD）。"""


def evapotranspire(P, EP, WU, WL, WD, prm):
    """P: 时段降雨(mm); EP = K·EM: 时段蒸散发能力(mm)
    返回 (E, WU, WL, WD)：实际蒸散发与更新后的三层蓄水。"""
    WLM, C = prm["WLM"], prm["C"]
    if WU + P >= EP:                      # 上层供水充足，全部由上层蒸发
        EU, EL, ED = EP, 0.0, 0.0
    else:                                 # 上层蒸干，依次向下层、深层补给
        EU = WU + P
        if WL >= C * WLM:
            EL, ED = min((EP - EU) * WL / WLM, WL), 0.0
        elif WL >= C * (EP - EU):
            EL, ED = C * (EP - EU), 0.0
        else:
            EL = WL
            ED = min(C * (EP - EU) - EL, WD)
    WU = WU + P - EU
    WL = WL - EL
    WD = WD - ED
    return EU + EL + ED, WU, WL, WD
