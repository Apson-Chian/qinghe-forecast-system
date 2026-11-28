# -*- coding: utf-8 -*-
"""留痕纪律测试：append-only 表无 UPDATE/DELETE 路径；快照内容寻址可复用。"""
import re
from pathlib import Path

from app.core.storage import Storage

SOURCE = Path(__file__).resolve().parents[1] / "app" / "core" / "storage.py"
APPEND_ONLY = ["input_snapshots", "audit_log", "forecast_series"]


def test_no_update_delete_on_append_only_tables():
    text = SOURCE.read_text(encoding="utf-8")
    for stmt in ("UPDATE", "DELETE FROM"):
        for m in re.finditer(stmt + r"\s+(\w+)", text):
            assert m.group(1) not in APPEND_ONLY, \
                f"append-only 表 {m.group(1)} 出现了 {stmt} 路径"


def test_snapshot_content_addressed(tmp_path):
    st = Storage(tmp_path / "t.db")
    payload = {"p_mm": [1.0, 2.0], "params": {"K": 0.7}}
    id1 = st.insert_snapshot(1, "sha-a", payload)
    id2 = st.insert_snapshot(2, "sha-a", payload)
    assert id1 == id2
    assert st.get_snapshot("sha-a")["forecast_id"] == 1
    st.close()


def test_audit_append_and_query(tmp_path):
    st = Storage(tmp_path / "t.db")
    st.append_audit("alice", "forecast.create", "forecast#1", {"dc": 0.99})
    st.append_audit("bob", "forecast.issue", "forecast#1")
    rows = st.list_audit(target="forecast#1")
    assert [r["actor"] for r in rows] == ["alice", "bob"]
    st.close()
