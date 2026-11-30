from __future__ import annotations

# 拨表轨与写戳页对敲：拨表 after 回执 / 写戳 stamp_ms / 设备册现读 / 对读拨戳格
# 四路读数必须互证到同一个捕获口径。


def _open_step(client, dev=1, offset=1250):
    client.patch("/api/源钟/2", json={"offset_ms": offset})
    t = client.post("/api/校时单", json={"device_id": dev, "source_id": 2, "mode": "步进"}).json()
    return t, client.get(f"/api/设备/{dev}").json()["local_ms"], t["target_ms"]


def test_after_receipt_matches_stamp_device_and_align_cell(client):
    t, before, after = _open_step(client)
    st = client.post(f"/api/拨表/{t['id']}").json()
    s = client.post("/api/写戳", json={"device_id": 1, "capture": "拨后"}).json()

    assert st["after_ms"] == after
    assert s["stamp_ms"] == st["after_ms"]
    assert client.get("/api/设备/1").json()["local_ms"] == st["after_ms"]

    align = client.get("/api/对读").json()
    cell = next(c for c in align["拨戳格"] if c["写戳"] == s["id"])
    assert cell["stamp_ms"] == cell["拨后after"] == st["after_ms"]
    assert cell["拨前before"] == st["before_ms"]
    assert cell["结论"] == "一致"
    side = next(d for d in align["设备旁读"] if d["设备"] == 1)
    assert side["拨后after"] == st["after_ms"]
    assert side["读数对齐"] == "一致"


def test_before_arm_align_cell_reads_before_after_step(client):
    t, before, after = _open_step(client, dev=2, offset=-640)
    s = client.post("/api/写戳", json={"device_id": 2, "capture": "拨前"}).json()
    st = client.post(f"/api/拨表/{t['id']}").json()
    align = client.get("/api/对读").json()
    cell = next(c for c in align["拨戳格"] if c["写戳"] == s["id"])
    assert cell["拨前before"] == st["before_ms"] == before
    assert cell["拨后after"] == st["after_ms"]
    assert cell["stamp_ms"] == before
    assert cell["结论"] == "一致"


def test_half_step_readback_reachable_from_stamp_detail_and_device_side(client, monkeypatch):
    """拨表钮与写戳钮同屏：半截回滚后戳值从写戳详情与设备旁读同时可翻。"""
    t, before, after = _open_step(client)
    s = client.post("/api/写戳", json={"device_id": 1, "capture": "拨前"}).json()

    monkeypatch.setenv("TIMESLEW_FAULT_STEP", "1")
    r = client.post(f"/api/拨表/{t['id']}")
    assert r.status_code == 409
    monkeypatch.delenv("TIMESLEW_FAULT_STEP")

    detail = client.get(f"/api/写戳/{s['id']}").json()
    assert detail["设备"]["local_ms"] == before == detail["拨表"]["before_ms"]
    align = client.get("/api/对读").json()
    side = next(d for d in align["设备旁读"] if d["设备"] == 1)
    assert side["本地钟"] == before
    assert side["拨表结果"].startswith("失败")
    assert side["读数对齐"] == "不一致"  # 失败拨表不冒充拨后
    # 该戳仍停在拨前口径，未回改
    assert client.get(f"/api/写戳/{s['id']}").json()["写戳"]["stamp_ms"] == before


def test_stamp_detail_fields_aligned_same_screen(client):
    t, before, after = _open_step(client)
    st = client.post(f"/api/拨表/{t['id']}").json()
    s = client.post("/api/写戳", json={"device_id": 1, "capture": "拨后"}).json()
    d = client.get(f"/api/写戳/{s['id']}").json()
    assert d["写戳"]["capture_arm"] == "拨后"
    assert d["写戳"]["stamp_ms"] == d["拨表"]["after_ms"] == st["after_ms"]
    assert d["口径复核"]["口径"] == "捕获拨后 after_ms"
    assert d["口径复核"]["可复核"] is True
