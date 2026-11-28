"""物探测试领域服务：测线归属以采集记录为准，处理数据时核对历史剖面用线。"""
from __future__ import annotations

from typing import Any

from app.attribution import REVIEWER, project_refs_in, scan_line_misuse
from app.services.base import BaseModuleService
from app.store import store


class SeismicSurveyService(BaseModuleService):
    MODULE = "seismic_survey"
    ENTITY = "物探数据"
    LIST_FIELDS = ["测线编号", "测试方法", "测线长度(m)", "采集项目", "采集参数", "原始数据", "处理人", "测试日期", "备注说明"]
    REQUIRED_FIELDS = ["测线编号", "测试方法", "测线长度(m)"]
    STATUS_ORDER = ["待采集", "已采集", "已处理", "异常测线"]
    ACTION_RULES = {"上传数据": "已采集", "处理数据": "已处理", "标记异常": "异常测线"}
    NEGATIVE_ACTIONS = []

    def run_action(
        self,
        entry_id: int,
        action: str,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "补登采集":
            return self._register_collection(entry_id, remark)
        entry, message = super().run_action(entry_id, action, remark=remark)
        if entry is not None and action == "处理数据":
            findings = scan_line_misuse(str(entry.get("测线编号", "")))
            if findings:
                names = "、".join(str(f["剖面编号"]) for f in findings)
                message += (
                    f"；发现{len(findings)}份历史剖面引用归属不符（{names}），"
                    f"已生成待复核件交{REVIEWER}"
                )
        return entry, message

    def _register_collection(
        self,
        entry_id: int,
        remark: str | None,
    ) -> tuple[dict[str, Any] | None, str]:
        """补登采集记录：把测线正式归属登记到作业单载明的采集项目。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        candidates = project_refs_in(str(remark or ""))
        if not candidates:
            return None, "补登采集需在备注中注明有效项目编号（如作业单：PROJ-0002采集）"
        project = candidates[0]
        current = str(entry.get("采集项目") or "").strip()
        if current and current != project:
            return None, f"测线已登记采集项目{current}，归属变更须先经成果复核员复核"
        entry["采集项目"] = project
        return entry, f"{self.ENTITY}已补登采集：采集项目{project}"
