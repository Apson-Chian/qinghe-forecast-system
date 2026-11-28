# -*- coding: utf-8 -*-
"""契约一致性测试：实现导出的 openapi.json 必须覆盖 docs 契约的全部路径与方法。"""
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[3]
DOCS = REPO / "docs"


def _contract_paths(file):
    spec = yaml.safe_load((DOCS / file).read_text(encoding="utf-8"))
    return {(p, m.upper()) for p, ms in spec["paths"].items() for m in ms}


def test_app_contract(client):
    assert yaml.safe_load((DOCS/'openapi.yaml').read_text()) == client.get('/openapi.json').json()


def test_model_contract():
    import importlib.util
    module_path=REPO/'scripts'/'export_contracts.py'
    spec=importlib.util.spec_from_file_location('export_contracts',module_path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    assert yaml.safe_load((DOCS/'openapi-model.yaml').read_text()) == module.exported('model')
