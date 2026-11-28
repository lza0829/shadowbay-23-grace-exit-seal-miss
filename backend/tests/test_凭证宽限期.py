
"""凭证宽限期 · 三条必备自动化 + 时钟边界 / 落库审计 / 并发失败闭。

三条主自动化（spec 点名）：
  1. test_轮换后窗内_旧指纹受理
  2. test_窗外_旧指纹拒令（说明带轮号与截止时刻）
  3. test_窗外_新指纹对照仍受理（夹具不可省）

另含：
  - 真实时钟窗界前后各一枪，断言受理→拒令的切换时刻差落在配置窗长附近；
  - 宽限秒数落库可改、变更写审计；
  - 宽限起止物化可核（凭证轮列 + 宽限窗表同值）；
  - 轮换与下发并发不产生 5xx / 错票，鉴权不确定时失败闭。

直接运行：
  cd backend && python -m pytest tests/test_凭证宽限期.py -v -s
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile
import threading
import time

import pytest

_BACKEND = pathlib.Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


os.environ.setdefault("数据目录", tempfile.mkdtemp(prefix="sy-grace-"))

from fastapi.testclient import TestClient  

from app import db as app_db  
from app.main import app  
from app.seed import 初始化库  


@pytest.fixture()
def 端(tmp_path, monkeypatch):
    """每个用例一个全新 SQLite 文件，保证隔离。"""
    monkeypatch.setattr(app_db, "库路径", tmp_path / "宽限.db")
    初始化库()
    with TestClient(app) as c:
        yield c


def _入册在线(c: TestClient, 键="dev-gt",  fp="fp-old"):
    r = c.post("/设备册", json={"设备键": 键, "别名": "宽限测试机", "凭证指纹": fp})
    assert r.status_code == 200, r.text
    
    r = c.post("/影子台/上报", json={"设备键": 键, "上报载荷": {"ok": 1}})
    assert r.status_code == 200, r.text


def _轮换设宽限(c: TestClient, 键="dev-gt", 新="fp-new", 秒=30):
    r = c.post("/凭证轮/轮换", json={"设备键": 键, "新指纹": 新, "宽限秒数": 秒})
    assert r.status_code == 200, r.text
    return r.json()





def test_轮换后窗内_旧指纹受理(端):
    _入册在线(端)
    rot = _轮换设宽限(端, 秒=30)
    轮号, 截止 = rot["轮号"], rot["宽限截止"]
    assert 轮号 and 截止 and rot["宽限起"]

    
    r = 端.post("/鉴证口", json={"设备键": "dev-gt", "凭证指纹": "fp-old", "动作": "读配置"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["本次指纹是否受理"] is True
    assert v["valid"] is True
    assert v["令状态"] in ("送达", "在途")
    assert v["轮号"] == 轮号
    assert v["宽限截止"] == 截止

    
    rows = 端.get("/指令廊").json()
    hit = [x for x in rows if x["令号"] == v["令号"]]
    assert hit and hit[0]["轮号"] == 轮号


def test_窗外_旧指纹拒令_说明带轮号与截止时刻(端):
    _入册在线(端)
    rot = _轮换设宽限(端, 秒=60)
    轮号, 截止 = rot["轮号"], rot["宽限截止"]


    import sqlite3

    con = sqlite3.connect(app_db.库路径)
    con.execute("UPDATE 离窗封印表 SET 宽限截止='2001-09-09T00:00:00Z' WHERE 轮号=?", (轮号,))
    con.execute("UPDATE 凭证轮 SET 宽限截止='2001-09-09T00:00:00Z' WHERE 轮号=?", (轮号,))
    con.execute("UPDATE 宽限窗 SET 截止时='2001-09-09T00:00:00Z' WHERE 轮号=?", (轮号,))
    con.commit()
    con.close()

    r = 端.post("/指令廊/下发", json={"设备键": "dev-gt", "动作": "开门", "凭证指纹": "fp-old"})
    assert r.status_code == 200
    v = r.json()
    assert v["状态"] == "拒令" and v["valid"] is False
    
    assert 轮号 in v["说明"]
    assert "2001-09-09T00:00:00Z" in v["说明"]

    
    a = 端.post("/鉴证口", json={"设备键": "dev-gt", "凭证指纹": "fp-old"}).json()
    for k in ("轮号", "宽限截止", "本次指纹是否受理", "令状态", "valid"):
        assert k in a
    assert a["valid"] is False and a["令状态"] == "拒令"


def test_窗外_新指纹对照仍受理(端):
    """窗外新指纹对照夹具不可省：同一过期窗口下，新指纹必须照常受理。"""
    _入册在线(端)
    rot = _轮换设宽限(端, 秒=60)
    轮号 = rot["轮号"]

    import sqlite3

    con = sqlite3.connect(app_db.库路径)
    con.execute("UPDATE 离窗封印表 SET 宽限截止='2001-09-09T00:00:00Z' WHERE 轮号=?", (轮号,))
    con.execute("UPDATE 凭证轮 SET 宽限截止='2001-09-09T00:00:00Z' WHERE 轮号=?", (轮号,))
    con.commit()
    con.close()

    r = 端.post("/鉴证口", json={"设备键": "dev-gt", "凭证指纹": "fp-new"})
    assert r.status_code == 200
    v = r.json()
    assert v["valid"] is True
    assert v["本次指纹是否受理"] is True
    assert v["令状态"] == "送达"





def test_窗界前后各一枪_受理切拒令的时刻差(端):
    _入册在线(端)
    G秒 = 2
    t0 = time.monotonic()
    rot = _轮换设宽限(端, 秒=G秒)
    轮号 = rot["轮号"]

    
    before = 端.post("/鉴证口", json={"设备键": "dev-gt", "凭证指纹": "fp-old"}).json()
    assert before["valid"] is True, before

    
    首次拒令时刻 = None
    曾受理 = False
    deadline = time.monotonic() + G秒 + 6
    while time.monotonic() < deadline:
        v = 端.post("/鉴证口", json={"设备键": "dev-gt", "凭证指纹": "fp-old"}).json()
        if v["valid"] is False and v["令状态"] == "拒令":
            首次拒令时刻 = time.monotonic()
            break
        曾受理 = True
        time.sleep(0.1)

    assert 曾受理, "窗内应当至少出现一次受理"
    assert 首次拒令时刻 is not None, "过窗后旧指纹未在限定时间内转为拒令"
    时差 = 首次拒令时刻 - t0
    
    assert G秒 - 0.6 <= 时差 <= G秒 + 2.5, f"受理→拒令时刻差异常：{时差:.2f}s（配置窗 {G秒}s）"
    assert 轮号 in v["说明"] and v["宽限截止"]

    
    assert 端.post("/鉴证口", json={"设备键": "dev-gt", "凭证指纹": "fp-new"}).json()["valid"] is True





def test_宽限秒数落库可改_变更写审计(端):
    r = 端.put("/宽限配置", json={"宽限秒数": 45})
    assert r.status_code == 200 and r.json()["宽限秒数"] == 45

    
    r = 端.get("/宽限配置")
    assert r.json()["宽限秒数"] == 45

    
    r = 端.put("/设置", json={"键": "默认宽限秒数", "值": "12"})
    assert r.status_code == 200
    assert 端.get("/宽限配置").json()["宽限秒数"] == 12

    aud = 端.get("/审计").json()
    changes = [a for a in aud if a["动作"] in ("改宽限秒数", "改配置")]
    assert len(changes) >= 2
    assert any("45" in (a["新值"] or "") for a in changes)


def test_宽限起止物化_凭证轮列与窗表同值(端):
    _入册在线(端)
    rot = _轮换设宽限(端, 秒=10)
    轮号 = rot["轮号"]

    rows = 端.get("/凭证轮").json()
    row = next(x for x in rows if x["轮号"] == 轮号)
    assert row["宽限截止"] and row["宽限起"] and row["宽限秒数"] == 10

    wins = 端.get("/宽限窗").json()
    w = next(x for x in wins if x["轮号"] == 轮号)
    assert w["截止时"] == row["宽限截止"]
    assert w["进入时"] == row["宽限起"]

    
    from app.modules.凭证宽限期 import 解析时

    delta = (解析时(row["宽限截止"]) - 解析时(row["宽限起"])).total_seconds()
    assert delta == 10





def test_鉴权不确定时_失败闭拒令(端, monkeypatch):
    _入册在线(端)
    from app.modules import 凭证宽限期 as G

    def 炸(*a, **k):
        raise G.鉴权不确定("模拟时钟源不可读")

    monkeypatch.setattr(G, "鉴权指纹", 炸)
    r = 端.post("/指令廊/下发", json={"设备键": "dev-gt", "动作": "x", "凭证指纹": "fp-old"})
    assert r.status_code == 200
    v = r.json()
    assert v["状态"] == "拒令" and v["valid"] is False


def test_并发轮换与下发_无5xx且票号一致(端):
    _入册在线(端, 键="dev-mt", fp="fp-0")
    错误: list[Exception] = []
    结果: list[dict] = []
    闸 = threading.Barrier(12)

    def 轮换工(i):
        try:
            c = TestClient(app)
            闸.wait()
            r = c.post(
                "/凭证轮/轮换",
                json={"设备键": "dev-mt", "新指纹": f"fp-new-{i}", "宽限秒数": 0},
            )
            assert r.status_code == 200, r.text
        except Exception as e:  
            错误.append(e)

    def 下发工(i):
        try:
            c = TestClient(app)
            闸.wait()
            r = c.post(
                "/指令廊/下发",
                json={"设备键": "dev-mt", "动作": f"a{i}", "凭证指纹": "fp-0"},
            )
            assert r.status_code == 200, r.text
            结果.append(r.json())
        except Exception as e:  
            错误.append(e)

    ts = [threading.Thread(target=轮换工, args=(i,)) for i in range(6)]
    ds = [threading.Thread(target=下发工, args=(i,)) for i in range(6)]
    for t in ts + ds:
        t.start()
    for t in ts + ds:
        t.join(timeout=30)

    assert not 错误, 错误
    assert len(结果) == 6
    
    轮号集 = {x["轮号"] for x in 端.get("/凭证轮").json()}
    for v in 结果:
        assert v["状态"] in ("送达", "在途", "拒令")
        assert v.get("轮号", "") == "" or v["轮号"] in 轮号集
        assert 端.get("/指令廊").status_code == 200


def test_硬切模式_零秒轮换后立即拒令(端):
    """备选贯彻「硬切」：秒数 0 时没有窗，旧指纹立刻被拒。"""
    _入册在线(端)
    rot = _轮换设宽限(端, 秒=0)
    assert rot["模式"] == "硬切"
    v = 端.post("/鉴证口", json={"设备键": "dev-gt", "凭证指纹": "fp-old"}).json()
    assert v["valid"] is False and v["令状态"] == "拒令"
    assert rot["轮号"] in v["说明"] and rot["宽限截止"] in v["说明"]


def test_基线兼容_缺省或空指纹按在册当前指纹受理(端):
    """基线行为：不带 凭证指纹（或给空串）时视同持当前指纹，不得误拒。"""
    _入册在线(端, 键="dev-def", fp="fp-current")
    for payload in (
        {"设备键": "dev-def", "动作": "a1"},
        {"设备键": "dev-def", "动作": "a2", "凭证指纹": ""},
    ):
        r = 端.post("/指令廊/下发", json=payload)
        assert r.status_code == 200, r.text
        assert r.json()["状态"] == "送达", r.json()


def test_基线兼容_未知指纹拒令说明保留原前缀(端):
    _入册在线(端, 键="dev-unk", fp="fp-current")
    r = 端.post("/指令廊/下发", json={"设备键": "dev-unk", "动作": "a", "凭证指纹": "fp-nope"})
    assert r.status_code == 200
    v = r.json()
    assert v["状态"] == "拒令"
    assert v["说明"].startswith("凭证指纹与在册不符")
