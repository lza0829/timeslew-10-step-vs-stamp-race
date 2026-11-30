import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Syncs() {
  const [rows, setRows] = useState([]);
  const [devices, setDevices] = useState([]);
  const [sources, setSources] = useState([]);
  const [deviceId, setDeviceId] = useState(1);
  const [sourceId, setSourceId] = useState(1);
  const [mode, setMode] = useState("缓变");
  const [err, setErr] = useState("");
  const [detail, setDetail] = useState(null);
  const load = () => Promise.all([api("/校时单"), api("/设备"), api("/源钟")]).then(([a, b, c]) => { setRows(a); setDevices(b); setSources(c); if (b[0]) setDeviceId(b[0].id); if (c[0]) setSourceId(c[0].id); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  return (
    <div>
      <h1>校时单</h1>
      <div className="card" style={{ marginTop: "0.8rem" }}>
        <div className="row">
          <select value={deviceId} onChange={(e) => setDeviceId(Number(e.target.value))}>{devices.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
          <select value={sourceId} onChange={(e) => setSourceId(Number(e.target.value))}>{sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
          <select value={mode} onChange={(e) => setMode(e.target.value)}><option>缓变</option><option>步进</option></select>
          <button className="primary" onClick={() => api("/校时单", { method: "POST", body: JSON.stringify({ device_id: deviceId, source_id: sourceId, mode }) }).then(load).catch((e) => setErr(String(e.message || e)))}>开校时单</button>
        </div>
      </div>
      <table style={{ marginTop: "1rem" }}>
        <thead><tr><th>ID</th><th>设备</th><th>模式</th><th>状态</th><th>目标ms</th><th>动作</th></tr></thead>
        <tbody>
          {rows.map((t) => (
            <tr key={t.id}>
              <td>{t.id}</td><td>{t.device_id}</td><td>{t.mode}</td><td>{t.status}</td><td>{t.target_ms}</td>
              <td className="row">
                <button onClick={() => api(`/校时单/${t.id}`).then(setDetail).catch((e) => setErr(String(e.message || e)))}>详情</button>
                <button disabled={t.status !== "在途"} onClick={() => api(`/校时单/${t.id}/收口`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>收口</button>
                <button className="warn" disabled={t.status !== "在途"} onClick={() => api(`/校时单/${t.id}/失败回滚`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>回滚</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {detail && (
        <div className="card" style={{ marginTop: "1rem" }}>
          <h2>校时单 #{detail.校时单.id} 详情 · 拨表与写戳口径同屏</h2>
          <div className="mono">
            模式 {detail.校时单.mode} · 状态 {detail.校时单.status} · 目标 {detail.校时单.target_ms} ms · 冲突前水位 {detail.冲突前水位 ?? "—"}
          </div>
          {detail.拨表.map((s) => (
            <div className="mono" key={`st-${s.id}`}>
              拨表 #{s.id}：拨前 before = {s.before_ms} / 拨后 after = {s.after_ms} · <span className={s.result === "步进完成" ? "badge ok" : "badge warn"}>{s.result}</span>
            </div>
          ))}
          <table style={{ marginTop: "0.6rem" }}>
            <thead><tr><th>写戳</th><th>捕获臂</th><th>stamp_ms</th><th>拨前/拨后</th><th>口径</th></tr></thead>
            <tbody>
              {detail.写戳.map((w) => (
                <tr key={`w-${w.审计行.id}`}>
                  <td>#{w.审计行.id}</td>
                  <td>{w.审计行.capture_arm || "-"}</td>
                  <td className="mono">{w.审计行.stamp_ms}</td>
                  <td className="mono">{w.审计行.before_ms ?? "-"} / {w.审计行.after_ms ?? "-"}</td>
                  <td><span className={w.口径复核.结论 === "一致" ? "badge ok" : "badge warn"}>{w.口径复核.结论}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {err && <div className="err">{err}</div>}
    </div>
  );
}
