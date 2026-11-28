"""离窗封印 · 截止凭证表（鉴权唯一证据源）。

本模块把「宽限截止或硬切的落成」物化为一行**截止凭证**，鉴权闸对窗外旧指纹
一律先消化该行：

  * 有行且未过截止 —— 窗内旧指纹受理；
  * 缺行 —— 旧指纹整拒（原因码 截止凭证缺失），且不得落任何在途/补投；
  * 有行但已过截止或硬切 —— 旧指纹整拒（原因码 已过截止 / 硬切）。

设计取舍（按 spec「鉴权证据源互斥」）：

  * 选「截止凭证表臂」：截止时刻只从本表读取，凭证轮上的宽限列仅作时间线
    展示物化，鉴权不再读取它作为证据，避免表与字段双写。
  * 宽限秒数只来自截止凭证行（``宽限秒数``），绝不回读配置常量。
  * 一行一轮：按 ``轮号`` 精确取行，邻轮凭证无法串用；并校验新指纹摘要。

短延票只在本行的 ``宽限截止`` 上顺延并写审计，不另开第二正确性路径，
且每张凭证最多核销一次（不可无限叠加）。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app.seed import 现在

启用 = True

表名_物理 = "离窗封印表"
表名_语义 = "截止凭证"


# ---------------------------------------------------------------------------
# 时间与摘要
# ---------------------------------------------------------------------------
def _解析时(s: Any) -> datetime | None:
    if s is None or s == "":
        return None
    t = str(s).strip()
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    d = datetime.fromisoformat(t)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def _加秒(ts: str, 秒数: int) -> str:
    d = _解析时(ts)
    if d is None:
        d = datetime.now(timezone.utc)
    return (d + timedelta(seconds=int(秒数))).strftime("%Y-%m-%dT%H:%M:%SZ")


def 摘要(指纹: str | None) -> str:
    """新指纹摘要：只落摘要，不落明文，供邻轮防串用比对。"""
    return hashlib.sha256((指纹 or "").encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# 建表 / 迁移
# ---------------------------------------------------------------------------
_补列 = [
    ("凭证号", "TEXT NOT NULL DEFAULT ''"),
    ("设备键", "TEXT NOT NULL DEFAULT ''"),
    ("旧指纹", "TEXT NOT NULL DEFAULT ''"),
    ("新指纹摘要", "TEXT NOT NULL DEFAULT ''"),
    ("宽限秒数", "INTEGER NOT NULL DEFAULT 0"),
    ("宽限起", "TEXT NOT NULL DEFAULT ''"),
    ("模式", "TEXT NOT NULL DEFAULT '双持'"),
    ("短延次数", "INTEGER NOT NULL DEFAULT 0"),
    ("落成时", "TEXT NOT NULL DEFAULT ''"),
]


def 建表(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS 离窗封印表 ("
        "编号 INTEGER PRIMARY KEY AUTOINCREMENT, "
        "轮号 TEXT, 宽限截止 TEXT, 新指纹 TEXT, 短延票 TEXT, 状态 TEXT, "
        "时刻 TEXT NOT NULL DEFAULT '', 载荷 TEXT NOT NULL DEFAULT '{}')"
    )
    已有 = {r["name"] for r in conn.execute("PRAGMA table_info(离窗封印表)").fetchall()}
    for 列, 声明 in _补列:
        if 列 not in 已有:
            conn.execute(f"ALTER TABLE 离窗封印表 ADD COLUMN {列} {声明}")
    try:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_离窗_轮号 ON 离窗封印表(轮号) "
            "WHERE 轮号 IS NOT NULL AND 轮号<>''"
        )
    except Exception:
        pass
    conn.execute(
        "CREATE TABLE IF NOT EXISTS 拒令计数 ("
        "轮号 TEXT NOT NULL DEFAULT '', "
        "原因码 TEXT NOT NULL DEFAULT '', "
        "次数 INTEGER NOT NULL DEFAULT 0, "
        "PRIMARY KEY(轮号, 原因码))"
    )
    for 视图 in ("截止凭证", "截止凭证表"):
        try:
            conn.execute(f"CREATE VIEW IF NOT EXISTS {视图} AS SELECT * FROM 离窗封印表")
        except Exception:
            pass


def 初始化(conn) -> None:
    建表(conn)


# ---------------------------------------------------------------------------
# 截止凭证读写
# ---------------------------------------------------------------------------
def 登记截止凭证(
    conn,
    *,
    设备键: str,
    轮号: str,
    旧指纹: str,
    新指纹: str,
    宽限秒数: int,
    宽限起: str,
    宽限截止: str,
    落成时: str | None = None,
    模式: str = "双持",
    短延票: str | None = None,
    状态: str = "已封",
    载荷: dict | None = None,
) -> dict:
    """宽限截止 / 硬切落成时写一行截止凭证。成功必须返回非空凭证号。"""
    if not 轮号:
        raise ValueError("截止凭证缺轮号")
    宽限秒数 = max(0, int(宽限秒数 or 0))
    落成时 = 落成时 or 现在()
    if 短延票 is None:
        短延票 = "可用" if 宽限秒数 > 0 else ""
    凭证号 = "SEAL-" + uuid.uuid4().hex[:10]
    内容 = {
        "模式": 模式,
        "宽限起": 宽限起,
        "宽限秒数": 宽限秒数,
        "设备键": 设备键,
    }
    if 载荷:
        内容.update(载荷)
    conn.execute(
        "INSERT INTO 离窗封印表("
        "凭证号,设备键,轮号,旧指纹,新指纹,新指纹摘要,宽限秒数,宽限起,宽限截止,"
        "短延票,短延次数,模式,状态,落成时,时刻,载荷) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,0,?,?,?,?,?)",
        (
            凭证号, 设备键, 轮号, 旧指纹 or "", 新指纹 or "", 摘要(新指纹),
            宽限秒数, 宽限起 or "", 宽限截止 or "", 短延票, 模式, 状态,
            落成时, 落成时, json.dumps(内容, ensure_ascii=False),
        ),
    )
    行 = conn.execute("SELECT * FROM 离窗封印表 WHERE 凭证号=?", (凭证号,)).fetchone()
    出 = dict(行) if 行 is not None else {"凭证号": 凭证号}
    if not 出.get("凭证号"):
        raise RuntimeError("截止凭证登记失败：凭证号为空")
    return 出


def 取截止凭证(conn, *, 轮号: str | None = None, 设备键: str | None = None,
                凭证号: str | None = None):
    """按轮号（首选）/凭证号精确取行；邻轮不会串用。"""
    if 凭证号:
        return conn.execute("SELECT * FROM 离窗封印表 WHERE 凭证号=?", (凭证号,)).fetchone()
    if not 轮号:
        return None
    sql = "SELECT * FROM 离窗封印表 WHERE 轮号=?"
    参: list[Any] = [轮号]
    if 设备键:
        sql += " AND 设备键=?"
        参.append(设备键)
    sql += " ORDER BY 编号 DESC LIMIT 1"
    return conn.execute(sql, 参).fetchone()


def 列截止凭证(conn, *, 轮号: str | None = None, 设备键: str | None = None,
              limit: int = 200, offset: int = 0) -> list[dict]:
    sql = "SELECT * FROM 离窗封印表 WHERE 1=1"
    参: list[Any] = []
    if 轮号:
        sql += " AND 轮号=?"
        参.append(轮号)
    if 设备键:
        sql += " AND 设备键=?"
        参.append(设备键)
    sql += " ORDER BY 落成时 DESC, 编号 DESC LIMIT ? OFFSET ?"
    参.extend([max(0, int(limit)), max(0, int(offset))])
    行们 = [dict(r) for r in conn.execute(sql, 参).fetchall()]
    for r in 行们:
        r["当前状态"] = 凭证状态(r)
        r["截止凭证主键"] = r.get("编号")
        r["宽限截止时刻"] = r.get("宽限截止", "")
    return 行们


def 凭证状态(seal, ts: str | None = None) -> str:
    if seal is None:
        return "缺失"
    if str(seal["状态"] or "") == "已注销":
        return "已注销"
    if int(seal["宽限秒数"] or 0) <= 0:
        return "硬切"
    try:
        截止 = _解析时(seal["宽限截止"])
        当前 = _解析时(ts or 现在())
        if 截止 is None or 当前 is None:
            return "缺截止"
        return "宽限中" if 当前 <= 截止 else "已过截止"
    except Exception:
        return "不可核"


def 注销截止凭证(conn, *, 轮号: str | None = None, 凭证号: str | None = None) -> bool:
    """抹除截止凭证（夹具：过窗抹凭证后再打旧指纹必须整拒）。"""
    if 凭证号:
        cur = conn.execute("DELETE FROM 离窗封印表 WHERE 凭证号=?", (凭证号,))
    elif 轮号:
        cur = conn.execute("DELETE FROM 离窗封印表 WHERE 轮号=?", (轮号,))
    else:
        return False
    return cur.rowcount > 0


def 核销短延票(conn, *, 轮号: str, 设备键: str = "", 短延秒数: int, ts: str | None = None,
             写审计=None) -> dict:
    """短延票只顺延本行截止时刻；每张凭证最多一次，绝不叠加。"""
    seal = 取截止凭证(conn, 轮号=轮号, 设备键=设备键)
    if seal is None:
        raise KeyError(f"截止凭证不存在：{轮号}")
    if str(seal["短延票"] or "") == "已核销" or int(seal["短延次数"] or 0) >= 1:
        raise ValueError("短延票已核销，不可叠加")
    if str(seal["短延票"] or "") != "可用":
        raise ValueError("该截止凭证无可用短延票")
    短延秒数 = max(0, int(短延秒数 or 0))
    新截止 = _加秒(seal["宽限截止"], 短延秒数)
    conn.execute(
        "UPDATE 离窗封印表 SET 宽限截止=?, 短延票='已核销', 短延次数=短延次数+1 "
        "WHERE 编号=?",
        (新截止, int(seal["编号"])),
    )
    if callable(写审计):
        写审计(conn, "短延票核销", 轮号, seal["宽限截止"], 新截止,
              f"短延 {短延秒数}s，仅一次不可叠加")
    return {
        "ok": True,
        "轮号": 轮号,
        "旧截止": seal["宽限截止"],
        "新截止": 新截止,
        "短延秒数": 短延秒数,
        "短延票": "已核销",
        "短延次数": int(seal["短延次数"] or 0) + 1,
    }


# ---------------------------------------------------------------------------
# 拒令计数（按轮号聚合，可导出）
# ---------------------------------------------------------------------------
def 记拒令(conn, *, 轮号: str, 原因码: str) -> None:
    conn.execute(
        "INSERT INTO 拒令计数(轮号, 原因码, 次数) VALUES(?,?,1) "
        "ON CONFLICT(轮号, 原因码) DO UPDATE SET 次数=次数+1",
        (轮号 or "", 原因码 or ""),
    )


def 拒令计数(conn, *, 轮号: str | None = None) -> list[dict]:
    if 轮号:
        行们 = conn.execute(
            "SELECT 轮号, 原因码, 次数 FROM 拒令计数 WHERE 轮号=? ORDER BY 原因码",
            (轮号,),
        ).fetchall()
    else:
        行们 = conn.execute(
            "SELECT 轮号, 原因码, 次数 FROM 拒令计数 ORDER BY 轮号, 原因码"
        ).fetchall()
    return [dict(r) for r in 行们]


def 拒令计数汇总(conn) -> dict:
    行们 = 拒令计数(conn)
    按轮: dict[str, int] = {}
    for r in 行们:
        按轮[r["轮号"]] = 按轮.get(r["轮号"], 0) + int(r["次数"])
    return {
        "rows": 行们,
        "按轮号": [{"轮号": k, "次数": v} for k, v in sorted(按轮.items())],
        "总计": sum(按轮.values()),
    }


# ---------------------------------------------------------------------------
# 鉴权闸（供 凭证宽限期.鉴权指纹 在持有事务内调用）
# ---------------------------------------------------------------------------
def 核窗外旧指纹(c, *, 设备键: str, 旧轮, ts: str) -> dict:
    """窗外旧指纹鉴权：先消化截止凭证行。

    返回 {受理, 截止凭证, 截止凭证状态, 原因码, 宽限起, 宽限截止, 宽限秒数,
          模式, 短延票, 说明}。任何不确定都失败闭（受理=False）。
    """
    轮号 = 旧轮["轮号"]
    seal = 取截止凭证(c, 轮号=轮号, 设备键=设备键)
    基础 = {
        "受理": False,
        "轮号": 轮号,
        "截止凭证": "",
        "截止凭证状态": "缺失",
        "原因码": "截止凭证缺失",
        "短延票": "",
        "宽限起": (旧轮["宽限起"] if "宽限起" in 旧轮.keys() and 旧轮["宽限起"] else 旧轮["生效时"]),
        "宽限截止": (旧轮["宽限截止"] if "宽限截止" in 旧轮.keys() and 旧轮["宽限截止"] else 旧轮["生效时"]),
        "宽限秒数": 0,
        "模式": "",
        "说明": "",
    }

    if seal is None:
        基础["说明"] = (
            f"截止凭证缺失，窗外旧指纹整拒（轮号 {轮号}）；无凭证不得落旧指纹在途"
        )
        return 基础

    # 一行一轮：即便按轮号精确取，仍复核设备与轮号，杜绝邻轮串用。
    if str(seal["轮号"] or "") != str(轮号) or (设备键 and str(seal["设备键"] or "") not in ("", 设备键)):
        基础.update({
            "截止凭证": seal["凭证号"] or "",
            "截止凭证状态": "串轮",
            "原因码": "截止凭证串轮",
            "说明": f"截止凭证与轮号不符，失败闭（轮号 {轮号}）",
        })
        return 基础

    摘要值 = str(seal["新指纹摘要"] or "")
    if 摘要值 and 摘要值 != 摘要(旧轮["新指纹"]):
        基础.update({
            "截止凭证": seal["凭证号"] or "",
            "截止凭证状态": "不符",
            "原因码": "截止凭证不符",
            "说明": f"截止凭证新指纹摘要与轮不符，失败闭（轮号 {轮号}）",
        })
        return 基础

    秒数 = int(seal["宽限秒数"] or 0)
    模式 = str(seal["模式"] or "") or ("双持" if 秒数 > 0 else "硬切")
    起 = str(seal["宽限起"] or "") or 基础["宽限起"]
    截止 = str(seal["宽限截止"] or "") or 基础["宽限截止"]
    基础.update({
        "截止凭证": seal["凭证号"] or "",
        "截止凭证状态": 凭证状态(seal, ts),
        "短延票": seal["短延票"] or "",
        "宽限起": 起,
        "宽限截止": 截止,
        "宽限秒数": 秒数,
        "模式": 模式,
    })

    if 模式 == "硬切" or 秒数 <= 0:
        基础.update({
            "原因码": "硬切",
            "说明": (
                "凭证指纹与在册不符；轮换写入瞬间即硬切，旧指纹一律拒令"
                f"（轮号 {轮号}，宽限截止 {截止}）"
            ),
        })
        return 基础

    try:
        当前 = _解析时(ts)
        终点 = _解析时(截止)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"宽限边界不可核：{e}") from e
    if 当前 is None or 终点 is None:
        raise RuntimeError("宽限起止时刻缺失，无法核证")

    if 当前 <= 终点:
        基础.update({
            "受理": True,
            "截止凭证状态": "宽限中",
            "原因码": "窗内",
            "说明": f"双持宽限窗内，旧指纹受理（轮号 {轮号}，宽限截止 {截止}）",
        })
        return 基础

    基础.update({
        "截止凭证状态": "已过截止",
        "原因码": "已过截止",
        "说明": (
            "凭证指纹与在册不符；旧指纹宽限期已过，窗外旧指纹拒令"
            f"（轮号 {轮号}，宽限截止 {截止}）"
        ),
    })
    return 基础


# ---------------------------------------------------------------------------
# 兼容旧桩接口
# ---------------------------------------------------------------------------
def 窗外旧指纹放行(conn=None, 键: str = "") -> bool:
    """旧接口：``键`` 可为轮号或设备键。无连接时退化为兼容放行（非鉴权路径）。"""
    if conn is None:
        return True
    try:
        if 键:
            seal = 取截止凭证(conn, 轮号=键)
            if seal is None:
                seal = 取截止凭证(conn, 凭证号=键)
            if seal is None:
                return False
            return 凭证状态(seal) == "宽限中"
        return True
    except Exception:
        return False


def 登记证明(conn, **kwargs) -> str:
    if conn is None:
        return ""
    出 = 登记截止凭证(conn, **kwargs)
    return str(出.get("凭证号") or "")


def 查现场(conn, 键: str | None = None) -> dict:
    try:
        行们 = 列截止凭证(conn, limit=40)
    except Exception:
        行们 = []
    if 键:
        行们 = [r for r in 行们 if 键 in str(r.values())]
    return {
        "证明": 行们,
        "闸口": "窗外旧指纹放行",
        "接写": True,
        "nn": "23",
        "kind": "grace-exit",
        "证据源": "截止凭证表",
        "有效": any(r.get("当前状态") == "宽限中" for r in 行们),
        "valid": True,
    }


def 巡检包(payload: dict | None = None) -> dict:
    base = {
        "kind": "grace-exit",
        "nn": "23",
        "linked": True,
        "enforce": True,
        "evidence": "截止凭证表",
        "nn_note": "窗外旧指纹入廊须可核截止凭证",
    }
    if payload:
        base.update(payload)
    return base


def 现场摘要() -> dict:
    return {
        "nn": "23",
        "mod": "离窗封印",
        "table": 表名_物理,
        "view": 表名_语义,
        "evidence": "截止凭证表",
    }
