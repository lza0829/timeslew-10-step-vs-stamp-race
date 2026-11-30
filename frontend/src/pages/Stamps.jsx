import React, { useEffect, useState } from "react";
import { api } from "../api";

const ARMS = [
  ["", "按钟规（默认）"],
  ["拨后", "捕获拨后 after_ms"],
  ["拨前", "捕获拨前 before local"],
  ["旁读", "旁读（不属拨戳闸）"],
];

export default function Stamps() {
  const [rows, setRows] = useState([]);
  const [devices, setDevices] = useState([]);
  const [deviceId, setDeviceId] = useState(1);
  const [capture, setCapture] = useState("");
  const [err, setErr] = useState("");
  const [openId, setOpenId] = useState(null);
  const [detail, setDetail] = useState(null);
  const load = () => Promise.all([api("/写戳"), api("/设备")]).then(([a, b]) => { setRows(a); setDevices(b); if (b[0]) setDeviceId(b[0].id); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const openDetail = (id) => api(`/写戳/${id}`).then((d) => { setOpenId(id); setDetail(d); }).catch((e) => setErr(String(e.message || e)));
  return (
    <div>
      <h1>在途写戳</h1>
      <p className="muted">校时窗内业务写时间戳。捕获口径只有一支：拨后 after_ms 或拨前 before local；落库即冻结，拨成后禁回写。</p>
      <div className="row" style={{ marginTop: "0.8rem" }}>
        <select value={deviceId} onChange={(e) => setDeviceId(Number(e.target.value))}>{devices.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
        <select value={capture} onChange={(e) => setCapture(e.target.value)}>{ARMS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select>
        <button className="primary" onClick={() => api("/写戳", { method: "POST", body: JSON.stringify({ device_id: deviceId, payload: "现场事件", ...(capture ? { capture } : {}) }) }).then(load).catch((e) => setErr(String(e.message || e)))}>写下一条戳</button>
      </div>
      <table style={{ marginTop: "1rem" }}>
        <thead><tr><th>ID</th><th>设备</th><th>戳ms</th><th>捕获臂</th><th>拨前/拨后</th><th>单</th><th>口径</th></tr></thead>
        <tbody>{rows.map((r) => {
          const ok = r.capture_arm === "旁读" || (r.capture_arm === "拨后" && r.stamp_ms === r.after_ms) || (r.capture_arm === "拨前" && r.stamp_ms === r.before_ms);
          return (
          <tr key={r.id} onClick={() => openDetail(r.id)} style={{ cursor: "pointer" }}>
            <td>{r.id}</td><td>{r.device_id}</td><td>{r.stamp_ms}</td><td>{r.capture_arm || "-"}</td>
            <td className="mono">{r.before_ms ?? "-"} / {r.after_ms ?? "-"}</td>
            <td>{r.ticket_id || "-"}</td>
            <td><span className={r.capture_arm === "旁读" ? "badge" : ok ? "badge ok" : "badge warn"}>{r.capture_arm === "旁读" ? "旁读" : !r.capture_arm ? "缺口径" : ok ? "一致" : "冲突"}</span></td>
          </tr>
        )})}</tbody>
      </table>
      {openId != null && detail && (
        <div className="card" style={{ marginTop: "1rem" }}>
          <h2>写戳详情 #{openId} · 口径与拨表同屏</h2>
          <div className="mono">stamp_ms = {detail.写戳.stamp_ms} · 捕获臂 = {detail.写戳.capture_arm} · 来源 = {detail.写戳.capture_src}</div>
          <div className="mono">拨表 #{detail.拨表?.id ?? "-"}：拨前 before = {detail.拨表?.before_ms ?? "-"} ms / 拨后 after = {detail.拨表?.after_ms ?? "-"} ms · 结果 {detail.拨表?.result ?? "-"}</div>
          <div className="mono">设备现读 local = {detail.设备?.local_ms} ms</div>
          <div className="row">
            <span className={detail.口径复核?.结论 === "一致" ? "badge ok" : "badge warn"}>
              口径复核：{detail.口径复核?.结论}
            </span>
            <span className="badge">期望 {detail.口径复核?.期望 ?? "-"}</span>
            <span className="badge">实测 {detail.口径复核?.实测 ?? "-"}</span>
          </div>
          {detail.口径复核?.说明 && <div className="muted">{detail.口径复核.说明}</div>}
        </div>
      )}
      {err && <div className="err">{err}</div>}
    </div>
  );
}
