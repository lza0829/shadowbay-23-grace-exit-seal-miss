import React, { useEffect, useState } from "react";
import { get } from "../api.js";

function 签(态) {
  if (态 === "宽限中") return "签 签好";
  if (态 === "已过截止" || 态 === "硬切") return "签 签坏";
  return "签 签淡";
}

export default function 页离窗封印() {
  const [台, set台] = useState(null);
  const [seals, setSeals] = useState([]);
  const [计数, set计数] = useState(null);
  const [err, setErr] = useState("");

  const reload = () => {
    setErr("");
    Promise.all([
      get("/宽限截止台").catch((e) => {
        setErr(String(e.message || e));
        return null;
      }),
      get("/截止凭证").catch(() => []),
      get("/拒令计数?汇总=true").catch(() => null),
    ]).then(([t, s, j]) => {
      set台(t);
      setSeals(s || []);
      set计数(j);
    });
  };
  useEffect(() => {
    reload();
  }, []);

  return (
    <div>
      <h1 className="题">离窗封印 · 截止凭证核证</h1>
      <p className="述">
        宽限截止或硬切落成时写一行截止凭证（轮号 · 截止 · 新指纹摘要 · 落成时）。窗外旧指纹下发时先消化该行：
        缺行或已过截止则整拒，绝不落旧指纹在途；宽限秒数与截止只来自凭证行，不读配置常量。闸只挡旧指纹，新指纹截止后仍放行。
      </p>
      {err && <pre className="码">{err}</pre>}
      <div className="行">
        <button className="主钮" onClick={reload}>刷新</button>
        {台 && <span className="讯">证据源 {台.证据源} · 共 {台.计数} 行</span>}
        {计数 && <span className="讯">拒令累计 {计数.总计}</span>}
      </div>

      <h3 className="副题">宽限截止台 · 可回翻截止时刻 · 挂截止凭证主键</h3>
      <table>
        <thead>
          <tr>
            <th>截止凭证主键</th>
            <th>凭证号</th>
            <th>轮号</th>
            <th>设备</th>
            <th>宽限起 / 进入</th>
            <th>宽限截止 / 离开</th>
            <th>秒数</th>
            <th>模式</th>
            <th>短延票</th>
            <th>落成时</th>
            <th>状态</th>
          </tr>
        </thead>
        <tbody>
          {(台?.截止凭证表 || []).map((r) => (
            <tr key={r.截止凭证主键 ?? r.凭证号}>
              <td className="mono">{r.截止凭证主键 ?? "—"}</td>
              <td className="mono">{r.截止凭证}</td>
              <td className="mono">{r.轮号}</td>
              <td>{r.设备键}</td>
              <td className="淡 mono">{r.宽限起 || "—"}</td>
              <td className="mono">{r.宽限截止 || "—"}</td>
              <td>{r.宽限秒数 ?? 0}</td>
              <td>{r.模式}</td>
              <td className="淡">{r.短延票 || "—"}{r.短延次数 ? ` ×${r.短延次数}` : ""}</td>
              <td className="淡 mono">{r.落成时}</td>
              <td><span className={签(r.当前状态)}>{r.当前状态}</span></td>
            </tr>
          ))}
          {(台?.截止凭证表 || []).length === 0 && (
            <tr><td colSpan={11} className="淡">暂无截止凭证。</td></tr>
          )}
        </tbody>
      </table>

      <h3 className="副题">截止凭证原表</h3>
      <pre className="码">{JSON.stringify(seals, null, 2)}</pre>

      <h3 className="副题">拒令计数 · 按轮号聚合（可导出）</h3>
      <pre className="码">{JSON.stringify(计数, null, 2)}</pre>
    </div>
  );
}
