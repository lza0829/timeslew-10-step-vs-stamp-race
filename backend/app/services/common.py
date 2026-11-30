from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import HTTPException


class ConflictError(HTTPException):
    """拨表与写戳交错 / 捕获口径冲突：409。"""

    def __init__(self, detail: str):
        super().__init__(409, detail)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row_to_dict(row) -> dict:
    return dict(row) if row is not None else {}


# ── 设备级拨戳闸 ───────────────────────────────────────────────
# 同一路设备上的「拨表」与「写戳」共用一把可重入锁：
#   * 拨表整段（读水位 → 写钟 → 落拨表行）持锁，中途失败整段回退；
#   * 写戳整段（判捕获臂 → 取拨前/拨后 → 落审计行）持锁；
#   * 两侧同时到达时由锁序决定先后，落库后读数仍只认选定捕获臂。
# 跨进程一致性另由 db.write_txn 的 BEGIN IMMEDIATE 兜底。
_gate_guard = threading.Lock()
_gate: dict[int, threading.RLock] = {}


def _lock(device_id: int) -> threading.RLock:
    with _gate_guard:
        lock = _gate.get(device_id)
        if lock is None:
            lock = threading.RLock()
            _gate[device_id] = lock
        return lock


@contextmanager
def device_gate(device_id: int):
    with _lock(device_id):
        yield


class StepFault(Exception):
    """测试 / 运维注入：拨表中途失败，用于核对半截回退。"""


def maybe_inject_step_fault() -> None:
    if os.environ.get("TIMESLEW_FAULT_STEP", ""):
        raise StepFault("注入：拨表中途失败")
