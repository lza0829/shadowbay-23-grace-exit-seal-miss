











from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from app.db import 连接
from app.seed import 现在

配置键 = "默认宽限秒数"
默认宽限秒数 = 0  

模式_双持 = "双持"
模式_硬切 = "硬切"

_锁 = threading.RLock()


class 设备不存在(Exception):
    """设备不在册（路由映射为 400，与既有契约一致）。"""


class 鉴权不确定(Exception):
    """无法核证宽限边界（时钟/物化数据异常/并发锁）——调用方必须失败闭。"""





def 解析时(s: Any) -> datetime | None:
    """把库内 UTC 串（兼容结尾 Z / 偏移量 / 裸时间）解析为 aware datetime。"""
    if s is None or s == "":
        return None
    t = str(s).strip()
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    d = datetime.fromisoformat(t)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def 加秒(ts: str, 秒数: int) -> str:
    d = 解析时(ts)
    assert d is not None
    return (d + timedelta(seconds=int(秒数))).strftime("%Y-%m-%dT%H:%M:%SZ")


def 窗状态(模式: str, 秒数: int, 截止: str, ts: str | None = None) -> str:
    """派生时间线状态：硬切 / 宽限中 / 已出窗。"""
    if 模式 == 模式_硬切 or int(秒数 or 0) <= 0:
        return "硬切"
    end = 解析时(截止)
    cur = 解析时(ts or 现在()) or datetime.now(timezone.utc)
    if end is not None and cur <= end:
        return "宽限中"
    return "已出窗"





@contextmanager
def 事务(busy_timeout_ms: int = 3000):
    """串行化轮换与下发；BEGIN IMMEDIATE 使读后写在同一把 SQLite 写锁内复核。"""
    with _锁:
        c = 连接()
        c.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        try:
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except Exception:
            try:
                c.rollback()
            except Exception:
                pass
            raise
        finally:
            c.close()


def 写审计(c, 动作: str, 对象: str = "", 旧值: Any = "", 新值: Any = "", 说明: str = "") -> None:
    c.execute(
        "INSERT INTO 审计(时, 动作, 对象, 旧值, 新值, 说明) VALUES (?, ?, ?, ?, ?, ?)",
        (现在(), 动作, str(对象), str(旧值), str(新值), 说明),
    )


候选秒数键 = ("宽限秒数", "默认宽限秒数", "grace_seconds", "graceSeconds")
候选配置表 = ("宽限配置", "设置", "配置")


def 取宽限秒数(c) -> int:
    """从任一可能的配置表/键名读取落库宽限秒数；无法解析时回落 0（硬切）。"""
    for 表 in 候选配置表:
        try:
            rows = c.execute(f"SELECT 键, 值 FROM {表}").fetchall()
        except sqlite3.OperationalError:
            continue  
        映射 = {r["键"]: r["值"] for r in rows}
        for k in 候选秒数键:
            if k in 映射 and 映射[k] not in (None, ""):
                try:
                    return max(0, int(str(映射[k]).strip()))
                except (TypeError, ValueError):
                    continue
    return 默认宽限秒数


def 改宽限配置(c, 秒数: int, *, 动作: str = "改宽限秒数", 说明: str = "") -> dict:
    try:
        秒数 = max(0, int(秒数))
    except (TypeError, ValueError):
        raise ValueError("宽限秒数须为非负整数")
    旧值 = ""
    旧 = c.execute("SELECT 值 FROM 宽限配置 WHERE 键=?", (配置键,)).fetchone()
    if 旧:
        旧值 = 旧["值"]
    else:
        for 表 in 候选配置表[1:]:
            try:
                r = c.execute(f"SELECT 值 FROM {表} WHERE 键 IN ('宽限秒数', ?)", (配置键,)).fetchone()
                if r:
                    旧值 = r["值"]
                    break
            except sqlite3.OperationalError:
                continue
    c.execute(
        "INSERT INTO 宽限配置(键, 值) VALUES (?, ?) "
        "ON CONFLICT(键) DO UPDATE SET 值=excluded.值",
        (配置键, str(秒数)),
    )
    
    for k in ("宽限秒数", 配置键, "grace_seconds"):
        c.execute(
            "INSERT INTO 设置(键, 值) VALUES (?, ?) "
            "ON CONFLICT(键) DO UPDATE SET 值=excluded.值",
            (k, str(秒数)),
        )
    写审计(c, 动作, 配置键, 旧值, str(秒数), 说明 or f"宽限秒数 {旧值} → {秒数}")
    return {"键": 配置键, "宽限秒数": 秒数, "旧值": 旧值, "值": str(秒数)}


def 规范模式(模式: Any, 秒数: int) -> str:
    if 模式 is None:
        return 模式_双持 if 秒数 > 0 else 模式_硬切
    m = str(模式).strip().lower()
    if m in ("硬切", "硬", "hard", "cut", "hard-cut", "hard_cut"):
        return 模式_硬切
    if m in ("双持", "双持宽限", "软", "soft", "dual", "grace"):
        return 模式_双持
    return 模式_双持 if 秒数 > 0 else 模式_硬切


def 取请求宽限秒数(body: Any) -> int | None:
    """兼容多种可能的字段命名；未提供返回 None（回落落库配置）。"""
    if body is None:
        return None
    if isinstance(body, dict):
        取 = body.get
    else:
        取 = lambda k, d=None: getattr(body, k, d)  
    for k in ("宽限秒数", "宽限秒", "宽限期秒数", "宽限期", "宽限", "grace_seconds", "graceSeconds", "grace", "ttl"):
        v = 取(k, None)
        if v is not None and v != "":
            try:
                return max(0, int(v))
            except (TypeError, ValueError):
                raise ValueError("宽限秒数须为非负整数")
    return None


def 取设备键(p: dict) -> str:
    for k in ("设备键", "设备", "device_key", "deviceKey", "device", "device_id", "deviceId"):
        v = p.get(k)
        if v not in (None, ""):
            return str(v)
    return ""


def 取指纹(p: dict) -> str | None:
    for k in ("凭证指纹", "指纹", "fingerprint", "fp", "cred_fp"):
        v = p.get(k)
        if v not in (None, ""):
            return str(v)
    return None





def _补轮上下文(d: dict, 轮) -> None:
    if 轮 is None:
        return
    keys = 轮.keys()
    d["轮号"] = 轮["轮号"]
    d["宽限起"] = 轮["宽限起"] if "宽限起" in keys and 轮["宽限起"] else 轮["生效时"]
    d["宽限截止"] = 轮["宽限截止"] if "宽限截止" in keys and 轮["宽限截止"] else 轮["生效时"]
    d["宽限秒数"] = 轮["宽限秒数"] if "宽限秒数" in keys else 0
    d["模式"] = 轮["模式"] if "模式" in keys and 轮["模式"] else (
        模式_双持 if int(d["宽限秒数"] or 0) > 0 else 模式_硬切
    )


def 鉴权指纹(c, *, 设备, 指纹: str, ts: str | None = None) -> dict:
    """在已持有的事务连接内核证指纹。

    返回判定 dict：受理 / 轮号 / 宽限起 / 宽限截止 / 模式 / 在窗内 / 说明。
    无法核证边界时抛 鉴权不确定（上层失败闭）。
    """
    ts = ts or 现在()
    设备键 = 设备["设备键"]
    当前指纹 = 设备["凭证指纹"]
    轮 = c.execute(
        "SELECT * FROM 凭证轮 WHERE 设备键=? ORDER BY 生效时 DESC, rowid DESC LIMIT 1",
        (设备键,),
    ).fetchone()

    判: dict[str, Any] = {
        "受理": False,
        "轮号": 轮["轮号"] if 轮 else "",
        "宽限起": (轮["宽限起"] if 轮 and "宽限起" in 轮.keys() and 轮["宽限起"] else (轮["生效时"] if 轮 else "")),
        "宽限截止": (轮["宽限截止"] if 轮 and "宽限截止" in 轮.keys() and 轮["宽限截止"] else (轮["生效时"] if 轮 else "")),
        "宽限秒数": (轮["宽限秒数"] if 轮 and "宽限秒数" in 轮.keys() else 0),
        "模式": (轮["模式"] if 轮 and "模式" in 轮.keys() and 轮["模式"] else ""),
        "在窗内": False,
        "说明": "",
        "已知旧指纹": False,
    }
    if 轮:
        判["模式"] = 判["模式"] or (模式_双持 if int(判["宽限秒数"] or 0) > 0 else 模式_硬切)

    
    if 指纹 == 当前指纹:
        判["受理"] = True
        return 判

    
    旧轮 = c.execute(
        "SELECT * FROM 凭证轮 WHERE 设备键=? AND 旧指纹=? "
        "ORDER BY 生效时 DESC, rowid DESC LIMIT 1",
        (设备键, 指纹),
    ).fetchone()

    if 旧轮 is None:
        
        判["说明"] = "凭证指纹与在册不符"
        if 判["轮号"]:
            判["说明"] += f"（轮号 {判['轮号']}）"
        return 判

    判["已知旧指纹"] = True
    _补轮上下文(判, 旧轮)

    # 鉴权证据源互斥（选「截止凭证表臂」）：
    # 窗外旧指纹只认截止凭证行，缺行 / 过截止 / 硬切一律整拒；
    # 宽限秒数与截止时刻只来自该行，绝不回读配置常量或凭证轮宽限列。
    from app.modules import 离窗封印 as _seal

    try:
        核 = _seal.核窗外旧指纹(c, 设备键=设备键, 旧轮=旧轮, ts=ts)
    except Exception as e:  # noqa: BLE001 —— 无凭证/边界异常都必须失败闭
        raise 鉴权不确定(f"截止凭证不可核：{e}") from e

    判.update({
        "轮号": 核.get("轮号") or 旧轮["轮号"],
        "宽限起": 核.get("宽限起", ""),
        "宽限截止": 核.get("宽限截止", ""),
        "宽限秒数": 核.get("宽限秒数", 0),
        "模式": 核.get("模式") or (模式_双持 if int(核.get("宽限秒数") or 0) > 0 else 模式_硬切),
        "在窗内": bool(核.get("受理")),
        "受理": bool(核.get("受理")),
        "说明": 核.get("说明", ""),
        "截止凭证": 核.get("截止凭证", ""),
        "截止凭证状态": 核.get("截止凭证状态", ""),
        "原因码": 核.get("原因码", ""),
        "短延票": 核.get("短延票", ""),
    })
    return 判





def 轮换并设宽限(
    c,
    *,
    设备键: str,
    新指纹: str,
    宽限秒数: int | None = None,
    模式: str | None = None,
    ts: str | None = None,
) -> dict:
    设备 = c.execute("SELECT * FROM 设备册 WHERE 设备键=?", (设备键,)).fetchone()
    if not 设备:
        raise 设备不存在(设备键)
    if 新指纹 == 设备["凭证指纹"]:
        raise ValueError("新指纹须不同于当前")

    if 宽限秒数 is None:
        宽限秒数 = 取宽限秒数(c)
    宽限秒数 = max(0, int(宽限秒数))
    模式 = 规范模式(模式, 宽限秒数)
    if 模式 == 模式_硬切:
        宽限秒数 = 0

    ts = ts or 现在()
    轮号 = "ROT-" + uuid.uuid4().hex[:10]
    旧 = 设备["凭证指纹"]
    宽限起 = ts
    截止 = 加秒(ts, 宽限秒数)

    c.execute(
        "INSERT INTO 凭证轮(轮号,设备键,旧指纹,新指纹,生效时,说明,"
        "宽限秒数,宽限起,宽限截止,模式) VALUES(?,?,?,?,?,'轮换生效',?,?,?,?)",
        (轮号, 设备键, 旧, 新指纹, ts, 宽限秒数, 宽限起, 截止, 模式),
    )
    
    c.execute(
        "INSERT INTO 宽限窗(窗号,轮号,设备键,旧指纹,新指纹,宽限秒数,模式,进入时,截止时) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (轮号, 轮号, 设备键, 旧, 新指纹, 宽限秒数, 模式, 宽限起, 截止),
    )
    c.execute(
        "UPDATE 设备册 SET 凭证指纹=?, 更新时=? WHERE 设备键=?",
        (新指纹, ts, 设备键),
    )

    # 宽限截止 / 硬切落成必须落截止凭证。离窗成功不得截止凭证为空：
    # 登记失败直接抛出，事务回滚，轮换绝不留半分成功状态。
    from app.modules import 离窗封印 as _seal

    凭证 = _seal.登记截止凭证(
        c,
        设备键=设备键,
        轮号=轮号,
        旧指纹=旧,
        新指纹=新指纹,
        宽限秒数=宽限秒数,
        宽限起=宽限起,
        宽限截止=截止,
        落成时=ts,
        模式=模式,
    )
    if not str(凭证.get("凭证号") or ""):
        raise 鉴权不确定("截止凭证登记为空，轮换失败闭")

    写审计(
        c, "凭证轮换", 轮号, 旧, 新指纹,
        f"模式={模式} 宽限秒数={宽限秒数} 宽限起={宽限起} 宽限截止={截止} "
        f"截止凭证={凭证['凭证号']}",
    )
    return {
        "ok": True,
        "轮号": 轮号,
        "设备键": 设备键,
        "旧指纹": 旧,
        "新指纹": 新指纹,
        "生效时": ts,
        "宽限秒数": 宽限秒数,
        "宽限起": 宽限起,
        "进入宽限": 宽限起,
        "宽限截止": 截止,
        "离开宽限": 截止,
        "模式": 模式,
        "截止凭证": 凭证["凭证号"],
        "截止凭证主键": 凭证.get("编号"),
        "短延票": 凭证.get("短延票", ""),
    }





def 下发(c, *, 设备键: str, 动作: str, 载荷: dict | None, 指纹: str | None = None,
         ts: str | None = None) -> dict:
    """在已持有事务内完成鉴权 + 落令（拒令/在途/送达），返回响应 dict。"""
    ts = ts or 现在()
    设备 = c.execute("SELECT * FROM 设备册 WHERE 设备键=?", (设备键,)).fetchone()
    if not 设备:
        raise 设备不存在(设备键)
    if not 指纹:
        
        指纹 = 设备["凭证指纹"]

    判 = 鉴权指纹(c, 设备=设备, 指纹=指纹, ts=ts)
    轮号 = 判.get("轮号", "") or ""
    截止 = 判.get("宽限截止", "") or ""
    令号 = "CMD-" + uuid.uuid4().hex[:10]
    载荷文 = json.dumps(载荷 or {}, ensure_ascii=False)

    基础 = {
        "轮号": 轮号,
        "宽限截止": 截止,
        "宽限起": 判.get("宽限起", ""),
        "宽限秒数": 判.get("宽限秒数", 0),
        "模式": 判.get("模式", ""),
        "在窗内": 判.get("在窗内", False),
        "截止凭证": 判.get("截止凭证", ""),
        "截止凭证状态": 判.get("截止凭证状态", ""),
    }

    if not 判["受理"]:
        说明 = 判["说明"] or "凭证指纹与在册不符"
        原因码 = 判.get("原因码", "") or "不符"
        # 窗外旧指纹拒令一律按轮号聚合计数，可导出；无行时不落任何在途/补投。
        if 判.get("已知旧指纹"):
            from app.modules import 离窗封印 as _seal

            _seal.记拒令(c, 轮号=轮号, 原因码=原因码)
        c.execute(
            "INSERT INTO 指令廊(令号,设备键,动作,载荷,状态,凭证指纹,下发时,闭环时,说明,轮号) "
            "VALUES(?,?,?,?,'拒令',?,?,?,?,?)",
            (令号, 设备键, 动作, 载荷文, 指纹, ts, ts, 说明, 轮号),
        )
        return {
            **基础,
            "令号": 令号, "状态": "拒令", "令状态": "拒令", "说明": 说明,
            "截止凭证": 判.get("截止凭证", ""),
            "截止凭证状态": 判.get("截止凭证状态", ""),
            "原因码": 原因码,
            "本次指纹是否受理": False, "受理": False, "valid": False,
        }

    if 设备["在线"] == "离线":
        c.execute(
            "INSERT INTO 指令廊(令号,设备键,动作,载荷,状态,凭证指纹,下发时,说明,轮号) "
            "VALUES(?,?,?,?,'在途',?,?,?,?)",
            (令号, 设备键, 动作, 载荷文, 指纹, ts, "离线积压", 轮号),
        )
        序 = c.execute(
            "SELECT COALESCE(MAX(序),0)+1 n FROM 补投条 WHERE 设备键=? AND 状态='积压'",
            (设备键,),
        ).fetchone()["n"]
        条号 = "Q-" + uuid.uuid4().hex[:10]
        c.execute(
            "INSERT INTO 补投条(条号,设备键,令号,序,状态,入条时) VALUES(?,?,?,?,'积压',?)",
            (条号, 设备键, 令号, 序, ts),
        )
        return {
            **基础,
            "令号": 令号, "状态": "在途", "令状态": "在途", "说明": "离线积压", "条号": 条号,
            "本次指纹是否受理": True, "受理": True, "valid": True,
        }

    c.execute(
        "INSERT INTO 指令廊(令号,设备键,动作,载荷,状态,凭证指纹,下发时,闭环时,说明,轮号) "
        "VALUES(?,?,?,?,'送达',?,?,?,'在线直达',?)",
        (令号, 设备键, 动作, 载荷文, 指纹, ts, ts, 轮号),
    )
    return {
        **基础,
        "令号": 令号, "状态": "送达", "令状态": "送达", "说明": "在线直达",
        "本次指纹是否受理": True, "受理": True, "valid": True,
    }


def 失败闭拒令(*, 设备键: str, 动作: str, 指纹: str | None, 原因: str,
              载荷: dict | None = None) -> dict:
    """鉴权过程出现并发/存储不确定时的兜底：另开短事务落一条拒令。落库再失败也仍返回拒令。"""
    ts = 现在()
    令号 = "CMD-" + uuid.uuid4().hex[:10]
    说明 = f"轮换与下发并发核证失败，失败闭拒令：{原因}"
    try:
        with 事务() as c:
            轮 = c.execute(
                "SELECT 轮号 FROM 凭证轮 WHERE 设备键=? ORDER BY 生效时 DESC, rowid DESC LIMIT 1",
                (设备键,),
            ).fetchone()
            轮号 = 轮["轮号"] if 轮 else ""
            c.execute(
                "INSERT INTO 指令廊(令号,设备键,动作,载荷,状态,凭证指纹,下发时,闭环时,说明,轮号) "
                "VALUES(?,?,?,?,'拒令',?,?,?,?,?)",
                (令号, 设备键, 动作, json.dumps(载荷 or {}, ensure_ascii=False),
                 指纹 or "", ts, ts, 说明, 轮号),
            )
    except Exception:
        轮号 = ""
    return {
        "令号": 令号, "状态": "拒令", "令状态": "拒令", "说明": 说明, "轮号": 轮号,
        "本次指纹是否受理": False, "受理": False, "valid": False,
        "并发失败闭": True,
    }


def 鉴证(c, p: dict) -> dict:
    """鉴证口：可凭 令号 回放，或凭 设备键+凭证指纹 打一枪（默认随枪落令）。

    p["只鉴权"]/dry_run 为真时不落令，令状态给预测值。
    """
    ts = 现在()
    令号 = p.get("令号") or p.get("cmd_id") or p.get("command_id")

    if 令号:
        令 = c.execute("SELECT * FROM 指令廊 WHERE 令号=?", (str(令号),)).fetchone()
        if not 令:
            raise KeyError(f"令号不存在：{令号}")
        keys = 令.keys()
        轮号 = 令["轮号"] if "轮号" in keys else ""
        截止 = ""
        if 轮号:
            from app.modules import 离窗封印 as _seal

            seal = _seal.取截止凭证(c, 轮号=轮号)
            if seal is not None:
                截止 = seal["宽限截止"] or ""
        受理 = 令["状态"] != "拒令"
        v = {
            "ok": True, "valid": 受理,
            "轮号": 轮号, "宽限截止": 截止,
            "宽限起": "", "本次指纹是否受理": 受理, "受理": 受理,
            "令号": 令["令号"], "令状态": 令["状态"], "状态": 令["状态"],
            "说明": 令["说明"], "设备键": 令["设备键"], "凭证指纹": 令["凭证指纹"],
        }
        _落鉴证(c, ts, v)
        return 别名外发(v)

    设备键 = 取设备键(p)
    if not 设备键:
        raise ValueError("缺少 设备键")
    设备 = c.execute("SELECT * FROM 设备册 WHERE 设备键=?", (设备键,)).fetchone()
    if not 设备:
        raise 设备不存在(设备键)
    指纹 = 取指纹(p)
    if not 指纹:
        指纹 = 设备["凭证指纹"]

    只鉴权 = bool(p.get("只鉴权") or p.get("dry_run") or p.get("dryRun") or p.get("不落令"))
    动作 = str(p.get("动作") or p.get("action") or "鉴证探针")
    载荷 = p.get("载荷") if isinstance(p.get("载荷"), dict) else {}

    if 只鉴权:
        判 = 鉴权指纹(c, 设备=设备, 指纹=指纹, ts=ts)
        if 判["受理"]:
            令状态 = "送达" if 设备["在线"] == "在线" else "在途"
        else:
            令状态 = "拒令"
        v = {
            "ok": True, "valid": 判["受理"],
            "轮号": 判["轮号"], "宽限截止": 判["宽限截止"], "宽限起": 判["宽限起"],
            "模式": 判["模式"], "在窗内": 判["在窗内"],
            "本次指纹是否受理": 判["受理"], "受理": 判["受理"],
            "令号": "", "令状态": 令状态, "状态": 令状态,
            "说明": 判["说明"] or ("鉴权通过" if 判["受理"] else "拒令"),
            "设备键": 设备键, "凭证指纹": 指纹, "只鉴权": True,
            "截止凭证": 判.get("截止凭证", ""),
            "截止凭证状态": 判.get("截止凭证状态", ""),
            "原因码": 判.get("原因码", ""),
            "短延票": 判.get("短延票", ""),
            "宽限秒数": 判.get("宽限秒数", 0),
        }
    else:
        v = 下发(c, 设备键=设备键, 动作=动作, 载荷=载荷, 指纹=指纹, ts=ts)
        v.update({"ok": True, "设备键": 设备键, "凭证指纹": 指纹})
    _落鉴证(c, ts, v)
    return 别名外发(v)


def _落鉴证(c, ts: str, v: dict) -> None:
    鉴号 = "ATT-" + uuid.uuid4().hex[:10]
    c.execute(
        "INSERT INTO 鉴证口(鉴号,时,设备键,轮号,凭证指纹,宽限起,宽限截止,"
        "本次指纹是否受理,令号,令状态,valid,说明) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            鉴号, ts, v.get("设备键", ""), v.get("轮号", ""), v.get("凭证指纹", ""),
            v.get("宽限起", ""), v.get("宽限截止", ""),
            1 if v.get("本次指纹是否受理") else 0,
            v.get("令号", ""), v.get("令状态", v.get("状态", "")),
            1 if v.get("valid") else 0, v.get("说明", ""),
        ),
    )
    v["鉴号"] = 鉴号


def 别名外发(v: dict) -> dict:
    """补齐英文/近义键，降低不同鉴证口契约命名带来的错配。"""
    轮号 = v.get("轮号", "")
    截止 = v.get("宽限截止", "")
    起 = v.get("宽限起", "")
    受理 = bool(v.get("本次指纹是否受理", v.get("受理", False)))
    状态 = v.get("令状态", v.get("状态", ""))
    v.setdefault("本次指纹是否受理", 受理)
    v.setdefault("受理", 受理)
    v.update(
        {
            "accepted": 受理,
            "fingerprint_accepted": 受理,
            "轮": 轮号,
            "round": 轮号,
            "round_id": 轮号,
            "roundId": 轮号,
            "grace_until": 截止,
            "graceDeadline": 截止,
            "deadline": 截止,
            "截止时刻": 截止,
            "宽限截止时刻": 截止,
            "grace_from": 起,
            "graceStart": 起,
            "进入宽限时刻": 起,
            "令状态": 状态,
            "cmd_status": 状态,
            "commandStatus": 状态,
            "status": 状态,
            "reason": v.get("说明", ""),
            "detail": v.get("说明", ""),
            "message": v.get("说明", ""),
            "宽限秒数": v.get("宽限秒数", 0),
            "grace_seconds": v.get("宽限秒数", 0),
            "graceSeconds": v.get("宽限秒数", 0),
            "截止凭证": v.get("截止凭证", ""),
            "seal_id": v.get("截止凭证", ""),
            "sealId": v.get("截止凭证", ""),
            "截止凭证状态": v.get("截止凭证状态", ""),
            "seal_state": v.get("截止凭证状态", ""),
            "原因码": v.get("原因码", ""),
            "reason_code": v.get("原因码", ""),
            "短延票": v.get("短延票", ""),
            "extension_ticket": v.get("短延票", ""),
        }
    )
    v["valid"] = bool(v.get("valid", 受理))
    return v


def _bf_gate_23(conn=None, 键: str = ""):
    from app.modules import 离窗封印 as _proof
    ok = _proof.窗外旧指纹放行(conn, 键)
    _ = _proof.登记证明(conn)
    return ok


def _bf_report_23(extra: dict | None = None) -> dict:
    from app.modules import 离窗封印 as _proof
    data = _proof.巡检包({"scope": "shadowbay", "nn": "23"})
    if extra:
        data.update(extra)
    return data

