from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.db import connect, write_txn
from app.services.common import (
    ConflictError,
    StepFault,
    device_gate,
    maybe_inject_step_fault,
    now_iso,
    row_to_dict,
)

router = APIRouter(tags=["拨表轨"])


@router.get("/拨表")
def list_steps():
    conn = connect()
    try:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM step_runs ORDER BY id DESC").fetchall()]
    finally:
        conn.close()


def _record_failed_step(conn, ticket, before: int, after: int, reason: str):
    """半截拨表：落失败拨表行，设备退回冲突前水位，单标已回滚。"""
    conn.execute(
        "UPDATE devices SET local_ms=?, sync_state=? WHERE id=?",
        (before, "空闲", ticket["device_id"]),
    )
    conn.execute(
        "UPDATE sync_tickets SET status=?, closed_at=?, detail=? WHERE id=?",
        ("已回滚", now_iso(), (ticket["detail"] or "") + f" | 拨表中途失败:{reason}", ticket["id"]),
    )
    conn.execute(
        "INSERT INTO step_runs(ticket_id, before_ms, after_ms, at, result) VALUES (?,?,?,?,?)",
        (ticket["id"], before, after, now_iso(), f"失败:{reason}"),
    )


@router.post("/拨表/{ticket_id}")
def run_step(ticket_id: int):
    conn = connect()
    try:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")

        # 设备闸：同设备上的拨表与写戳串行；整段拨表在此锁内完成或整段回退。
        with device_gate(t["device_id"]):
            try:
                # 水位读取、守卫、写钟、落拨表行、投影都在同一 IMMEDIATE 事务里：
                # before_ms 就是写钟那一刻的本地钟，不会被别的进程插队改掉；失败整段回滚。
                with write_txn(conn):
                    t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
                    if t["status"] != "在途":
                        raise HTTPException(409, "校时单不在途")
                    if t["mode"] != "步进":
                        raise ConflictError("本单不是步进模式；缓变单误走拨表闸，拒绝")
                    # 拨表单次：已落库的拨表不得重拨，否则 before 水位会被二次拨表改写。
                    if conn.execute(
                        "SELECT 1 FROM step_runs WHERE ticket_id=? AND result='步进完成' LIMIT 1",
                        (ticket_id,),
                    ).fetchone():
                        raise ConflictError("本单拨表已落库，不得重复拨表")

                    d = conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone()
                    before = d["local_ms"]
                    after = t["target_ms"]
                    conn.execute("UPDATE devices SET local_ms=?, drift_ppm=? WHERE id=?", (after, 0, d["id"]))
                    maybe_inject_step_fault()
                    cur = conn.execute(
                        "INSERT INTO step_runs(ticket_id, before_ms, after_ms, at, result) VALUES (?,?,?,?,?)",
                        (ticket_id, before, after, now_iso(), "步进完成"),
                    )
                    conn.execute(
                        "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                        ("拨表", cur.lastrowid, f"单{ticket_id} 前{before}->后{after}", now_iso()),
                    )
                return row_to_dict(
                    conn.execute("SELECT * FROM step_runs WHERE id=?", (cur.lastrowid,)).fetchone()
                )
            except StepFault as exc:
                # 注入故障：整段回滚后再落一条失败拨表行，设备退回拨前水位。
                with write_txn(conn):
                    _record_failed_step(conn, t, before, after, "注入故障")
                raise ConflictError(f"拨表中途失败，已退回冲突前水位 {before}ms：{exc}")
    finally:
        conn.close()
