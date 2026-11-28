# -*- coding: utf-8 -*-
"""环节四：汇流与河道演算。三水源均为线性水库（CS/CI/CG），
流域总出流经马斯京根法（KE, X）演算至出口断面。"""
import numpy as np

from .params import U_CONV, DT_H


def linear_reservoir(I, C, Q0, u_conv=U_CONV):
    """单一线性水库消退：Q(t) = C·Q(t-1) + (1-C)·U·I(t)，I 为 mm/时段。"""
    n = len(I)
    Q = np.zeros(n)
    q = Q0
    for t in range(n):
        q = C * q + (1.0 - C) * u_conv * I[t]
        Q[t] = q
    return Q


def route(RS_s, RI, RG, QS0, QI0, QG0, prm, u_conv=U_CONV):
    """三水源并行线性水库汇流，返回 (QS, QI, QG)，单位 m³/s。"""
    return (linear_reservoir(RS_s, prm["CS"], QS0, u_conv),
            linear_reservoir(RI, prm["CI"], QI0, u_conv),
            linear_reservoir(RG, prm["CG"], QG0, u_conv))


def muskingum(I, KE, x, dt_h=DT_H):
    """马斯京根河道演算：KE 为河段传播时间(h)，x 为楔蓄权重(0~0.5)。"""
    den = KE - KE * x + 0.5 * dt_h
    C0 = (0.5 * dt_h - KE * x) / den
    C1 = (0.5 * dt_h + KE * x) / den
    C2 = (KE - KE * x - 0.5 * dt_h) / den
    O = np.zeros(len(I))
    O[0] = I[0]
    for t in range(1, len(I)):
        O[t] = C0 * I[t] + C1 * I[t - 1] + C2 * O[t - 1]
    return O
