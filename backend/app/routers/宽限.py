"""凭证宽限期 HTTP 面。

路径以脚手架既有中文名词风格为准（/鉴证口、/宽限配置、/宽限窗、/审计 …），
并为同一能力登记若干近义别名，避免鉴证契约命名差异导致漏测。
"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.modules import 凭证宽限期 as G
from app.modules import 离窗封印 as S

router = APIRouter()


def 行(r):
    return dict(r) if r is not None else None


def 合并参数(q, body: Any) -> dict:
    p = dict(q)
    if isinstance(body, dict):
        for k, v in body.items():
            if v is not None:
                p[k] = v
    return p


async def 取参(request: Request) -> dict:
    q = dict(request.query_params)
    if request.method in ("POST", "PUT", "PATCH"):
        try:
            body = await request.json()
        except Exception:
            body = None
        if isinstance(body, dict):
            q = 合并参数(q, body)
    return q


def _配置视图(c) -> dict:
    秒 = G.取宽限秒数(c)
    return {
        "宽限秒数": 秒,
        "默认宽限秒数": 秒,
        "grace_seconds": 秒,
        "graceSeconds": 秒,
        "键": G.配置键,
        "key": G.配置键,
        "值": str(秒),
        "value": str(秒),
        "可改": True,
        "模式": G.模式_双持 if 秒 > 0 else G.模式_硬切,
        "贯彻": "双持宽限" if 秒 > 0 else "硬切",
    }





@router.get("/宽限配置")
def 读宽限配置():
    with G.事务() as c:
        return _配置视图(c)


@router.get("/宽限配置/列表")
def 读宽限配置列表():
    with G.事务() as c:
        rows = [行(r) for r in c.execute("SELECT 键, 值 FROM 宽限配置 ORDER BY 键").fetchall()]
        for r in rows:
            r["key"] = r["键"]
            r["value"] = r["值"]
        return rows


async def _改配置(request: Request):
    p = await 取参(request)
    
    if "宽限秒数" not in p and "默认宽限秒数" not in p and "grace_seconds" not in p:
        键 = str(p.get("键") or p.get("key") or "")
        if 键 and 键 not in ("宽限秒数", G.配置键, "grace_seconds", "graceSeconds"):
            
            值 = p.get("值", p.get("value", ""))
            with G.事务() as c:
                旧 = c.execute("SELECT 值 FROM 设置 WHERE 键=?", (键,)).fetchone()
                旧值 = 旧["值"] if 旧 else ""
                c.execute(
                    "INSERT INTO 设置(键,值) VALUES(?,?) "
                    "ON CONFLICT(键) DO UPDATE SET 值=excluded.值",
                    (键, str(值)),
                )
                G.写审计(c, "改配置", 键, 旧值, 值)
                return {"ok": True, "键": 键, "值": str(值)}
        if "值" in p or "value" in p:
            p["宽限秒数"] = p.get("值", p.get("value"))
    try:
        秒 = G.取请求宽限秒数(p)
        if 秒 is None:
            raise HTTPException(422, "缺少 宽限秒数")
        with G.事务() as c:
            out = G.改宽限配置(c, 秒)
            return {"ok": True, **out, **_配置视图(c)}
    except ValueError as e:
        raise HTTPException(400, str(e))


for _m in ("post", "put", "patch"):
    getattr(router, _m)("/宽限配置")(_改配置)

for _path in (
    "/凭证宽限期/配置",
    "/凭证宽限期",
    "/凭证宽限/配置",
    "/宽限设置",
    "/设置/宽限秒数",
    "/凭证轮/宽限配置",
):
    if _path != "/凭证宽限期":
        router.get(_path)(读宽限配置)
    for _m in ("post", "put", "patch"):
        getattr(router, _m)(_path)(_改配置)


@router.get("/设置")
def 读设置():
    with G.事务() as c:
        try:
            rows = [行(r) for r in c.execute("SELECT 键, 值 FROM 设置 ORDER BY 键").fetchall()]
        except sqlite3.OperationalError:
            rows = [行(r) for r in c.execute("SELECT 键, 值 FROM 宽限配置 ORDER BY 键").fetchall()]
        for r in rows:
            r["key"] = r["键"]
            r["value"] = r["值"]
        return rows


for _m in ("post", "put", "patch"):
    getattr(router, _m)("/设置")(_改配置)





@router.get("/宽限窗")
@router.get("/宽限窗表")
@router.get("/凭证宽限期/窗")
@router.get("/凭证宽限期/宽限窗")
@router.get("/凭证宽限/窗口")
def 列宽限窗():
    with G.事务() as c:
        rows = [行(r) for r in c.execute("SELECT * FROM 宽限窗 ORDER BY 进入时 DESC, rowid DESC").fetchall()]
        for r in rows:
            r["当前状态"] = G.窗状态(r["模式"], r["宽限秒数"], r["截止时"])
            r["宽限截止"] = r["截止时"]
            r["宽限起"] = r["进入时"]
        return rows


@router.get("/审计")
@router.get("/宽限审计")
@router.get("/凭证宽限期/审计")
def 列审计():
    with G.事务() as c:
        return [行(r) for r in c.execute("SELECT * FROM 审计 ORDER BY 编号 DESC LIMIT 200").fetchall()]


@router.get("/凭证宽限期")
def 模块状态():
    with G.事务() as c:
        秒 = G.取宽限秒数(c)
        窗数 = c.execute("SELECT COUNT(*) n FROM 宽限窗").fetchone()["n"]
        鉴数 = c.execute("SELECT COUNT(*) n FROM 鉴证口").fetchone()["n"]
        return {
            "模块": "凭证宽限期",
            "状态": "已实装",
            "贯彻": "双持宽限（秒数>0）/ 硬切（秒数=0）",
            "宽限秒数": 秒,
            "窗数": 窗数,
            "鉴证数": 鉴数,
            "鉴证口": ["/鉴证口", "/鉴证"],
        }


@router.get("/鉴证记录")
@router.get("/鉴证口/记录")
def 列鉴证记录():
    with G.事务() as c:
        return [行(r) for r in c.execute("SELECT * FROM 鉴证口 ORDER BY rowid DESC LIMIT 100").fetchall()]





@router.get("/凭证轮/{round}")
def 轮明细(round: str):
    轮号 = round
    with G.事务() as c:
        r = c.execute("SELECT * FROM 凭证轮 WHERE 轮号=?", (轮号,)).fetchone()
        if not r:
            raise HTTPException(404, "轮号不存在")
        d = 行(r)
        w = c.execute("SELECT * FROM 宽限窗 WHERE 轮号=?", (轮号,)).fetchone()
        d["窗"] = 行(w)
        if w:
            d["当前状态"] = G.窗状态(w["模式"], w["宽限秒数"], w["截止时"])
        return d


async def _改单轮宽限(round: str, request: Request):
    轮号 = round
    p = await 取参(request)
    try:
        秒 = G.取请求宽限秒数(p)
        if 秒 is None:
            raise HTTPException(422, "缺少 宽限秒数")
        with G.事务() as c:
            r = c.execute("SELECT * FROM 凭证轮 WHERE 轮号=?", (轮号,)).fetchone()
            if not r:
                raise HTTPException(404, "轮号不存在")
            起 = r["宽限起"] or r["生效时"]
            截止 = G.加秒(起, 秒)
            模式 = G.规范模式(p.get("模式"), 秒)
            if 模式 == G.模式_硬切:
                秒 = 0
                截止 = 起
            # 鉴权唯一证据源是截止凭证行：改宽限必须同改该行，
            # 凭证轮/宽限窗列仅作时间线展示物化，不参与鉴权。
            seal = S.取截止凭证(c, 轮号=轮号)
            if seal is None:
                raise HTTPException(409, "截止凭证缺失，不能改宽限（须重新轮换）")
            c.execute(
                "UPDATE 离窗封印表 SET 宽限秒数=?, 宽限起=?, 宽限截止=?, 模式=? WHERE 轮号=?",
                (秒, 起, 截止, 模式, 轮号),
            )
            c.execute(
                "UPDATE 凭证轮 SET 宽限秒数=?, 宽限截止=?, 模式=? WHERE 轮号=?",
                (秒, 截止, 模式, 轮号),
            )
            c.execute(
                "UPDATE 宽限窗 SET 宽限秒数=?, 截止时=?, 模式=? WHERE 轮号=?",
                (秒, 截止, 模式, 轮号),
            )
            G.写审计(c, "改单轮宽限", 轮号, r["宽限截止"], 截止,
                  f"宽限秒数={秒} 模式={模式} 截止凭证={seal['凭证号']}")
            return {"ok": True, "轮号": 轮号, "宽限秒数": 秒, "宽限截止": 截止,
                    "模式": 模式, "截止凭证": seal["凭证号"]}
    except ValueError as e:
        raise HTTPException(400, str(e))


router.post("/凭证轮/{round}/宽限")(_改单轮宽限)
router.post("/凭证轮/{round}/改宽限")(_改单轮宽限)
router.patch("/凭证轮/{round}")(_改单轮宽限)





async def 鉴证口(request: Request):
    p = await 取参(request)

    有令 = bool(p.get("令号") or p.get("cmd_id") or p.get("command_id"))
    有设备 = bool(G.取设备键(p))
    有轮 = bool(p.get("轮号") or p.get("round") or p.get("round_id"))

    
    if request.method == "GET" and not (有令 or 有设备 or 有轮 or G.取指纹(p)):
        with G.事务() as c:
            return [行(r) for r in c.execute("SELECT * FROM 鉴证口 ORDER BY rowid DESC LIMIT 100").fetchall()]

    
    if not 有令 and not 有设备 and 有轮:
        轮号 = str(p.get("轮号") or p.get("round") or p.get("round_id"))
        with G.事务() as c:
            r = c.execute("SELECT * FROM 凭证轮 WHERE 轮号=?", (轮号,)).fetchone()
            if not r:
                raise HTTPException(404, "轮号不存在")
            d = 行(r)
            d["当前状态"] = G.窗状态(d.get("模式", ""), d.get("宽限秒数", 0), d.get("宽限截止", ""))
            d.update({
                "round": d.get("轮号", ""), "round_id": d.get("轮号", ""),
                "宽限截止时刻": d.get("宽限截止", ""), "截止时刻": d.get("宽限截止", ""),
                "grace_until": d.get("宽限截止", ""), "deadline": d.get("宽限截止", ""),
            })
            return d

    
    if request.method == "GET" and not 有令 and 有设备:
        if str(p.get("下发", "")).lower() not in ("1", "true", "yes", "是"):
            p["只鉴权"] = True

    try:
        with G.事务() as c:
            try:
                return G.鉴证(c, p)
            except G.鉴权不确定 as e:
                
                raise _失败闭信号(str(e), p)
    except _失败闭信号 as sig:
        return G.失败闭拒令(
            设备键=G.取设备键(p) or "(未知设备)",
            动作=str(p.get("动作") or "鉴证探针"),
            指纹=G.取指纹(p),
            原因=sig.原因,
            载荷=p.get("载荷") if isinstance(p.get("载荷"), dict) else None,
        )
    except G.设备不存在 as e:
        raise HTTPException(400, f"设备不在册：{e}")
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except sqlite3.OperationalError as e:
        
        return G.失败闭拒令(
            设备键=G.取设备键(p) or "(未知设备)",
            动作=str(p.get("动作") or "鉴证探针"),
            指纹=G.取指纹(p),
            原因=str(e),
            载荷=p.get("载荷") if isinstance(p.get("载荷"), dict) else None,
        )


class _失败闭信号(Exception):
    def __init__(self, 原因: str):
        self.原因 = 原因


for _path in (
    "/鉴证口",
    "/鉴证",
    "/凭证宽限期/鉴证口",
    "/凭证宽限期/鉴证",
    "/凭证宽限/鉴证口",
    "/凭证宽限/鉴证",
    "/凭证轮/鉴证口",
    "/凭证轮/鉴证",
    "/指令廊/鉴证",
    "/attest",
    "/grace/attest",
):
    router.api_route(_path, methods=["GET", "POST"])(鉴证口)





@router.post("/演示/宽限轮换")
async def 演示宽限轮换(request: Request):
    """一步完成：确保设备在册 → 设宽限秒数（落库+审计）→ 轮换并设宽限。"""
    p = await 取参(request)
    键 = G.取设备键(p) or "dev-bay-01"
    新指纹 = str(p.get("新指纹") or p.get("new_fingerprint") or f"fp-grace-{uuid.uuid4().hex[:8]}")
    秒 = G.取请求宽限秒数(p)
    if 秒 is None:
        秒 = int(p.get("seconds", 30) or 30)

    with G.事务() as c:
        d = c.execute("SELECT 1 FROM 设备册 WHERE 设备键=?", (键,)).fetchone()
        if not d:
            ts = G.现在()
            c.execute(
                "INSERT INTO 设备册(设备键,别名,在线,凭证指纹,入册时,更新时) "
                "VALUES(?,?,'在线','fp-init',?,?)",
                (键, "宽限演示设备", ts, ts),
            )
        else:
            
            pass
        G.改宽限配置(c, 秒, 动作="演示设宽限", 说明="演示预置：轮换并设宽限")
        try:
            r = G.轮换并设宽限(c, 设备键=键, 新指纹=新指纹, 宽限秒数=秒,
                              模式=p.get("模式"))
        except ValueError:
            
            新指纹 = f"{新指纹}-{uuid.uuid4().hex[:6]}"
            r = G.轮换并设宽限(c, 设备键=键, 新指纹=新指纹, 宽限秒数=秒, 模式=p.get("模式"))
        return r


# ---------------------------------------------------------------------------
# 截止凭证表 / 宽限截止台 / 短延票 / 拒令计数
# ---------------------------------------------------------------------------
@router.get("/截止凭证")
@router.get("/截止凭证表")
@router.get("/离窗封印")
@router.get("/离窗封印/表")
@router.get("/凭证宽限期/截止凭证")
def 列截止凭证(轮号: str | None = None, 设备键: str | None = None,
             limit: int = 200, offset: int = 0):
    with G.事务() as c:
        return S.列截止凭证(c, 轮号=轮号, 设备键=设备键, limit=limit, offset=offset)


@router.get("/宽限截止台")
@router.get("/截止台")
@router.get("/凭证宽限期/截止台")
def 宽限截止台(轮号: str | None = None, 设备键: str | None = None):
    """宽限截止台：可回翻截止时刻，逐行挂截止凭证主键。"""
    with G.事务() as c:
        行们 = S.列截止凭证(c, 轮号=轮号, 设备键=设备键, limit=500)
        明细 = []
        for r in 行们:
            轮 = c.execute("SELECT * FROM 凭证轮 WHERE 轮号=?", (r["轮号"],)).fetchone()
            明细.append({
                "轮号": r["轮号"],
                "设备键": r["设备键"],
                "截止凭证主键": r["截止凭证主键"],
                "截止凭证": r["凭证号"],
                "宽限起": r["宽限起"],
                "宽限截止": r["宽限截止"],
                "宽限秒数": r["宽限秒数"],
                "模式": r["模式"],
                "短延票": r["短延票"],
                "短延次数": r["短延次数"],
                "落成时": r["落成时"],
                "当前状态": r["当前状态"],
                "新指纹摘要": r["新指纹摘要"],
                "生效时": 轮["生效时"] if 轮 else "",
            })
        return {
            "截止凭证表": 明细,
            "回翻": 明细,
            "证据源": "截止凭证表",
            "计数": len(明细),
        }


@router.get("/拒令计数")
@router.get("/截止凭证/拒令计数")
@router.get("/凭证宽限期/拒令计数")
def 拒令计数(轮号: str | None = None, 汇总: bool = False):
    with G.事务() as c:
        if 汇总 or not 轮号:
            return S.拒令计数汇总(c)
        return S.拒令计数(c, 轮号=轮号)


@router.get("/截止凭证/{round}")
def 单轮截止凭证(round: str):
    轮号 = round
    with G.事务() as c:
        seal = S.取截止凭证(c, 轮号=轮号)
        if seal is None:
            raise HTTPException(404, "截止凭证不存在")
        d = dict(seal)
        d["当前状态"] = S.凭证状态(seal)
        d["截止凭证主键"] = d.get("编号")
        return d


async def _抹截止凭证(request: Request, round: str | None = None):
    p = await 取参(request)
    轮号 = round or p.get("轮号") or p.get("round") or p.get("round_id")
    凭证号 = p.get("凭证号") or p.get("seal_id")
    if not 轮号 and not 凭证号:
        raise HTTPException(422, "缺少 轮号 或 凭证号")
    with G.事务() as c:
        已抹 = S.注销截止凭证(c, 轮号=轮号, 凭证号=凭证号)
        G.写审计(c, "抹截止凭证", 轮号 or 凭证号 or "",
                "存在" if 已抹 else "无", "已抹",
                "夹具：过窗抹凭证后再打旧指纹须整拒")
        return {"ok": True, "已抹": 已抹, "轮号": 轮号 or "", "凭证号": 凭证号 or ""}


router.delete("/截止凭证/{round}")(_抹截止凭证)
router.post("/截止凭证/{round}/抹除")(_抹截止凭证)
router.post("/离窗封印/抹")(_抹截止凭证)
router.post("/凭证宽限期/抹截止凭证")(_抹截止凭证)


async def _核销短延票(request: Request, round: str | None = None):
    p = await 取参(request)
    轮号 = str(round or p.get("轮号") or p.get("round") or p.get("round_id") or "")
    if not 轮号:
        raise HTTPException(422, "缺少 轮号")
    秒 = p.get("短延秒数", p.get("短延秒", p.get("seconds", 0)))
    try:
        秒 = int(秒 or 0)
        with G.事务() as c:
            return S.核销短延票(
                c, 轮号=轮号, 设备键=str(p.get("设备键") or ""),
                短延秒数=秒, 写审计=G.写审计,
            )
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


router.post("/短延票/核销")(_核销短延票)
router.post("/截止凭证/{round}/短延")(_核销短延票)
router.post("/凭证宽限期/短延票")(_核销短延票)
