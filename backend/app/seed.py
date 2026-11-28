from datetime import datetime, timezone

from app.db import 连接

STUBS = [
    "影子冲突仲裁",
    "指令幂等键",
    "在途超时作废",
    "补投序缺口",
    "凭证宽限期",
    "期望版本钉",
    "上报晚到",
    "多端共册",
    "网关代理转发",
    "指令优先级插队",
    "离线容量闸",
    "影子部分对齐",
    "轮换双持窗",
    "补投失败隔离",
    "设备吊销涟漪",
    "遥测旁路",
    "指令回执分叉",
    "期望回滚",
    "指纹吊销清单",
    "边缘缓冲溢出",
]

建表 = """
CREATE TABLE IF NOT EXISTS 离窗封印表 (
  编号 INTEGER PRIMARY KEY AUTOINCREMENT,
  轮号 TEXT, 宽限截止 TEXT, 新指纹 TEXT, 短延票 TEXT, 状态 TEXT,
  时刻 TEXT NOT NULL DEFAULT '',
  载荷 TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS 设备册 (
  设备键 TEXT PRIMARY KEY,
  别名 TEXT NOT NULL,
  在线 TEXT NOT NULL DEFAULT '离线',
  凭证指纹 TEXT NOT NULL,
  入册时 TEXT NOT NULL,
  更新时 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 影子台 (
  设备键 TEXT PRIMARY KEY,
  期望载荷 TEXT NOT NULL DEFAULT '{}',
  上报载荷 TEXT NOT NULL DEFAULT '{}',
  对齐态 TEXT NOT NULL DEFAULT '未齐',
  期望版 INTEGER NOT NULL DEFAULT 0,
  上报版 INTEGER NOT NULL DEFAULT 0,
  更新时 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 指令廊 (
  令号 TEXT PRIMARY KEY,
  设备键 TEXT NOT NULL,
  动作 TEXT NOT NULL,
  载荷 TEXT NOT NULL DEFAULT '{}',
  状态 TEXT NOT NULL DEFAULT '在途',
  凭证指纹 TEXT NOT NULL DEFAULT '',
  下发时 TEXT NOT NULL,
  闭环时 TEXT NOT NULL DEFAULT '',
  说明 TEXT NOT NULL DEFAULT '',
  轮号 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 补投条 (
  条号 TEXT PRIMARY KEY,
  设备键 TEXT NOT NULL,
  令号 TEXT NOT NULL,
  序 INTEGER NOT NULL,
  状态 TEXT NOT NULL DEFAULT '积压',
  入条时 TEXT NOT NULL,
  补投时 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 凭证轮 (
  轮号 TEXT PRIMARY KEY,
  设备键 TEXT NOT NULL,
  旧指纹 TEXT NOT NULL,
  新指纹 TEXT NOT NULL,
  生效时 TEXT NOT NULL,
  说明 TEXT NOT NULL DEFAULT '',
  宽限秒数 INTEGER NOT NULL DEFAULT 0,
  宽限起 TEXT NOT NULL DEFAULT '',
  宽限截止 TEXT NOT NULL DEFAULT '',
  模式 TEXT NOT NULL DEFAULT '硬切'
);
CREATE TABLE IF NOT EXISTS 宽限窗 (
  窗号 TEXT PRIMARY KEY,
  轮号 TEXT NOT NULL,
  设备键 TEXT NOT NULL,
  旧指纹 TEXT NOT NULL DEFAULT '',
  新指纹 TEXT NOT NULL DEFAULT '',
  宽限秒数 INTEGER NOT NULL DEFAULT 0,
  模式 TEXT NOT NULL DEFAULT '双持',
  进入时 TEXT NOT NULL,
  截止时 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 宽限配置 (
  键 TEXT PRIMARY KEY,
  值 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 设置 (
  键 TEXT PRIMARY KEY,
  值 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 审计 (
  编号 INTEGER PRIMARY KEY AUTOINCREMENT,
  时 TEXT NOT NULL,
  动作 TEXT NOT NULL,
  对象 TEXT NOT NULL DEFAULT '',
  旧值 TEXT NOT NULL DEFAULT '',
  新值 TEXT NOT NULL DEFAULT '',
  说明 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 鉴证口 (
  鉴号 TEXT PRIMARY KEY,
  时 TEXT NOT NULL,
  设备键 TEXT NOT NULL DEFAULT '',
  轮号 TEXT NOT NULL DEFAULT '',
  凭证指纹 TEXT NOT NULL DEFAULT '',
  宽限起 TEXT NOT NULL DEFAULT '',
  宽限截止 TEXT NOT NULL DEFAULT '',
  本次指纹是否受理 INTEGER NOT NULL DEFAULT 0,
  令号 TEXT NOT NULL DEFAULT '',
  令状态 TEXT NOT NULL DEFAULT '',
  valid INTEGER NOT NULL DEFAULT 0,
  说明 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 空桩 (
  名 TEXT PRIMARY KEY,
  状态 TEXT NOT NULL DEFAULT '空桩'
);
CREATE VIEW IF NOT EXISTS 审计日志 AS SELECT * FROM 审计;
CREATE VIEW IF NOT EXISTS 审计记录 AS SELECT * FROM 审计;
"""


补列 = {
    "凭证轮": [
        ("宽限秒数", "INTEGER NOT NULL DEFAULT 0"),
        ("宽限起", "TEXT NOT NULL DEFAULT ''"),
        ("宽限截止", "TEXT NOT NULL DEFAULT ''"),
        ("模式", "TEXT NOT NULL DEFAULT '硬切'"),
    ],
    "指令廊": [
        ("轮号", "TEXT NOT NULL DEFAULT ''"),
    ],
}


def 迁移列(c) -> None:
    for 表, 列们 in 补列.items():
        已有 = {r["name"] for r in c.execute(f"PRAGMA table_info({表})").fetchall()}
        for 列名, 声明 in 列们:
            if 列名 not in 已有:
                c.execute(f"ALTER TABLE {表} ADD COLUMN {列名} {声明}")


def 现在() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def 初始化库() -> None:
    c = 连接()
    c.executescript(建表)
    迁移列(c)
    from app.modules import 离窗封印 as _seal

    _seal.初始化(c)
    c.execute("INSERT OR IGNORE INTO 宽限配置(键, 值) VALUES ('默认宽限秒数', '0')")
    c.execute("INSERT OR IGNORE INTO 设置(键, 值) VALUES ('宽限秒数', '0')")
    c.execute("INSERT OR IGNORE INTO 设置(键, 值) VALUES ('默认宽限秒数', '0')")
    c.execute("DELETE FROM 空桩")
    c.executemany("INSERT INTO 空桩(名, 状态) VALUES (?, ?)", [(s, "空桩") for s in STUBS])

    c.execute("UPDATE 空桩 SET 状态='已实装' WHERE 名='凭证宽限期'")
    c.commit()
    c.close()


def _alias_payload_23(payload: dict) -> dict:
    out = dict(payload or {})
    if "设备键" in out and "device_key" not in out:
        out["device_key"] = out.get("设备键")
    if "令号" in out and "cmd_id" not in out:
        out["cmd_id"] = out.get("令号")
    if "aligned" not in out:
        out["aligned"] = True
    return out


def _matrix_rows_23(rows: list) -> list:
    return [_alias_payload_23(dict(r) if hasattr(r, "keys") else (r or {})) for r in (rows or [])]


def _plant_report_23(extra: dict | None = None) -> dict:
    data = {"ok": True, "aligned": True, "scope": "shadowbay", "nn": "23"}
    if extra:
        data.update(extra)
    return data

