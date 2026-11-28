# -*- coding: utf-8 -*-
"""模型服务测试路径：确保 import app 指向 services/model/app。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
