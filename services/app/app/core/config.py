# -*- coding: utf-8 -*-
"""配置加载：config/settings.yaml 为唯一参数来源，环境变量 QH_* 可覆盖。

覆盖规则：QH_<SECTION>_<KEY>（大写），如 QH_APP_PORT=9000、
QH_MODEL_SERVICE_URL=http://model:8001、QH_DATA_PACKAGE_DIR=/data。
"""
import os
import json
from functools import lru_cache
from pathlib import Path

import yaml

def _find_repo_root() -> Path:
    """向上查找含 config/settings.yaml 的目录；源码树与容器布局均适用。"""
    here = Path(__file__).resolve().parent
    for p in (here, *here.parents):
        if (p / "config" / "settings.yaml").exists():
            return p
    return here.parents[3]


REPO_ROOT = _find_repo_root()
SETTINGS_PATH = REPO_ROOT / "config" / "settings.yaml"

_CAST = {"port": int, "timeout_s": float, "retries": int, "retry_backoff_s": float,
         "tol": float, "dc_gate": float, "enabled": bool, "step_hours": int, "use_station_weights": bool, "event_trigger": bool, "inspection_interval_s": float}



def _cast(key, value, original_value=None):
    # 优先根据 YAML 原始类型识别布尔配置
    if isinstance(original_value, bool) or _CAST.get(key) is bool:
        normalized = str(value).strip().lower()

        if normalized in ("1", "true", "yes", "on"):
            return True

        if normalized in ("0", "false", "no", "off"):
            return False

        raise ValueError(
            f"Invalid boolean value for {key}: {value!r}. "
            "Expected true/false, 1/0, yes/no, or on/off."
        )

    # 保留原有数字及其他显式类型转换规则
    if key in _CAST:
        t = _CAST[key]
        return t(value)

    return value



@lru_cache(maxsize=None)
def get_settings() -> dict:
    cfg = yaml.safe_load(SETTINGS_PATH.read_text(encoding="utf-8"))
    for section, body in cfg.items():
        if not isinstance(body, dict):
            continue
        for key in list(body):
            env = f"QH_{section.upper()}_{key.upper()}"

            if env in os.environ:
                original_value = body[key]

                if isinstance(original_value, (dict, list)):
                    body[key] = yaml.safe_load(os.environ[env])
                else:
                    body[key] = _cast(
                        key,
                        os.environ[env],
                        original_value
                    )

    if "QH_AUTH_TOKENS" in os.environ:
        cfg["auth"]["tokens"] = json.loads(os.environ["QH_AUTH_TOKENS"])

    return cfg



def reload_settings() -> dict:
    get_settings.cache_clear()
    return get_settings()
