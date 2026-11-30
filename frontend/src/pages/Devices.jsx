import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Devices() {
  const [rows, setRows] = useState([]);
  const [align, setAlign] = useState(null);
  const [err, setErr] = useState("");
  const load = () => Promise.all([api("/设备"), api("/对读")]).then(([a, b]) => { setRows(a); setAlign(b); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => {
    load();
  }, []);
  const side = (id) => (align?.设备旁读 || []).find((x) => x.设备 === id);
  return (
    <div>
      <h1>设备钟册</h1>
      <p className="lead">每台边缘设备的本地钟读数、漂移与校时状态；旁读最近拨表的 before/after 以核对读数。</p>
      <div className="grid">
        {rows.map((d) => {
          const s = side(d.id);
          return (
          <div className="card" key={d.id}>
            <h2>{d.name}</h2>
            <div className="metric-label">本地钟</div>
            <div className="metric">{d.local_ms} ms</div>
            <div className="row" style={{ marginTop: "0.55rem" }}>
              <span className="badge">漂移 {d.drift_ppm} ppm</span>
              <span className={d.sync_state === "校时中" ? "badge busy" : "badge ok"}>{d.sync_state}</span>
            </div>
            {s && s.最近拨表 != null && (
              <div className="mono" style={{ marginTop: "0.55rem" }}>
                拨表 #{s.最近拨表} · 拨前 {s.拨前before} / 拨后 {s.拨后after} ·{" "}
                <span className={s.读数对齐 === "一致" ? "badge ok" : "badge warn"}>{s.读数对齐}</span>
                <div className="muted">{s.拨表结果}</div>
              </div>
            )}
            <div className="muted" style={{ marginTop: "0.55rem" }}>
              {d.note}
            </div>
            <div className="row">
              <button
                onClick={() =>
                  api(`/设备/${d.id}`, {
                    method: "PATCH",
                    body: JSON.stringify({ local_ms: d.local_ms - 500 }),
                  })
                    .then(load)
                    .catch((e) => setErr(String(e.message || e)))
                }
              >
                本地再慢 500ms
              </button>
              <button
                className="warn"
                onClick={() =>
                  api(`/设备/${d.id}/退役`, { method: "POST" })
                    .then(load)
                    .catch((e) => setErr(String(e.message || e)))
                }
              >
                退役
              </button>
            </div>
          </div>
        )})}
      </div>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
