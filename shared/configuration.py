"""仓库相对配置，容器与本地采用相同路径约定。"""
import os
from pathlib import Path
from functools import lru_cache
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]

@lru_cache(maxsize=1)
def runtime_settings():
    return yaml.safe_load((REPO_ROOT / 'config/settings.yaml').read_text(encoding='utf-8'))
