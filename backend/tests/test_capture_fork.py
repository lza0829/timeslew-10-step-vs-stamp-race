from __future__ import annotations

# 捕获口径分叉断言：
#   捕获拨后 after_ms  → 成功戳 stamp_ms == after_ms
#   捕获拨前 before local → 成功戳 stamp_ms == before_ms，且拨成后该行不被回改
# 两侧读数相反：同一「拨表与写戳时间窗重叠」夹具下，拨前/拨后戳不能都指向同一个数。

import sqlite3

import pytest

from app.db import db


def _open_step(client, dev=1, offset=1250):
    client.patch("/api/源钟/2", json={"offset_ms": offset})
    t = client.post("/api/校时单", json={"device_id": dev, "source_id": 2, "mode": "步进"}).json()
    devrow = client.get(f"/api/设备/{dev}").json()
    return t, devrow["local_ms"], t["target_ms"]


def _stamp(client, dev=1, capture=None, payload="事件"):
    body = {"device_id": dev, "payload": payload}
    if capture is not None:
        body["capture"] = capture
    return client.post("/api/写戳", json=body)


def test_arm_after_before_step_captures_after(client):
    """拨先戳后：捕获拨后 → stamp_ms == after_ms。"""
    t, before, after = _open_step(client)
    st = client.post(f"/api/拨表/{t['id']}").json()
    assert st["before_ms"] == before and st["after_ms"] == after
    r = _stamp(client, capture="拨后")
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["stamp_ms"] == after
    assert s["capture_arm"] == "拨后"
    assert s["step_run_id"] == st["id"]
    assert s["before_ms"] == before and s["after_ms"] == after


def test_arm_before_before_step_captures_before_and_never_rewritten(client):
    """戳先拨后（捕获拨前）：stamp_ms == before local；拨表完成后该行不被回改。"""
    t, before, after = _open_step(client)
    r = _stamp(client, capture="拨前")
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["stamp_ms"] == before
    assert s["capture_arm"] == "拨前"

    client.post(f"/api/拨表/{t['id']}")
    again = client.get("/api/写戳").json()
    row = next(x for x in again if x["id"] == s["id"])
    assert row["stamp_ms"] == before, "拨成后拨前口径的戳被回写"


def test_arms_read_opposite_under_overlapping_window(client):
    """同一时间窗重叠夹具：拨前/拨后两侧读数相反。"""
    t, before, after = _open_step(client)
    client.post(f"/api/拨表/{t['id']}")
    a = _stamp(client, capture="拨前").json()
    b = _stamp(client, capture="拨后").json()
    assert a["stamp_ms"] == before
    assert b["stamp_ms"] == after
    assert a["stamp_ms"] != b["stamp_ms"]
    assert (a["before_ms"], a["after_ms"]) == (b["before_ms"], b["after_ms"])


def test_stamp_arm_immutable_after_write(client):
    """审计行冻结：直接改 stamp_ms 被触发器拒绝。"""
    t, before, after = _open_step(client)
    client.post(f"/api/拨表/{t['id']}")
    s = _stamp(client, capture="拨后").json()
    with pytest.raises(sqlite3.IntegrityError):
        with db() as conn:
            conn.execute("UPDATE write_stamps SET stamp_ms=? WHERE id=?", (before, s["id"]))
    assert client.get(f"/api/写戳/{s['id']}").json()["写戳"]["stamp_ms"] == after


def test_capture_arm_readback_in_detail(client):
    """写戳详情同屏对齐拨表 before/after，口径可复核。"""
    t, before, after = _open_step(client)
    st = client.post(f"/api/拨表/{t['id']}").json()
    s = _stamp(client, capture="拨后").json()
    detail = client.get(f"/api/写戳/{s['id']}").json()
    assert detail["拨表"]["before_ms"] == before
    assert detail["拨表"]["after_ms"] == after
    assert detail["口径复核"]["结论"] == "一致"
    assert detail["口径复核"]["期望"] == after


def test_arm_without_any_step_watermark_refused(client):
    """无任何拨表水位时，拨前/拨后口径都拒绝，指向显式旁读。"""
    r = client.post("/api/写戳", json={"device_id": 1, "capture": "拨后"})
    assert r.status_code == 409
    assert "旁读" in r.json()["detail"]
    r2 = client.post("/api/写戳", json={"device_id": 1, "capture": "拨前"})
    assert r2.status_code == 409


def test_ticket_detail_alignment_same_screen(client):
    """校时单详情：拨表回执与写戳口径同屏可复核。"""
    t, before, after = _open_step(client)
    client.post(f"/api/拨表/{t['id']}")
    s = client.post("/api/写戳", json={"device_id": 1, "capture": "拨后"}).json()
    d = client.get(f"/api/校时单/{t['id']}").json()
    assert d["拨表"][-1]["after_ms"] == after
    assert d["冲突前水位"] == before
    row = next(w for w in d["写戳"] if w["审计行"]["id"] == s["id"])
    assert row["口径复核"]["结论"] == "一致"
    assert row["审计行"]["stamp_ms"] == d["拨表"][-1]["after_ms"]


def test_step_is_single_shot(client):
    """同一单不得重复拨表；否则 before 水位被二次拨表改写，拨前口径错账。"""
    t, before, after = _open_step(client)
    assert client.post(f"/api/拨表/{t['id']}").status_code == 200
    second = client.post(f"/api/拨表/{t['id']}")
    assert second.status_code == 409, second.text
    s = client.post("/api/写戳", json={"device_id": 1, "capture": "拨前"}).json()
    assert s["stamp_ms"] == before, "重复拨表把 before 水位改掉了"
    assert client.get(f"/api/写戳/{s['id']}").json()["口径复核"]["结论"] == "一致"


def test_verdict_flags_drift_between_stamp_and_step(client):
    """设备在「写戳」与「拨表」之间漂了：拨前戳的冻结水位与同屏拨表不符，结论须为冲突而非自证一致。"""
    t, before, after = _open_step(client)
    s = client.post("/api/写戳", json={"device_id": 1, "capture": "拨前"}).json()
    assert s["stamp_ms"] == before
    # 拨表启动前，设备被挪了 100ms
    client.patch("/api/设备/1", json={"local_ms": before + 100})
    st = client.post(f"/api/拨表/{t['id']}").json()
    assert st["before_ms"] == before + 100
    d = client.get(f"/api/写戳/{s['id']}").json()
    assert d["口径复核"]["期望"] == before + 100
    assert d["口径复核"]["结论"] == "冲突", d["口径复核"]
    assert d["口径复核"]["说明"], "漂移须有可读说明"
