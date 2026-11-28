
# -*- coding: utf-8 -*-
"""环境变量覆盖配置的回归测试。"""

import pytest

from app.core.config import get_settings, reload_settings


@pytest.fixture(autouse=True)
def clear_settings_cache():
    """每个测试前后清理配置缓存。"""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("false", False),
        ("true", True),
        ("0", False),
        ("1", True),
        ("off", False),
        ("on", True),
        ("no", False),
        ("yes", True),
        (" FALSE ", False),
        (" YES ", True),
    ],
)
def test_qc_check_order_boolean_overrides(
    monkeypatch, raw_value, expected
):
    monkeypatch.setenv("QH_QC_CHECK_ORDER", raw_value)

    settings = reload_settings()
    actual = settings["qc"]["check_order"]

    assert actual is expected
    assert isinstance(actual, bool)


def test_scheduler_enabled_boolean_override(monkeypatch):
    monkeypatch.setenv("QH_SCHEDULER_ENABLED", "false")

    settings = reload_settings()

    assert settings["scheduler"]["enabled"] is False
    assert isinstance(settings["scheduler"]["enabled"], bool)


def test_numeric_override_remains_integer(monkeypatch):
    monkeypatch.setenv("QH_MODEL_SERVICE_RETRIES", "2")

    settings = reload_settings()

    assert settings["model_service"]["retries"] == 2
    assert type(settings["model_service"]["retries"]) is int


def test_string_override_preserves_value(monkeypatch):
    expected = "data/custom-package"

    monkeypatch.setenv("QH_DATA_PACKAGE_DIR", expected)

    settings = reload_settings()

    assert settings["data"]["package_dir"] == expected
    assert isinstance(settings["data"]["package_dir"], str)


def test_list_override(monkeypatch):
    monkeypatch.setenv(
        "QH_DATA_EVENTS",
        "[event1, event3]"
    )

    settings = reload_settings()

    assert settings["data"]["events"] == ["event1", "event3"]


def test_dict_override(monkeypatch):
    monkeypatch.setenv(
        "QH_QC_BOUNDS",
        "{p_mm: [0, 100], em_mm: [0, 20]}"
    )

    settings = reload_settings()

    assert settings["qc"]["bounds"] == {
        "p_mm": [0, 100],
        "em_mm": [0, 20],
    }


def test_auth_tokens_json_override(monkeypatch):
    monkeypatch.setenv(
        "QH_AUTH_TOKENS",
        '{"test-key": {"actor": "tester", "role": "manager"}}'
    )

    settings = reload_settings()

    assert settings["auth"]["tokens"] == {
        "test-key": {
            "actor": "tester",
            "role": "manager",
        }
    }


def test_invalid_boolean_override_raises_error(monkeypatch):
    monkeypatch.setenv("QH_QC_CHECK_ORDER", "maybe")

    with pytest.raises(ValueError, match="Invalid boolean value"):
        reload_settings()
