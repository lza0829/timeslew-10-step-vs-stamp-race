from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.audit import stamp_verdict
from app.services.common import now_iso, row_to_dict

router = APIRouter(tags=["对读屏"])


@router.get("/对读")
def align_view():
    with db() as conn:
        devices = [row_to_dict(r) for r in conn.execute("SELECT * FROM devices ORDER BY id").fetchall()]
        sources = [row_to_dict(r) for r in conn.execute("SELECT * FROM sources ORDER BY id").fetchall()]
        tickets = [row_to_dict(r) for r in conn.execute("SELECT * FROM sync_tickets ORDER BY id DESC LIMIT 20").fetchall()]
        steps = [row_to_dict(r) for r in conn.execute("SELECT * FROM step_runs ORDER BY id DESC LIMIT 20").fetchall()]
        stamps = [row_to_dict(r) for r in conn.execute("SELECT * FROM write_stamps ORDER BY id DESC LIMIT 20").fetchall()]
        drifts = [row_to_dict(r) for r in conn.execute("SELECT * FROM drift_rows ORDER BY id DESC LIMIT 20").fetchall()]
        bucket = [row_to_dict(r) for r in conn.execute("SELECT * FROM align_bucket ORDER BY id DESC LIMIT 30").fetchall()]

        # 拨戳格：每笔写戳与其拨表前后同屏对读，读侧复核各自口径。
        step_by_id = {s["id"]: s for s in steps}
        # 戳先拨后：审计行未绑拨表，按本单最新拨表对齐（与 /写戳/{id} 同口径）。
        step_by_ticket: dict[int, dict] = {}
        for s in steps:
            step_by_ticket.setdefault(s["ticket_id"], s)
        stamp_cells = []
        for s in stamps:
            linked = step_by_id.get(s.get("step_run_id"))
            if linked is None and s.get("ticket_id") is not None:
                linked = step_by_ticket.get(s["ticket_id"])
            verdict = stamp_verdict(s, linked)
            # 前后取「同屏拨表」的水位，让格里的 before/after 与结论同源；无拨表才退回戳内冻结值。
            before_show = linked["before_ms"] if linked else s.get("before_ms")
            after_show = linked["after_ms"] if linked else s.get("after_ms")
            stamp_cells.append(
                {
                    "写戳": s["id"],
                    "设备": s["device_id"],
                    "捕获臂": s.get("capture_arm"),
                    "stamp_ms": s["stamp_ms"],
                    "拨表": s.get("step_run_id"),
                    "拨前before": before_show,
                    "拨后after": after_show,
                    "冻结拨前": s.get("before_ms"),
                    "冻结拨后": s.get("after_ms"),
                    "期望": verdict.get("期望"),
                    "结论": verdict.get("结论"),
                    "口径": verdict.get("口径"),
                    "可复核": verdict.get("可复核"),
                    "说明": verdict.get("说明"),
                }
            )

        # 设备册 before/after 旁读：把本地钟与「最近拨表回执」并排。
        dev_side = []
        for d in devices:
            last = conn.execute(
                """
                SELECT s.* FROM step_runs s JOIN sync_tickets t ON t.id=s.ticket_id
                WHERE t.device_id=? ORDER BY s.id DESC LIMIT 1
                """,
                (d["id"],),
            ).fetchone()
            dev_side.append(
                {
                    "设备": d["id"],
                    "名称": d["name"],
                    "本地钟": d["local_ms"],
                    "状态": d["sync_state"],
                    "最近拨表": last["id"] if last else None,
                    "拨前before": last["before_ms"] if last else None,
                    "拨后after": last["after_ms"] if last else None,
                    "拨表结果": last["result"] if last else None,
                    "读数对齐": (
                        None
                        if last is None
                        else ("一致" if d["local_ms"] == last["after_ms"] and last["result"] == "步进完成" else "不一致")
                    ),
                }
            )

        for d in devices:
            conn.execute(
                "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                ("设备", d["id"], f"{d['name']}:{d['local_ms']}/{d['sync_state']}", now_iso()),
            )
        return {
            "设备": devices,
            "源钟": sources,
            "校时单": tickets,
            "拨表": steps,
            "写戳": stamps,
            "漂移": drifts,
            "投影桶": bucket,
            "拨戳格": stamp_cells,
            "设备旁读": dev_side,
        }
