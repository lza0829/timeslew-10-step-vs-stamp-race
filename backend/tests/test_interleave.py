from __future__ import annotations

import threading

import httpx
import pytest


def _open_step(client, dev=1, offset=1250):
    client.patch("/api/源钟/2", json={"offset_ms": offset})
    t = client.post("/api/校时单", json={"device_id": dev, "source_id": 2, "mode": "步进"}).json()
    return t, client.get(f"/api/设备/{dev}").json()["local_ms"], t["target_ms"]


def _stamp(client, dev=1, capture=None):
    body = {"device_id": dev, "payload": "事件"}
    if capture:
        body["capture"] = capture
    return client.post("/api/写戳", json=body)


# ── 拨戳交错：拨后臂在拨表未落库前不得抢先落一个「拨后戳」 ──────────────
def test_arm_after_waits_for_step_then_matches_after(client):
    t, before, after = _open_step(client)
    # 起一个拨表线程，紧随其后写「拨后」戳
    th = threading.Thread(target=lambda: client.post(f"/api/拨表/{t['id']}"))
    th.start()
    r = _stamp(client, capture="拨后")
    th.join(timeout=10)
    assert r.status_code == 200, r.text
    assert r.json()["stamp_ms"] == after


def test_arm_after_rejects_when_step_never_lands(client):
    """拨表未落库且不回：拒绝写拨后戳，不留错账。"""
    t, before, after = _open_step(client)
    r = _stamp(client, capture="拨后")
    assert r.status_code == 409, r.text
    assert client.get("/api/写戳").json() == []
    assert client.get("/api/设备/1").json()["local_ms"] == before


# ── 拨戳半截：注入故障，整段退回冲突前水位 ───────────────────────────
def test_half_step_injection_returns_to_pre_watermark(client, monkeypatch):
    monkeypatch.setenv("TIMESLEW_FAULT_STEP", "1")
    t, before, after = _open_step(client)
    r = client.post(f"/api/拨表/{t['id']}")
    assert r.status_code == 409, r.text
    assert client.get("/api/设备/1").json()["local_ms"] == before, "半截拨表未退回冲突前水位"
    ticket = [x for x in client.get("/api/校时单").json() if x["id"] == t["id"]][0]
    assert ticket["status"] == "已回滚"
    steps = client.get("/api/拨表").json()
    assert len(steps) == 1 and steps[0]["result"].startswith("失败")

    monkeypatch.delenv("TIMESLEW_FAULT_STEP")
    # 半截之后：拨前口径仍能读到 before；拨后口径拒绝
    assert _stamp(client, capture="拨前").json()["stamp_ms"] == before
    assert _stamp(client, capture="拨后").status_code == 409


def test_rollback_unstepped_restores_pre_watermark(client):
    t, before, after = _open_step(client)
    client.post(f"/api/校时单/{t['id']}/失败回滚")
    assert client.get("/api/设备/1").json()["local_ms"] == before


def test_rollback_after_committed_step_refused(client):
    t, before, after = _open_step(client)
    client.post(f"/api/拨表/{t['id']}")
    r = client.post(f"/api/校时单/{t['id']}/失败回滚")
    assert r.status_code == 409
    assert client.get("/api/设备/1").json()["local_ms"] == after


# ── 缓变单误走本闸须拒 ───────────────────────────────────────────────
@pytest.mark.parametrize("capture", ["拨后", "拨前", None])
def test_slew_ticket_rejected_at_step_gate(client, capture):
    # 默认钟规 跟新钟 → 拨后臂
    t = client.post("/api/校时单", json={"device_id": 1, "source_id": 2, "mode": "缓变"}).json()
    r = _stamp(client, capture=capture)
    assert r.status_code == 409, r.text
    assert "缓变" in r.json()["detail"]
    # 拨表钮也拒（步进闸不放缓变单）
    assert client.post(f"/api/拨表/{t['id']}").status_code == 409
    # 显式旁读是逃生口，不属本闸
    side = _stamp(client, capture="旁读")
    assert side.status_code == 200
    assert side.json()["capture_arm"] == "旁读"


def test_slew_step_does_not_consume_before_watermark(client):
    """缓变别把拨前/拨后口径当通用钟读用。"""
    client.post("/api/校时单", json={"device_id": 1, "source_id": 2, "mode": "缓变"})
    assert _stamp(client, capture="拨前").status_code == 409
    assert _stamp(client, capture="拨后").status_code == 409
    assert client.get("/api/写戳").json() == []


# ── 两序同时落：真服务器并发，成功戳只能落在选定捕获臂 ───────────────
def test_both_arms_simultaneous_real_server(server):
    before = httpx.get(server + "/api/设备/1").json()["local_ms"]
    httpx.patch(server + "/api/源钟/2", json={"offset_ms": 1250})
    t = httpx.post(server + "/api/校时单", json={"device_id": 1, "source_id": 2, "mode": "步进"}).json()
    after = t["target_ms"]

    results = {}

    def step():
        results["step"] = httpx.post(f"{server}/api/拨表/{t['id']}", timeout=10).json()

    def stamp(arm, key):
        def run():
            results[key] = httpx.post(
                server + "/api/写戳", json={"device_id": 1, "capture": arm, "payload": key}, timeout=10
            )

        return run

    threads = [
        threading.Thread(target=stamp("拨前", "pre")),
        threading.Thread(target=stamp("拨后", "post")),
        threading.Thread(target=step),
        threading.Thread(target=stamp("拨后", "post2")),
    ]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=15)

    assert results["step"]["after_ms"] == after
    assert results["pre"].status_code == 200
    assert results["pre"].json()["stamp_ms"] == before
    for key in ("post", "post2"):
        assert results[key].status_code == 200, results[key].text
        assert results[key].json()["stamp_ms"] == after, "拨后臂落到了非 after 值"
    assert httpx.get(server + "/api/设备/1").json()["local_ms"] == after
    # 读侧复核：每条成功戳结论都为一致
    align = httpx.get(server + "/api/对读").json()
    for cell in align["拨戳格"]:
        assert cell["结论"] == "一致", cell


def test_step_first_then_stamp_real_server(server):
    before = httpx.get(server + "/api/设备/1").json()["local_ms"]
    httpx.patch(server + "/api/源钟/2", json={"offset_ms": 900})
    t = httpx.post(server + "/api/校时单", json={"device_id": 1, "source_id": 2, "mode": "步进"}).json()
    st = httpx.post(f"{server}/api/拨表/{t['id']}").json()
    s = httpx.post(server + "/api/写戳", json={"device_id": 1, "capture": "拨前"}).json()
    assert s["stamp_ms"] == st["before_ms"] == before
    # 拨成后旧戳不被回写
    items = httpx.get(server + "/api/写戳").json()
    assert [x["stamp_ms"] for x in items if x["id"] == s["id"]] == [before]


def test_stamp_first_then_step_real_server(server):
    httpx.patch(server + "/api/源钟/2", json={"offset_ms": 700})
    t = httpx.post(server + "/api/校时单", json={"device_id": 2, "source_id": 2, "mode": "步进"}).json()
    local = httpx.get(server + "/api/设备/2").json()["local_ms"]
    s = httpx.post(server + "/api/写戳", json={"device_id": 2, "capture": "拨前"}).json()
    st = httpx.post(f"{server}/api/拨表/{t['id']}").json()
    assert s["stamp_ms"] == local == st["before_ms"]
    assert httpx.get(f"{server}/api/设备/2").json()["local_ms"] == st["after_ms"]
    # 详情同屏对齐
    detail = httpx.get(f"{server}/api/写戳/{s['id']}").json()
    assert detail["拨表"]["before_ms"] == local
    assert detail["拨表"]["after_ms"] == st["after_ms"]
