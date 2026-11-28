# -*- coding: utf-8 -*-
"""参数定义、读取与向量互转。"""
import csv

# 模型参数表（16 个）
PARAM_NAMES = ["K", "WUM", "WLM", "WDM", "C", "B", "IM",
               "SM", "EX", "KI", "KG", "CS", "CI", "CG", "KE", "X"]

# 流域与时段常量
F_BASIN = 2000.0                  # 流域面积 (km²)
DT_H = 6.0                        # 时段长 (h)
U_CONV = F_BASIN / (3.6 * DT_H)   # 换算系数 ≈ 92.6 (m³/s)/(mm/6h)


def load_params(path):
    """从 CSV（含“参数”“参数值”两列）读取参数字典。"""
    prm = {}
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            name = row["参数"].strip()
            if name in PARAM_NAMES:
                prm[name] = float(row["参数值"])
    missing = [k for k in PARAM_NAMES if k not in prm]
    if missing:
        raise ValueError(f"参数文件缺少参数: {missing}")
    return prm


def parse_bounds(path):
    """解析参数文件“参考范围”列（如 0.7~1.1），返回 [(lo, hi), ...]。"""
    bounds = {}
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            name = row["参数"].strip()
            if name in PARAM_NAMES:
                lo, hi = row["参考范围"].split("~")
                bounds[name] = (float(lo), float(hi))
    return [bounds[n] for n in PARAM_NAMES]


def dict_to_vec(prm):
    return [prm[n] for n in PARAM_NAMES]


def vec_to_dict(vec):
    return dict(zip(PARAM_NAMES, (float(v) for v in vec)))
