from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import db
from app.services.audit import stamp_verdict
from app.services.common import now_iso, row_to_dict

router = APIRouter(tags=["校时单"])


class OpenSync(BaseModel):
    device_id: int
    source_id: int
    mode: str = Field(description="步进 或 缓变")


@router.get("/校时单")
def list_tickets():
    with db() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM sync_tickets ORDER BY id DESC").fetchall()]


@router.get("/校时单/{ticket_id}")
def ticket_detail(ticket_id: int):
    """校时单详情：拨表回执 + 本单写戳各自捕获口径同屏，供逐笔复核。"""
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        steps = [row_to_dict(r) for r in conn.execute(
            "SELECT * FROM step_runs WHERE ticket_id=? ORDER BY id", (ticket_id,)
        ).fetchall()]
        stamps = [row_to_dict(r) for r in conn.execute(
            "SELECT * FROM write_stamps WHERE ticket_id=? ORDER BY id", (ticket_id,)
        ).fetchall()]
        device = row_to_dict(conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone())
        step_by_id = {s["id"]: s for s in steps}
        # 戳先拨后未绑拨表时，按本单最新拨表对齐。
        latest = max(steps, key=lambda s: s["id"]) if steps else None
        return {
            "校时单": row_to_dict(t),
            "拨表": steps,
            "写戳": [
                {"审计行": s, "口径复核": stamp_verdict(s, step_by_id.get(s.get("step_run_id")) or latest)}
                for s in stamps
            ],
            "设备": device,
            "冲突前水位": t["pre_local_ms"],
        }


@router.post("/校时单")
def open_ticket(body: OpenSync):
    if body.mode not in ("步进", "缓变"):
        raise HTTPException(400, "mode 只能是 步进 或 缓变")
    with db() as conn:
        device = conn.execute("SELECT * FROM devices WHERE id=?", (body.device_id,)).fetchone()
        source = conn.execute("SELECT * FROM sources WHERE id=?", (body.source_id,)).fetchone()
        if not device or not source:
            raise HTTPException(404, "设备或源钟不存在")
        if not source["reachable"]:
            raise HTTPException(409, "源钟不可达")
        open_n = conn.execute(
            "SELECT COUNT(*) AS c FROM sync_tickets WHERE device_id=? AND status='在途'",
            (body.device_id,),
        ).fetchone()["c"]
        if open_n:
            raise HTTPException(409, "该设备已有在途校时单")
        # 目标钟：本地钟按源钟偏移拉齐（源钟 offset 表示「本地相对源」的改正量）
        target = device["local_ms"] + source["offset_ms"]
        cur = conn.execute(
            """
            INSERT INTO sync_tickets(device_id, source_id, mode, status, target_ms, locked_offset_ms,
                                     pre_local_ms, opened_at, detail)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                body.device_id,
                body.source_id,
                body.mode,
                "在途",
                target,
                source["offset_ms"],
                device["local_ms"],
                now_iso(),
                f"开单模式={body.mode}",
            ),
        )
        tid = cur.lastrowid
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("校时中", body.device_id))
        conn.execute(
            "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("校时单", tid, f"在途/{body.mode}/目标{target}", now_iso()),
        )
        return row_to_dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (tid,)).fetchone())


@router.post("/校时单/{ticket_id}/收口")
def close_ticket(ticket_id: int):
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "校时单不在途")
        conn.execute(
            "UPDATE sync_tickets SET status=?, closed_at=? WHERE id=?",
            ("已收口", now_iso(), ticket_id),
        )
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("空闲", t["device_id"]))
        return row_to_dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())


@router.post("/校时单/{ticket_id}/失败回滚")
def rollback_ticket(ticket_id: int):
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "仅在途单可回滚")
        done = conn.execute(
            "SELECT 1 FROM step_runs WHERE ticket_id=? AND result='步进完成' LIMIT 1", (ticket_id,)
        ).fetchone()
        if done:
            raise HTTPException(409, "本单拨表已落库；拨后读数不得回退（与拨前口径同禁回写）")
        # 未拨成的单：设备退回开单时的冲突前水位，读数回到拨表前。
        pre = t["pre_local_ms"]
        if pre is None:
            pre = conn.execute("SELECT local_ms FROM devices WHERE id=?", (t["device_id"],)).fetchone()["local_ms"]
        conn.execute("UPDATE devices SET local_ms=?, sync_state=? WHERE id=?", (pre, "空闲", t["device_id"]))
        conn.execute(
            "UPDATE sync_tickets SET status=?, closed_at=?, detail=? WHERE id=?",
            ("已回滚", now_iso(), (t["detail"] or "") + f" | 失败回滚至前水位{pre}", ticket_id),
        )
        return row_to_dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())
