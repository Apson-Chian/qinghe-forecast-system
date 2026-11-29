
# -*- coding: utf-8 -*-
"""契约一致性测试：实现导出的 openapi.json 必须覆盖 docs 契约的全部路径与方法。"""

from pathlib import Path

import yaml


REPO = Path(__file__).resolve().parents[3]
DOCS = REPO / "docs"


def _contract_paths(file):
    spec = yaml.safe_load(
        (DOCS / file).read_text(encoding="utf-8")
    )
    return {
        (path, method.upper())
        for path, methods in spec["paths"].items()
        for method in methods
    }


def test_app_contract(client):
    expected = yaml.safe_load(
        (DOCS / "openapi.yaml").read_text(encoding="utf-8")
    )

    actual = client.get("/openapi.json").json()

    assert expected == actual


def test_model_contract():
    import importlib.util

    module_path = REPO / "scripts" / "export_contracts.py"

    spec = importlib.util.spec_from_file_location(
        "export_contracts", module_path
    )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    expected = yaml.safe_load(
        (DOCS / "openapi-model.yaml").read_text(encoding="utf-8")
    )

    actual = module.exported("model")

    assert expected == actual
