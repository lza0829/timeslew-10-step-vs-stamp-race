from __future__ import annotations
from app.db import db, init_schema
from app.services.common import now_iso


def seed_if_empty() -> None:
    with db() as conn:
        init_schema(conn)
        n = conn.execute("SELECT COUNT(*) AS c FROM devices").fetchone()["c"]
        if n and not _needs_backfill(conn):
            return
        if not n:
            base = 1_700_000_000_000
            conn.execute(
                "INSERT INTO devices(name, local_ms, drift_ppm, sync_state, note) VALUES (?,?,?,?,?)",
                ("边缘门禁-A", base - 3200, 180, "空闲", "本地钟慢约 3.2 秒"),
            )
            conn.execute(
                "INSERT INTO devices(name, local_ms, drift_ppm, sync_state, note) VALUES (?,?,?,?,?)",
                ("仓温探针-B", base + 900, -60, "空闲", "本地钟快约 0.9 秒"),
            )
            conn.execute(
                "INSERT INTO sources(name, reachable, offset_ms, weight) VALUES (?,?,?,?)",
                ("厂区主源", 1, 0, 10),
            )
            conn.execute(
                "INSERT INTO sources(name, reachable, offset_ms, weight) VALUES (?,?,?,?)",
                ("备路卫星源", 1, 40, 3),
            )
            conn.execute(
                "INSERT INTO clock_rules(id, default_mode, step_threshold_ms, slew_rate_ppm, stamp_follow) VALUES (1,?,?,?,?)",
                ("缓变", 5000, 200, "跟新钟"),
            )
            conn.execute(
                "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                ("设备", 1, "本地慢 3200ms / 空闲", now_iso()),
            )

        # 老库回填：在途单缺 pre_local_ms 时，用「上一次步进之后」的本地钟推算拨前水位，
        # 让半截拨表的回退与拨前口径读侧复核都有据可依。
        for t in conn.execute(
            "SELECT * FROM sync_tickets WHERE status='在途' AND pre_local_ms IS NULL"
        ).fetchall():
            d = conn.execute("SELECT local_ms FROM devices WHERE id=?", (t["device_id"],)).fetchone()
            if not d:
                continue
            last = conn.execute(
                "SELECT before_ms FROM step_runs WHERE ticket_id=? ORDER BY id DESC LIMIT 1",
                (t["id"],),
            ).fetchone()
            pre = last["before_ms"] if last else d["local_ms"]
            conn.execute("UPDATE sync_tickets SET pre_local_ms=? WHERE id=?", (pre, t["id"]))


def _needs_backfill(conn) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sync_tickets WHERE status='在途' AND pre_local_ms IS NULL LIMIT 1"
        ).fetchone()
    )
