from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.db import connect, write_txn
from app.services.common import ConflictError, device_gate, now_iso, row_to_dict
from app.services.audit import stamp_verdict

router = APIRouter(tags=["在途写戳"])

# 捕获臂：拨后取拨表回执 after_ms；拨前取拨表回执 before_ms（拨成后禁回写）。
ARM_AFTER = "拨后"
ARM_BEFORE = "拨前"
ARM_SIDE = "旁读"

_FOLLOW_TO_ARM = {"跟新钟": ARM_AFTER, "跟旧钟": ARM_BEFORE}


class StampWrite(BaseModel):
    device_id: int
    payload: str = "业务事件"
    # 可选显式口径：拨后 / 拨前 / 旁读。缺省按钟规 stamp_follow 归一。
    capture: str | None = None


def _open_step_ticket(conn, device_id: int):
    return conn.execute(
        "SELECT * FROM sync_tickets WHERE device_id=? AND status='在途' AND mode='步进' ORDER BY id DESC LIMIT 1",
        (device_id,),
    ).fetchone()


def _latest_step(conn, ticket_id: int | None, device_id: int):
    if ticket_id is not None:
        return conn.execute(
            "SELECT * FROM step_runs WHERE ticket_id=? ORDER BY id DESC LIMIT 1", (ticket_id,)
        ).fetchone()
    return conn.execute(
        """
        SELECT s.* FROM step_runs s JOIN sync_tickets t ON t.id=s.ticket_id
        WHERE t.device_id=? ORDER BY s.id DESC LIMIT 1
        """,
        (device_id,),
    ).fetchone()


class _Pending(Exception):
    """拨后臂：拨表尚未落库，等待其落库再捕获。"""


def _try_capture(conn, device_id: int, arm: str):
    """返回 (stamp_ms, ticket_id, step_run_id, before_ms, after_ms, src)；需等待则抛 _Pending。"""
    open_ticket = _open_step_ticket(conn, device_id)
    ticket_id = open_ticket["id"] if open_ticket else None

    if ticket_id is None:
        # 无在途步进单：看该设备最近一次拨表回执。
        step = _latest_step(conn, None, device_id)
        if step is None:
            raise ConflictError(
                f"无步进拨表水位可捕获（捕获臂={arm}）；如需本地旁读请显式选「旁读」"
            )
        committed = step["result"] == "步进完成"
        if arm == ARM_AFTER:
            if not committed:
                raise ConflictError("最近一次拨表未落库，捕获拨后无 after 可读")
            return step["after_ms"], step["ticket_id"], step["id"], step["before_ms"], step["after_ms"], "拨表回执"
        return step["before_ms"], step["ticket_id"], step["id"], step["before_ms"], step["after_ms"], (
            "拨表回执" if committed else "半截拨表"
        )

    step = _latest_step(conn, ticket_id, device_id)
    if arm == ARM_AFTER and (step is None or step["result"] != "步进完成"):
        # 拨后臂：拨表还没落库。若本单仍在途，交给调用方等拨表落库后重试。
        raise _Pending()

    if step:
        before = step["before_ms"]
    else:
        # 拨表尚未启动：此刻设备 local 就是「拨表启动前的 before local」。
        before = conn.execute("SELECT local_ms FROM devices WHERE id=?", (device_id,)).fetchone()["local_ms"]
    after = step["after_ms"] if step else open_ticket["target_ms"]
    step_id = step["id"] if step else None
    if arm == ARM_AFTER:
        return after, ticket_id, step_id, before, after, "拨表回执"
    src = "拨表回执" if step else "单水位"
    return before, ticket_id, step_id, before, after, src


@router.get("/写戳")
def list_stamps():
    conn = connect()
    try:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM write_stamps ORDER BY id DESC").fetchall()]
    finally:
        conn.close()


@router.get("/写戳/{stamp_id}")
def stamp_detail(stamp_id: int):
    """写戳详情：审计行 + 同屏对齐的拨表 before/after + 口径复核。"""
    conn = connect()
    try:
        s = conn.execute("SELECT * FROM write_stamps WHERE id=?", (stamp_id,)).fetchone()
        if not s:
            raise HTTPException(404, "写戳不存在")
        step = None
        if s["step_run_id"] is not None:
            step = conn.execute("SELECT * FROM step_runs WHERE id=?", (s["step_run_id"],)).fetchone()
        if step is None and s["ticket_id"] is not None:
            # 戳先拨后：审计行未绑定拨表，读侧按本单最新拨表对齐（只读，不回写该行）。
            step = conn.execute(
                "SELECT * FROM step_runs WHERE ticket_id=? ORDER BY id DESC LIMIT 1", (s["ticket_id"],)
            ).fetchone()
        device = conn.execute("SELECT * FROM devices WHERE id=?", (s["device_id"],)).fetchone()
        return {
            "写戳": row_to_dict(s),
            "拨表": row_to_dict(step),
            "设备": row_to_dict(device),
            "口径复核": stamp_verdict(row_to_dict(s), row_to_dict(step) if step else None),
        }
    finally:
        conn.close()


@router.post("/写戳")
def write_stamp(body: StampWrite):
    conn = connect()
    try:
        d = conn.execute("SELECT * FROM devices WHERE id=?", (body.device_id,)).fetchone()
        if not d:
            raise HTTPException(404, "设备不存在")
        rules = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()

        if body.capture is not None:
            arm = body.capture
            if arm not in (ARM_AFTER, ARM_BEFORE, ARM_SIDE):
                raise HTTPException(400, "capture 只能是 拨后 / 拨前 / 旁读")
            follow = body.capture
        else:
            follow = rules["stamp_follow"]
            arm = _FOLLOW_TO_ARM.get(follow)
            if arm is None:
                raise HTTPException(400, f"未知写戳跟随口径：{follow}")

        deadline = time.monotonic() + 3.0
        while True:
            if arm == ARM_SIDE:
                with device_gate(body.device_id):
                    with write_txn(conn):
                        local = conn.execute(
                            "SELECT local_ms FROM devices WHERE id=?", (body.device_id,)
                        ).fetchone()["local_ms"]
                        cur = conn.execute(
                            """
                            INSERT INTO write_stamps(device_id, ticket_id, stamp_ms, follow, capture_arm,
                                                     capture_src, step_run_id, before_ms, after_ms, at, payload)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?)
                            """,
                            (body.device_id, None, local, "旁读", ARM_SIDE, "设备册旁读", None, None, None,
                             now_iso(), body.payload),
                        )
                    return row_to_dict(conn.execute("SELECT * FROM write_stamps WHERE id=?", (cur.lastrowid,)).fetchone())

            with device_gate(body.device_id):
                # 捕获与落库同一 IMMEDIATE 事务：读到的水位即写入的水位，
                # 中间不会插进拨表（跨进程亦然）。拨后臂未落库则回滚等待。
                with write_txn(conn):
                    if arm in (ARM_AFTER, ARM_BEFORE):
                        places = {t["mode"] for t in conn.execute(
                            "SELECT mode FROM sync_tickets WHERE device_id=? AND status='在途'", (body.device_id,)
                        ).fetchall()}
                        if "缓变" in places:
                            raise ConflictError(
                                f"缓变单误走拨戳闸：本轮只接受步进单的{arm}口径；缓变剩余收口另立"
                            )
                    try:
                        stamp_ms, ticket_id, step_id, before, after, src = _try_capture(conn, body.device_id, arm)
                    except _Pending:
                        pending = True
                    else:
                        pending = False
                        cur = conn.execute(
                            """
                            INSERT INTO write_stamps(device_id, ticket_id, stamp_ms, follow, capture_arm,
                                                     capture_src, step_run_id, before_ms, after_ms, at, payload)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?)
                            """,
                            (body.device_id, ticket_id, stamp_ms, follow, arm, src, step_id, before, after,
                             now_iso(), body.payload),
                        )
                if not pending:
                    return row_to_dict(conn.execute("SELECT * FROM write_stamps WHERE id=?", (cur.lastrowid,)).fetchone())
            if time.monotonic() >= deadline:
                raise ConflictError("捕获拨后：拨表尚未落库，拒绝写戳（避免先落一个拨后戳）")
            time.sleep(0.02)
    finally:
        conn.close()
