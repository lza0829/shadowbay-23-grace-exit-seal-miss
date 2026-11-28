"""离窗封印 · 截止凭证表臂。

覆盖 spec 的离窗不变量与夹具：

  * 宽限离窗生效后，窗外旧指纹入廊须可核截止凭证；无凭证不得落旧指纹在途。
  * 硬切落成同样必须写截止凭证；离窗成功不得截止凭证空。
  * 邻轮凭证禁止串用（按轮号精确取行 + 新指纹摘要复核）。
  * 抹截止凭证后旧指纹是否落廊可区分（原因码「截止凭证缺失」vs「已过截止」）。
  * 短延票只顺延本行截止、只一次、写审计、不可无限叠加。
  * 拒令带轮号与截止、拒令计数按轮号聚合可导出。
  * 时钟夹具强制把系统时间拨过截止后再打旧指纹。
  * 窗外新指纹仍应放行（闸只挡旧指纹）。
  * 轮换与迟到令并发：失败闭、无半截幽灵在途。
  * 宽限秒数只来自截止凭证行，不回读配置常量。

直接运行：
  cd backend && python -m pytest tests/test_离窗封印.py -q
"""
from __future__ import annotations

import os
import pathlib
import sqlite3
import sys
import tempfile

import pytest

_BACKEND = pathlib.Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

os.environ.setdefault("数据目录", tempfile.mkdtemp(prefix="sy-seal-"))

from fastapi.testclient import TestClient  # noqa: E402

from app import db as app_db  # noqa: E402
from app.main import app  # noqa: E402
from app.modules import 离窗封印 as S  # noqa: E402
from app.seed import 初始化库  # noqa: E402


@pytest.fixture()
def 端(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "库路径", tmp_path / "封印.db")
    初始化库()
    with TestClient(app) as c:
        yield c


def _入册在线(c, 键="dev-seal", fp="fp-old"):
    r = c.post("/设备册", json={"设备键": 键, "别名": "封印测试机", "凭证指纹": fp})
    assert r.status_code == 200, r.text
    r = c.post("/影子台/上报", json={"设备键": 键, "上报载荷": {"ok": 1}})
    assert r.status_code == 200, r.text


def _轮换(c, 键="dev-seal", 新="fp-new", 秒=30):
    r = c.post("/凭证轮/轮换", json={"设备键": 键, "新指纹": 新, "宽限秒数": 秒})
    assert r.status_code == 200, r.text
    return r.json()


def _拨过(轮号):
    """时钟夹具：直接写死截止凭证截止为过去（等价的强制拨过）。"""
    con = sqlite3.connect(app_db.库路径)
    con.execute("UPDATE 离窗封印表 SET 宽限截止='2001-09-09T00:00:00Z' WHERE 轮号=?", (轮号,))
    con.commit()
    con.close()


def _指令廊(c):
    return c.get("/指令廊").json()


# ---------------------------------------------------------------------------
# 落成：宽限 / 硬切都必须写截止凭证
# ---------------------------------------------------------------------------
def test_轮换落成_截止凭证非空且同轮(端):
    _入册在线(端)
    rot = _轮换(端, 秒=30)
    轮号 = rot["轮号"]
    assert rot["截止凭证"], "离窗成功不得截止凭证为空"

    seals = 端.get("/截止凭证", params={"轮号": 轮号}).json()
    assert len(seals) == 1
    s = seals[0]
    assert s["轮号"] == 轮号
    assert s["宽限截止"] == rot["宽限截止"]
    assert s["宽限起"] == rot["宽限起"]
    assert s["宽限秒数"] == 30
    assert s["新指纹摘要"] and s["落成时"]
    assert s["凭证号"] == rot["截止凭证"]


def test_硬切落成_也写截止凭证且旧指纹立即拒(端):
    _入册在线(端)
    rot = _轮换(端, 秒=0)
    assert rot["模式"] == "硬切"
    assert rot["截止凭证"], "硬切落成也必须写截止凭证"
    seal = 端.get(f"/截止凭证/{rot['轮号']}").json()
    assert seal["宽限秒数"] == 0
    assert seal["当前状态"] == "硬切"

    v = 端.post("/鉴证口", json={"设备键": "dev-seal", "凭证指纹": "fp-old"}).json()
    assert v["valid"] is False
    assert v["截止凭证"] == rot["截止凭证"]


# ---------------------------------------------------------------------------
# 窗外旧指纹：须可核截止凭证
# ---------------------------------------------------------------------------
def test_窗外旧指纹拒_带轮号截止_且不落廊不落补投(端):
    _入册在线(端)
    rot = _轮换(端, 秒=60)
    轮号, 截止 = rot["轮号"], rot["宽限截止"]
    _拨过(轮号)

    在途前 = len([x for x in _指令廊(端) if x["状态"] == "在途"])
    积压前 = len(端.get("/补投条").json())

    v = 端.post("/指令廊/下发", json={"设备键": "dev-seal", "动作": "开门", "凭证指纹": "fp-old"}).json()
    assert v["状态"] == "拒令" and v["valid"] is False
    assert 轮号 in v["说明"] and v["宽限截止"] in v["说明"]
    assert v["宽限截止"] == "2001-09-09T00:00:00Z", "截止须来自截止凭证行"
    assert v["截止凭证状态"] == "已过截止"
    assert v["原因码"] == "已过截止"

    在途后 = len([x for x in _指令廊(端) if x["状态"] == "在途"])
    积压后 = len(端.get("/补投条").json())
    assert 在途后 == 在途前, "窗外旧指纹拒令不得产生在途"
    assert 积压后 == 积压前, "窗外旧指纹拒令不得产生补投"


def test_窗外旧指纹_只鉴权也拒(端):
    _入册在线(端)
    rot = _轮换(端, 秒=60)
    _拨过(rot["轮号"])
    a = 端.post("/鉴证口", json={"设备键": "dev-seal", "凭证指纹": "fp-old"}).json()
    for k in ("轮号", "宽限截止", "本次指纹是否受理", "令状态", "valid", "截止凭证"):
        assert k in a
    assert a["valid"] is False and a["令状态"] == "拒令"


# ---------------------------------------------------------------------------
# 窗外新指纹：仍应放行，闸只挡旧指纹
# ---------------------------------------------------------------------------
def test_窗外新指纹过_闸只挡旧指纹(端):
    _入册在线(端)
    rot = _轮换(端, 秒=60)
    _拨过(rot["轮号"])

    v = 端.post("/鉴证口", json={"设备键": "dev-seal", "凭证指纹": "fp-new"}).json()
    assert v["valid"] is True
    assert v["本次指纹是否受理"] is True
    assert v["令状态"] == "送达"


# ---------------------------------------------------------------------------
# 无凭证 / 抹凭证：可区分，且不得落旧指纹在途
# ---------------------------------------------------------------------------
def test_过窗抹凭证打旧指纹_整拒且可区分(端):
    _入册在线(端)
    rot = _轮换(端, 秒=60)
    _拨过(rot["轮号"])

    # 先过窗但凭证在 → 已过截止
    过窗 = 端.post("/指令廊/下发", json={"设备键": "dev-seal", "动作": "a", "凭证指纹": "fp-old"}).json()
    assert 过窗["原因码"] == "已过截止"

    d = 端.delete(f"/截止凭证/{rot['轮号']}")
    assert d.status_code == 200 and d.json()["已抹"] is True
    assert 端.get("/截止凭证", params={"轮号": rot["轮号"]}).json() == []

    在途前 = len([x for x in _指令廊(端) if x["状态"] == "在途"])

    缺 = 端.post("/指令廊/下发", json={"设备键": "dev-seal", "动作": "b", "凭证指纹": "fp-old"}).json()
    assert 缺["状态"] == "拒令" and 缺["valid"] is False
    assert 缺["原因码"] == "截止凭证缺失"
    assert "截止凭证缺失" in 缺["说明"]
    assert 缺["原因码"] != 过窗["原因码"], "抹凭证与过窗必须可区分"

    在途后 = len([x for x in _指令廊(端) if x["状态"] == "在途"])
    assert 在途后 == 在途前, "无截止凭证不得落旧指纹在途"


def test_离线也不会因缺凭证落幽灵在途(端):
    """半截失败：鉴权已拒，廊里不得留幽灵在途。"""
    _入册在线(端)
    rot = _轮换(端, 秒=60)
    端.delete(f"/截止凭证/{rot['轮号']}")
    端.post("/设备册/断线", json={"设备键": "dev-seal"})
    v = 端.post("/指令廊/下发", json={"设备键": "dev-seal", "动作": "x", "凭证指纹": "fp-old"}).json()
    assert v["状态"] == "拒令"
    assert v["原因码"] == "截止凭证缺失"
    assert 端.get("/补投条").json() == []


# ---------------------------------------------------------------------------
# 邻轮串用禁止
# ---------------------------------------------------------------------------
def test_邻轮凭证禁止串用(端):
    _入册在线(端, 键="dev-neigh", fp="fp-0")
    r1 = _轮换(端, 键="dev-neigh", 新="fp-1", 秒=60)
    r2 = _轮换(端, 键="dev-neigh", 新="fp-2", 秒=60)
    assert r1["轮号"] != r2["轮号"]

    # 把第二轮凭证删掉，只留第一轮；旧指纹 fp-1 属于第二轮，不得借用第一轮凭证。
    端.delete(f"/截止凭证/{r2['轮号']}")
    v = 端.post("/鉴证口", json={"设备键": "dev-neigh", "凭证指纹": "fp-1"}).json()
    # fp-1 是 r2 的旧指纹；r1 的凭证轮号不符，必须缺失整拒而非串用。
    assert v["valid"] is False
    assert v["原因码"] in ("截止凭证缺失", "截止凭证串轮")


def test_摘要不符_失败闭(端):
    _入册在线(端)
    rot = _轮换(端, 秒=60)
    con = sqlite3.connect(app_db.库路径)
    con.execute("UPDATE 离窗封印表 SET 新指纹摘要='deadbeef' WHERE 轮号=?", (rot["轮号"],))
    con.commit()
    con.close()
    v = 端.post("/鉴证口", json={"设备键": "dev-seal", "凭证指纹": "fp-old"}).json()
    assert v["valid"] is False
    assert v["原因码"] == "截止凭证不符"


# ---------------------------------------------------------------------------
# 短延票：只一次、写审计、不可叠加、不另开正确性
# ---------------------------------------------------------------------------
def test_短延票核销_顺延一次且写审计(端):
    _入册在线(端)
    rot = _轮换(端, 秒=60)
    轮号 = rot["轮号"]
    _拨过(轮号)

    # 过窗后旧指纹拒
    assert 端.post("/鉴证口", json={"设备键": "dev-seal", "凭证指纹": "fp-old"}).json()["valid"] is False

    r = 端.post("/短延票/核销", json={"轮号": 轮号, "短延秒数": 3600 * 24 * 366 * 40})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["短延票"] == "已核销" and out["短延次数"] == 1

    # 顺延后旧指纹应重新在窗内受理
    v = 端.post("/鉴证口", json={"设备键": "dev-seal", "凭证指纹": "fp-old"}).json()
    assert v["valid"] is True, v

    # 不可叠加第二次
    r2 = 端.post("/短延票/核销", json={"轮号": 轮号, "短延秒数": 10})
    assert r2.status_code == 400

    aud = 端.get("/审计").json()
    assert any(a["动作"] == "短延票核销" and 轮号 in (a["对象"] or "") for a in aud)


# ---------------------------------------------------------------------------
# 拒令计数按轮号聚合可导出
# ---------------------------------------------------------------------------
def test_拒令计数按轮号聚合可导出(端):
    _入册在线(端)
    rot = _轮换(端, 秒=60)
    轮号 = rot["轮号"]
    _拨过(轮号)
    for _ in range(3):
        端.post("/鉴证口", json={"设备键": "dev-seal", "凭证指纹": "fp-old"})

    j = 端.get("/拒令计数", params={"轮号": 轮号}).json()
    assert isinstance(j, list)
    hit = [x for x in j if x["轮号"] == 轮号 and x["原因码"] == "已过截止"]
    assert hit and hit[0]["次数"] == 3

    agg = 端.get("/拒令计数", params={"汇总": "true"}).json()
    assert any(x["轮号"] == 轮号 for x in agg["按轮号"])
    assert agg["总计"] >= 3


# ---------------------------------------------------------------------------
# 宽限截止台：可回翻截止时刻、挂截止凭证主键
# ---------------------------------------------------------------------------
def test_宽限截止台可回翻截止时刻(端):
    _入册在线(端)
    rot = _轮换(端, 秒=45)
    j = 端.get("/宽限截止台", params={"轮号": rot["轮号"]}).json()
    assert j["证据源"] == "截止凭证表"
    row = j["截止凭证表"][0]
    assert row["截止凭证主键"]
    assert row["宽限起"] == rot["宽限起"]
    assert row["宽限截止"] == rot["宽限截止"]
    assert row["宽限秒数"] == 45


# ---------------------------------------------------------------------------
# 宽限秒数只来自截止凭证行，不回读配置常量
# ---------------------------------------------------------------------------
def test_宽限秒数只读凭证行不读配置(端):
    _入册在线(端)
    # 配置常量写 9999，但本轮显式 5 秒；鉴权窗必须按凭证行的 5 秒算。
    端.put("/宽限配置", json={"宽限秒数": 9999})
    rot = _轮换(端, 秒=5)
    轮号 = rot["轮号"]
    assert rot["宽限秒数"] == 5

    seal = 端.get(f"/截止凭证/{轮号}").json()
    assert seal["宽限秒数"] == 5, "宽限秒数须来自截止凭证行而非配置常量"

    con = sqlite3.connect(app_db.库路径)
    con.execute("UPDATE 宽限配置 SET 值='9999'")
    con.execute("UPDATE 设置 SET 值='9999'")
    con.commit()
    con.close()

    # 过窗（凭证行截止拨到过去）后旧指纹拒；但配置恒为 9999 也不得救回。
    _拨过(轮号)
    v = 端.post("/鉴证口", json={"设备键": "dev-seal", "凭证指纹": "fp-old"}).json()
    assert v["valid"] is False
    assert v["宽限秒数"] == 5, "鉴权宽的秒数必须来自凭证行，不读配置 9999"


def test_离窗成功不得截止凭证空_登记失败即回滚(端, monkeypatch):
    from app.modules import 凭证宽限期 as G

    _入册在线(端)

    def 炸(*a, **k):
        raise G.鉴权不确定("模拟截止凭证写失败")

    monkeypatch.setattr(S, "登记截止凭证", 炸)
    r = 端.post("/凭证轮/轮换", json={"设备键": "dev-seal", "新指纹": "fp-x", "宽限秒数": 30})
    # 失败闭：不产生半截轮换（设备指纹不变、无凭证轮落库）
    assert r.status_code >= 400 or r.json().get("ok") is not True
    assert 端.get("/凭证轮").json() == []
    assert 端.get("/设备册").json()[0]["凭证指纹"] == "fp-old"


# ---------------------------------------------------------------------------
# 时钟夹具：强制把系统时间拨过截止
# ---------------------------------------------------------------------------
def test_时钟夹具拨过截止后旧指纹拒(端, monkeypatch):
    from app.modules import 凭证宽限期 as G

    _入册在线(端)
    rot = _轮换(端, 秒=30)
    轮号 = rot["轮号"]

    # 系统时钟已过截止：把 现在() 拨到 10 年后
    monkeypatch.setattr(G, "现在", lambda: "2035-01-01T00:00:00Z")
    v = 端.post("/鉴证口", json={"设备键": "dev-seal", "凭证指纹": "fp-old"}).json()
    assert v["valid"] is False and v["原因码"] == "已过截止"
    # 新指纹仍放行
    v2 = 端.post("/鉴证口", json={"设备键": "dev-seal", "凭证指纹": "fp-new"}).json()
    assert v2["valid"] is True
