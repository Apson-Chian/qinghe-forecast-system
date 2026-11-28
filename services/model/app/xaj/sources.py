# -*- coding: utf-8 -*-
"""环节三：自由水蓄水库三水源划分（SM, EX; KI, KG）。"""


def split_sources(R_perm, FR, S, prm):
    """R_perm: 透水面积产流(mm); FR: 产流面积比; S: 自由水蓄水(mm)
    返回 (RS, RI, RG, S_new)：地表/壤中/地下三水源出流与更新后的自由水蓄水。"""
    SM, EX, KI, KG = prm["SM"], prm["EX"], prm["KI"], prm["KG"]
    S = min(max(S, 0.0), SM)
    if R_perm <= 0.0 or FR <= 0.0:
        return 0.0, 0.0, 0.0, S
    SMM = SM * (1.0 + EX)
    AU = SMM * (1.0 - (1.0 - S / SM) ** (1.0 / (1.0 + EX)))
    if R_perm + AU < SMM:
        RB = FR * (R_perm - (SM - S) + SM * (1.0 - (R_perm + AU) / SMM) ** (1.0 + EX))
    else:
        RB = FR * (R_perm - SM + S)
    RI = KI * S * FR
    RG = KG * S * FR
    if RI + RG > RB:                      # 出流不超过总出流，等比缩减保证守恒
        f = RB / (RI + RG)
        RI, RG = RI * f, RG * f
    RS = max(RB - RI - RG, 0.0)
    S_raw = S + R_perm - RB
    S_new = min(max(S_raw, 0.0), SM)
    RS = RS + max(S_raw - SM, 0.0)        # 溢出补回地表径流，保证水量守恒
    return RS, RI, RG, S_new
