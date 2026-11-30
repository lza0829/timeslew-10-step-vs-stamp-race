from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]  # backend/

# app.main 在导入时会 seed；先把库指到临时文件，避免污染仓库 data/。
_BOOT_DB = tempfile.mktemp(prefix="timeslew-boot-", suffix=".db")
os.environ["TIMESLEW_DB"] = _BOOT_DB
sys.path.insert(0, str(ROOT))

import app.db as appdb  # noqa: E402
from app.db import connect, init_schema  # noqa: E402
from app.main import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

BASE = 1_700_000_000_000


def _seed(conn):
    init_schema(conn)
    for table in (
        "write_stamps",
        "step_runs",
        "slew_runs",
        "drift_rows",
        "align_bucket",
        "sync_tickets",
        "devices",
        "sources",
        "clock_rules",
    ):
        conn.execute(f"DELETE FROM {table}")
    conn.execute(
        "INSERT INTO devices(id,name,local_ms,drift_ppm,sync_state,note) VALUES (1,?,?,?,?,?)",
        ("边缘门禁-A", BASE - 3200, 180, "空闲", "本地钟慢约 3.2 秒"),
    )
    conn.execute(
        "INSERT INTO devices(id,name,local_ms,drift_ppm,sync_state,note) VALUES (2,?,?,?,?,?)",
        ("仓温探针-B", BASE + 900, -60, "空闲", "本地钟快约 0.9 秒"),
    )
    conn.execute(
        "INSERT INTO sources(id,name,reachable,offset_ms,weight) VALUES (1,?,?,?,?)",
        ("厂区主源", 1, 0, 10),
    )
    conn.execute(
        "INSERT INTO sources(id,name,reachable,offset_ms,weight) VALUES (2,?,?,?,?)",
        ("备路卫星源", 1, 40, 3),
    )
    conn.execute(
        "INSERT INTO clock_rules(id,default_mode,step_threshold_ms,slew_rate_ppm,stamp_follow) VALUES (1,?,?,?,?)",
        ("缓变", 5000, 200, "跟新钟"),
    )


@pytest.fixture()
def client(tmp_path, monkeypatch):
    dbfile = tmp_path / "test.db"
    monkeypatch.setattr(appdb, "DB_PATH", dbfile)
    appdb.init_schema(connect())
    with appdb.db() as conn:
        _seed(conn)
    with TestClient(app) as c:
        yield c


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture()
def server(tmp_path):
    """真起一个 uvicorn：用于两序同时落 / 交错压测。"""
    port = _free_port()
    dbfile = tmp_path / "srv.db"
    old = appdb.DB_PATH
    appdb.DB_PATH = dbfile
    try:
        with appdb.db() as c:
            _seed(c)
    finally:
        appdb.DB_PATH = old

    env = dict(os.environ, TIMESLEW_DB=str(dbfile), PYTHONPATH=str(ROOT))
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT),
        env=env,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            if httpx.get(base + "/api/健康", timeout=0.5).status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    else:
        proc.terminate()
        raise RuntimeError("uvicorn 未起")
    try:
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
