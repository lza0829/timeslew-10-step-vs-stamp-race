import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Steps() {
  const [rows, setRows] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [tid, setTid] = useState(0);
  const [err, setErr] = useState("");
  const [receipt, setReceipt] = useState(null);
  const load = () => Promise.all([api("/拨表"), api("/校时单")]).then(([a, b]) => { setRows(a); const open = b.filter((x) => x.status === "在途" && x.mode === "步进"); setTickets(open); if (open[0]) setTid(open[0].id); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  return (
    <div>
      <h1>拨表轨</h1>
      <p className="muted">步进模式：一次跳到目标钟。after 回执即「捕获拨后」口径的唯一读数；中途失败退回冲突前水位。</p>
      <div className="row" style={{ marginTop: "0.8rem" }}>
        <select value={tid} onChange={(e) => setTid(Number(e.target.value))}>{tickets.map((t) => <option key={t.id} value={t.id}>单#{t.id}</option>)}</select>
        <button className="primary" disabled={!tid} onClick={() => api(`/拨表/${tid}`, { method: "POST" }).then((r) => { setReceipt(r); return load(); }).catch((e) => { setReceipt(null); setErr(String(e.message || e)); })}>执行步进</button>
      </div>
      {receipt && (
        <div className="card" style={{ marginTop: "0.8rem" }}>
          <h2>拨表回执 #{receipt.id} · {receipt.result}</h2>
          <div className="mono">拨前 before = {receipt.before_ms} ms</div>
          <div className="mono">拨后 after = {receipt.after_ms} ms</div>
        </div>
      )}
      <table style={{ marginTop: "1rem" }}>
        <thead><tr><th>ID</th><th>单</th><th>拨前 before</th><th>拨后 after</th><th>结果</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.ticket_id}</td><td>{r.before_ms}</td><td>{r.after_ms}</td><td><span className={r.result === "步进完成" ? "badge ok" : "badge warn"}>{r.result}</span></td></tr>)}</tbody>
      </table>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
