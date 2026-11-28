import React, { useEffect, useMemo, useRef, useState } from "react";
import { get, post, put } from "../api.js";

function 解析(s) {
  if (!s) return null;
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? null : d;
}

function 轮时间线({ 轮, now, 凭证 }) {
  const 起 = 解析(轮.宽限起 || 轮.生效时);
  const 止 = 解析(轮.宽限截止 || 轮.生效时);
  const 硬切 = 轮.模式 === "硬切" || Number(轮.宽限秒数 || 0) === 0;
  const t = now.getTime();

  let 态 = "硬切";
  if (!硬切 && 起 && 止) {
    if (t < 起.getTime()) 态 = "未进入";
    else if (t <= 止.getTime()) 态 = "宽限中";
    else 态 = "已出窗";
  }

  const 节点类 = (d, kind) => {
    if (!d) return "节点 " + kind;
    const x = d.getTime();
    const passed = kind === "进" ? t >= x : t > x;
    return "节点 " + kind + (passed ? " 过" : " 未到");
  };

  return (
    <div className={"时线 " + 态}>
      <div className="轨">
        <span className={"段 " + (态 === "宽限中" ? "亮" : 态 === "已出窗" ? "尽" : "")} />
      </div>
      <div className="节点行">
        <div className={节点类(起, "进")}>
          <i className="点" />
          <div className="节点牌">
            <b>进入宽限</b>
            <span className="mono">{轮.宽限起 || 轮.生效时 || "—"}</span>
          </div>
        </div>
        <div className={节点类(止, "离")}>
          <i className="点" />
          <div className="节点牌 右">
            <b>离开宽限{硬切 ? "（硬切·零秒窗）" : ""}</b>
            <span className="mono">{轮.宽限截止 || 轮.生效时 || "—"}</span>
          </div>
        </div>
      </div>
      <div className={"线态 " + (态 === "宽限中" ? "好" : 态 === "已出窗" ? "坏" : "淡")}>
        当前：{态}
        {轮.宽限秒数 != null ? ` · 宽限 ${轮.宽限秒数}s` : ""}
        {凭证 ? (
          <span className="淡 mono"> · 截止凭证 {凭证.凭证号}{凭证.短延票 ? ` · 短延票 ${凭证.短延票}` : ""}</span>
        ) : (
          <span className="坏"> · 截止凭证缺失</span>
        )}
      </div>
    </div>
  );
}

function 鉴证卡({ v }) {
  if (!v) return <p className="淡">尚未开枪。</p>;
  const 受理 = v.本次指纹是否受理 ?? v.accepted ?? v.valid;
  return (
    <div className={"鉴证卡 " + (v.valid ? "受理" : "拒绝")}>
      <div className="鉴证头">
        <span className={"印 " + (v.valid ? "好印" : "坏印")}>{v.valid ? "valid · 受理" : "valid=false · 拒"}</span>
        {v.鉴号 && <span className="mono 淡">{v.鉴号}</span>}
      </div>
      <div className="带条">
        <div className="带项"><b>{v.轮号 || "—"}</b><span>轮号</span></div>
        <div className="带项"><b className="mono">{v.宽限截止 || "—"}</b><span>宽限截止</span></div>
        <div className="带项"><b className={受理 ? "好" : "坏"}>{受理 ? "是" : "否"}</b><span>本次指纹是否受理</span></div>
        <div className="带项"><b>{v.令状态 || v.状态 || "—"}</b><span>令状态</span></div>
        <div className="带项"><b className={v.valid ? "好" : "坏"}>{String(v.valid)}</b><span>valid</span></div>
      </div>
      {v.令号 && <p className="mono 淡" style={{ marginTop: 8 }}>令号 {v.令号}</p>}
      <p className={v.valid ? "淡" : "坏"} style={{ marginBottom: 0 }}>{v.说明 || v.reason}</p>
    </div>
  );
}

export default function 凭证轮() {
  const [rows, setRows] = useState([]);
  const [wins, setWins] = useState([]);
  const [seals, setSeals] = useState([]);
  const [cfg, setCfg] = useState(null);
  const [msg, setMsg] = useState("");
  const [now, setNow] = useState(new Date());

  const [配置秒, set配置秒] = useState("");
  const [设备键, set设备键] = useState("dev-bay-01");
  const [新指纹, set新指纹] = useState("fp-rotated-02");
  const [轮秒, set轮秒] = useState("");
  const [鉴指纹, set鉴指纹] = useState("");
  const [lastRound, setLastRound] = useState(null);
  const [verdict, setVerdict] = useState(null);
  const timer = useRef(null);

  const 刷 = async () => {
    const [rs, ws, cf, ss] = await Promise.all([
      get("/凭证轮"),
      get("/宽限窗").catch(() => []),
      get("/宽限配置").catch(() => null),
      get("/截止凭证").catch(() => []),
    ]);
    setRows(rs);
    setWins(ws || []);
    setCfg(cf);
    setSeals(ss || []);
    if (cf && 配置秒 === "") {
      set配置秒(String(cf.宽限秒数 ?? 0));
      // 轮秒仅作输入初值，取自库内配置，绝不写死秒数。
      set轮秒((v) => (v === "" ? String(cf.宽限秒数 ?? 0) : v));
    }
  };

  useEffect(() => {
    刷().catch((e) => setMsg(String(e)));
    timer.current = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer.current);
  }, []);

  const 存配置 = () =>
    put("/宽限配置", { 宽限秒数: Number(配置秒) })
      .then((x) => {
        setMsg(`宽限秒数已落库为 ${x.宽限秒数}，变更已写审计`);
        return 刷();
      })
      .catch((e) => setMsg(String(e)));

  const 轮换设宽限 = () =>
    post("/凭证轮/轮换", {
      设备键,
      新指纹,
      宽限秒数: 轮秒 === "" ? undefined : Number(轮秒),
    })
      .then((x) => {
        setLastRound(x);
        set鉴指纹(x.旧指纹);
        setMsg(`轮号 ${x.轮号} · 宽限截止 ${x.宽限截止} · 截止凭证 ${x.截止凭证}`);
        return 刷();
      })
      .catch((e) => setMsg(String(e)));

  const 预置轮换 = () =>
    post("/演示/宽限轮换", { 设备键, 宽限秒数: 轮秒 === "" ? undefined : Number(轮秒) })
      .then((x) => {
        setLastRound(x);
        set鉴指纹(x.旧指纹);
        setMsg(`预置完成 ${x.轮号} · 旧指纹 ${x.旧指纹} · 截止 ${x.宽限截止} · 截止凭证 ${x.截止凭证}`);
        return 刷();
      })
      .catch((e) => setMsg(String(e)));

  const 鉴证 = (fp) =>
    post("/鉴证口", { 设备键, 凭证指纹: fp ?? 鉴指纹 })
      .then((v) => {
        setVerdict(v);
        return 刷();
      })
      .catch((e) => setMsg(String(e)));

  const 窗状态表 = useMemo(() => {
    const m = {};
    wins.forEach((w) => (m[w.轮号] = w));
    return m;
  }, [wins]);

  const 凭证表 = useMemo(() => {
    const m = {};
    seals.forEach((s) => (m[s.轮号] = s));
    return m;
  }, [seals]);

  return (
    <div>
      <h2 className="题">凭证轮 · 宽限期</h2>
      <p className="述">
        轮换生效后进入双持宽限：窗内旧指纹与新指纹均可过鉴权，离开宽限后仅新指纹受理；宽限秒数为 0
        即硬切。宽限截止物化落库，与凭证轮、指令廊同票（同一轮号）。
      </p>

      {}
      <section className="卡">
        <div className="卡眉">宽限配置（落库可改 · 变更写审计 · 前端不写死）</div>
        <div className="行" style={{ marginBottom: 0 }}>
          <label className="输">
            全局宽限秒数
            <input
              value={配置秒}
              onChange={(e) => set配置秒(e.target.value)}
              inputMode="numeric"
              placeholder={cfg ? String(cfg.宽限秒数) : "读取中"}
            />
          </label>
          <button className="主钮" onClick={存配置}>保存配置</button>
          {cfg && <span className="讯">库内当前 {cfg.宽限秒数}s · {cfg.模式}</span>}
        </div>
      </section>

      {}
      <section className="卡">
        <div className="卡眉">轮换并设宽限</div>
        <div className="行">
          <label className="输">设备键<input value={设备键} onChange={(e) => set设备键(e.target.value)} /></label>
          <label className="输">新指纹<input value={新指纹} onChange={(e) => set新指纹(e.target.value)} /></label>
          <label className="输">本轮宽限秒数<input value={轮秒} onChange={(e) => set轮秒(e.target.value)} inputMode="numeric" /></label>
          <button className="主钮" onClick={轮换设宽限}>轮换</button>
          <button className="铜钮" onClick={预置轮换}>预置：轮换并设宽限</button>
        </div>
        <div className="行" style={{ marginBottom: 0 }}>
          <button
            onClick={() =>
              post("/凭证轮/轮换", { 设备键: "dev-bay-01", 新指纹: "fp-rotated-01" })
                .then((x) => {
                  setMsg(`轮号 ${x.轮号}`);
                  刷();
                })
                .catch((e) => setMsg(String(e)))
            }
          >
            轮换到 fp-rotated-01
          </button>
          <button onClick={刷}>刷新</button>
          {msg && <span className="讯">{msg}</span>}
        </div>
      </section>

      {}
      <section className="卡 鉴证台">
        <div className="卡眉">鉴证口 · 返回轮号 / 宽限截止 / 本次指纹是否受理 / 令状态 / valid</div>
        <div className="行">
          <input
            className="grow"
            value={鉴指纹}
            onChange={(e) => set鉴指纹(e.target.value)}
            placeholder="输入要鉴证的凭证指纹"
          />
          <button className="主钮" onClick={() => 鉴证()}>打一枪鉴证</button>
          {lastRound && (
            <>
              <button onClick={() => 鉴证(lastRound.旧指纹)}>窗内/窗外：旧指纹一枪</button>
              <button className="铜钮" onClick={() => 鉴证(lastRound.新指纹)}>新指纹对照</button>
            </>
          )}
        </div>
        <鉴证卡 v={verdict} />
      </section>

      {}
      <h3 className="副题">凭证轮时间线 · 进入宽限 / 离开宽限</h3>
      {rows.length === 0 && <p className="淡">暂无凭证轮。</p>}
      <div className="时间线列">
        {rows.map((r) => (
          <section className="卡 轮卡" key={r.轮号}>
            <div className="轮头">
              <span className="mono 轮号">{r.轮号}</span>
              <span className="淡">{r.设备键}</span>
              <span className="淡 mono">{r.旧指纹} → <b className="好">{r.新指纹}</b></span>
              {窗状态表[r.轮号] && (
                <span className={"签 " + (窗状态表[r.轮号].当前状态 === "宽限中" ? "签好" : 窗状态表[r.轮号].当前状态 === "已出窗" ? "签坏" : "签淡")}>
                  {窗状态表[r.轮号].当前状态}
                </span>
              )}
            </div>
            <轮时间线 轮={r} now={now} 凭证={凭证表[r.轮号]} />
          </section>
        ))}
      </div>

      {}
      <h3 className="副题">凭证轮页 · 宽限截止列</h3>
      <table>
        <thead>
          <tr>
            <th>轮号</th>
            <th>设备</th>
            <th>旧指纹</th>
            <th>新指纹</th>
            <th>模式</th>
            <th>宽限秒数</th>
            <th>生效时 / 进入宽限</th>
            <th>宽限截止 / 离开宽限</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={"t" + r.轮号}>
              <td className="mono">{r.轮号}</td>
              <td>{r.设备键}</td>
              <td className="淡 mono">{r.旧指纹}</td>
              <td className="好 mono">{r.新指纹}</td>
              <td>{r.模式 || (Number(r.宽限秒数) > 0 ? "双持" : "硬切")}</td>
              <td>{r.宽限秒数 ?? 0}</td>
              <td className="淡 mono">{r.宽限起 || r.生效时}</td>
              <td className="mono">{r.宽限截止 || r.生效时}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
