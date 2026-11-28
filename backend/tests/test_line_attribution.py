"""测线归属裁定场景测试：备注提及不算归属，采集记录才算。

覆盖业务场景：
  1. 登记 WT-BOUND（备注仅提及相邻标段 PROJ-0001）→ 归属缺证，
     勘察链不把该线算给 PROJ-0001，但可按测线编号查到参考备注；
  2. 补登 PROJ-0002 采集记录后，PROJ-0001 重新交审被归属核对拦截，
     PROJ-0002 可正常交审；
  3. 旧剖面 PM-A-WT 当年按备注过审，测线重新处理时生成待复核件，
     原已签发剖面仍可查，复核件可重新审核。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.store import store

client = TestClient(app)

WATCHED_TABLES = ("seismic_survey", "profile_section", "quality_check")


@pytest.fixture(autouse=True)
def restore_tables():
    """每个用例前后还原相关数据表，保证场景互不污染。"""
    snapshot = {name: [dict(row) for row in store.rows(name)] for name in WATCHED_TABLES}
    yield
    for name, rows in snapshot.items():
        store.rows(name)[:] = rows


def register_line(values: dict) -> dict:
    response = client.post("/api/seismic_survey", json={"values": values})
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True, payload["message"]
    return payload["entry"]


def register_profile(values: dict) -> dict:
    response = client.post("/api/profile_section", json={"values": values})
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True, payload["message"]
    return payload["entry"]


def act(module: str, entry_id: int, action: str, remark: str | None = None) -> dict:
    body: dict[str, str] = {"action": action}
    if remark is not None:
        body["remark"] = remark
    response = client.post(f"/api/{module}/{entry_id}/actions", json=body)
    assert response.status_code == 200
    return response.json()


def chain_of(project_id: str) -> dict:
    response = client.get(f"/api/cross-module/chain?project_id={project_id}")
    assert response.status_code == 200
    return response.json()["chains"][0]


def review_items(object_keyword: str = "") -> list[dict]:
    response = client.get("/api/quality_check", params={"审查类型": "测线归属复核"})
    assert response.status_code == 200
    items = response.json()["items"]
    if object_keyword:
        items = [item for item in items if object_keyword in item["审查对象"]]
    return items


class TestLineAttributionRuling:
    """测线归属裁定：正式归属只认采集记录，备注提及仅作参考。"""

    def test_seed_lines_attributed_by_collection_record(self):
        """种子测线按采集项目归属，不再按备注归属。"""
        ruling = client.get("/api/cross-module/line-attribution",
                            params={"line_no": "WT-L01"}).json()
        assert ruling["正式归属"] == "PROJ-0001"
        assert ruling["归属状态"] == "已确证"
        assert ruling["归属依据"] == "采集记录"

    def test_unknown_line_returns_404(self):
        response = client.get("/api/cross-module/line-attribution",
                              params={"line_no": "WT-XXXX"})
        assert response.status_code == 404

    def test_uncertified_line_queryable_by_number(self):
        """旧资料没有可确定工程时，仍可凭测线编号查到参考备注。"""
        register_line({
            "测线编号": "WT-BOUND", "测试方法": "地震折射波法", "测线长度(m)": "120",
            "采集参数": '{"道间距":4}', "原始数据": "WT-BOUND.dat", "处理人": "",
            "测试日期": "2026-11-28", "备注说明": "边界测线，相邻标段PROJ-0001可参考",
        })
        # 按测线编号查询，参考备注完整可查
        response = client.get("/api/seismic_survey", params={"测线编号": "WT-BOUND"})
        items = response.json()["items"]
        assert len(items) == 1
        assert "相邻标段PROJ-0001" in items[0]["备注说明"]
        # 归属裁定：缺证，PROJ-0001 仅为参考项目
        ruling = client.get("/api/cross-module/line-attribution",
                            params={"line_no": "WT-BOUND"}).json()
        assert ruling["正式归属"] is None
        assert ruling["归属状态"] == "缺证"
        assert ruling["参考项目"] == ["PROJ-0001"]
        assert "相邻标段PROJ-0001" in ruling["参考备注"]

    def test_chain_excludes_remark_only_line(self):
        """备注仅提到相邻标段时，勘察链不再把该线错列给该项目。"""
        register_line({
            "测线编号": "WT-BOUND", "测试方法": "地震折射波法", "测线长度(m)": "120",
            "采集参数": "", "原始数据": "", "处理人": "",
            "测试日期": "", "备注说明": "边界测线，相邻标段PROJ-0001可参考",
        })
        chain = chain_of("PROJ-0001")
        formal = [s["测线编号"] for s in chain["seismic_surveys"]]
        refs = [s["测线编号"] for s in chain["seismic_survey_refs"]]
        assert "WT-BOUND" not in formal
        assert "WT-BOUND" in refs  # 仅作参考可见，不作归属

    def test_seed_chain_attribution(self):
        """WT-L04 采集记录属 PROJ-0002，备注提及的 PROJ-0001 只列入参考。"""
        chain_b = chain_of("PROJ-0002")
        assert "WT-L04" in [s["测线编号"] for s in chain_b["seismic_surveys"]]
        chain_a = chain_of("PROJ-0001")
        assert "WT-L04" not in [s["测线编号"] for s in chain_a["seismic_surveys"]]
        assert "WT-L04" in [s["测线编号"] for s in chain_a["seismic_survey_refs"]]


class TestProfileSubmissionAttribution:
    """剖面交审关联测线归属裁定。"""

    def _register_wt_bound(self) -> dict:
        return register_line({
            "测线编号": "WT-BOUND", "测试方法": "地震折射波法", "测线长度(m)": "120",
            "采集参数": '{"道间距":4}', "原始数据": "WT-BOUND.dat", "处理人": "",
            "测试日期": "2026-11-28", "备注说明": "边界测线，相邻标段PROJ-0001可参考",
        })

    def _register_profile(self, no: str, project: str) -> dict:
        profile = register_profile({
            "剖面编号": no, "所属项目": project, "剖面起点": "ZK-A1",
            "剖面终点": "ZK-A2", "水平比例尺": "1:500", "垂直比例尺": "1:200",
            "编绘人": "张工", "备注说明": "采用WT-BOUND测线成果编绘",
        })
        assert act("profile_section", profile["id"], "开始编绘")["ok"]
        return profile

    def test_full_wt_bound_flow(self):
        """登记→缺证交审→补登→邻标拦截→归属方正审的全流程。"""
        line = self._register_wt_bound()

        # 1) 归属缺证时 PROJ-0001 剖面交审：暂缓并生成待复核件
        profile_a = self._register_profile("PM-A-BOUND", "PROJ-0001")
        result = act("profile_section", profile_a["id"], "提交剖面")
        assert result["ok"] is False
        assert "缺证" in result["message"]
        assert "成果复核员" in result["message"]
        items = review_items("PM-A-BOUND")
        assert len(items) == 1
        assert items[0]["审查人"] == "成果复核员"
        assert items[0]["status"] == "待审查"
        assert "WT-BOUND" in items[0]["审查对象"]

        # 2) 补登采集记录：作业单载明 PROJ-0002 采集
        result = act("seismic_survey", line["id"], "补登采集",
                     remark="作业单：PROJ-0002采集")
        assert result["ok"] is True
        ruling = client.get("/api/cross-module/line-attribution",
                            params={"line_no": "WT-BOUND"}).json()
        assert ruling["正式归属"] == "PROJ-0002"
        assert ruling["归属状态"] == "已确证"

        # 3) 退回后重新提交：归属核对拦截此前的邻标误用
        result = act("profile_section", profile_a["id"], "提交剖面")
        assert result["ok"] is False
        assert "拦截" in result["message"]
        assert "PROJ-0002" in result["message"]

        # 4) 正式归属方 PROJ-0002 剖面交审：提交、审核均通过
        profile_b = self._register_profile("PM-B-BOUND", "PROJ-0002")
        assert act("profile_section", profile_b["id"], "提交剖面")["ok"]
        assert act("profile_section", profile_b["id"], "审核通过")["ok"]

        # 5) 仅参考标段的项目不能凭同一条资料获得正式测线成果
        chain_a = chain_of("PROJ-0001")
        assert "WT-BOUND" not in [s["测线编号"] for s in chain_a["seismic_surveys"]]
        chain_b = chain_of("PROJ-0002")
        assert "WT-BOUND" in [s["测线编号"] for s in chain_b["seismic_surveys"]]

    def test_uncertified_submission_dedupes_review_item(self):
        """同一剖面重复交审，缺证待复核件不重复生成。"""
        self._register_wt_bound()
        profile = self._register_profile("PM-A-BOUND", "PROJ-0001")
        act("profile_section", profile["id"], "提交剖面")
        act("profile_section", profile["id"], "提交剖面")
        assert len(review_items("PM-A-BOUND")) == 1

    def test_profile_without_line_refs_unaffected(self):
        """不引用测线的剖面交审不受归属核对影响。"""
        profile = register_profile({
            "剖面编号": "PM-A-PLAIN", "所属项目": "PROJ-0001", "剖面起点": "ZK-A1",
            "剖面终点": "ZK-A2", "水平比例尺": "1:500", "垂直比例尺": "1:200",
            "编绘人": "张工", "备注说明": "常规剖面",
        })
        assert act("profile_section", profile["id"], "开始编绘")["ok"]
        assert act("profile_section", profile["id"], "提交剖面")["ok"]
        assert act("profile_section", profile["id"], "审核通过")["ok"]


class TestCollectionRegistration:
    """补登采集记录的登记校验。"""

    def test_register_collection_requires_valid_project(self):
        line = register_line({
            "测线编号": "WT-BOUND", "测试方法": "地震折射波法", "测线长度(m)": "120",
            "采集参数": "", "原始数据": "", "处理人": "",
            "测试日期": "", "备注说明": "边界测线",
        })
        result = act("seismic_survey", line["id"], "补登采集", remark="作业单遗失")
        assert result["ok"] is False
        assert "有效项目编号" in result["message"]

    def test_register_collection_rejects_conflicting_change(self):
        line = register_line({
            "测线编号": "WT-BOUND", "测试方法": "地震折射波法", "测线长度(m)": "120",
            "采集参数": "", "原始数据": "", "处理人": "",
            "测试日期": "", "备注说明": "边界测线",
        })
        assert act("seismic_survey", line["id"], "补登采集",
                   remark="作业单：PROJ-0002采集")["ok"]
        result = act("seismic_survey", line["id"], "补登采集",
                     remark="改登：PROJ-0001采集")
        assert result["ok"] is False
        assert "PROJ-0002" in result["message"]


class TestHistoricalProfileReprocess:
    """测线重新处理时发现历史剖面误用，生成可重新审核的待复核件。"""

    def test_reprocess_flags_misattributed_profile(self):
        # 旧剖面 PM-A-WT（PROJ-0001，已审核）当年按备注用了 WT-L04（采集记录属 PROJ-0002）
        line = client.get("/api/seismic_survey", params={"测线编号": "WT-L04"}).json()["items"][0]
        result = act("seismic_survey", line["id"], "处理数据")
        assert result["ok"] is True
        assert "待复核件" in result["message"]
        assert "PM-A-WT" in result["message"]

        # 原已签发的剖面仍可查：状态保留、原证据备注保留，仅标记异常待复核
        profile = client.get("/api/profile_section",
                             params={"剖面编号": "PM-A-WT"}).json()["items"][0]
        assert profile["status"] == "已审核"
        assert "WT-L04" in profile["备注说明"]
        assert profile["abnormal"] is True

        # 生成的复核件载明原证据与采集记录，可重新审核
        items = review_items("PM-A-WT")
        assert len(items) == 1
        item = items[0]
        assert item["status"] == "待审查"
        assert item["审查人"] == "成果复核员"
        assert "原证据" in item["备注说明"]
        assert "PROJ-0002" in item["备注说明"]
        assert act("quality_check", item["id"], "开始审查")["ok"]
        assert act("quality_check", item["id"], "签署意见")["ok"]

    def test_reprocess_is_idempotent(self):
        line = client.get("/api/seismic_survey", params={"测线编号": "WT-L04"}).json()["items"][0]
        act("seismic_survey", line["id"], "处理数据")
        act("seismic_survey", line["id"], "处理数据")
        assert len(review_items("PM-A-WT")) == 1

    def test_reprocess_without_misuse_creates_nothing(self):
        """归属方自己的剖面引用不算误用。"""
        line = client.get("/api/seismic_survey", params={"测线编号": "WT-L01"}).json()["items"][0]
        result = act("seismic_survey", line["id"], "处理数据")
        assert result["ok"] is True
        assert "待复核件" not in result["message"]
        assert review_items() == []
