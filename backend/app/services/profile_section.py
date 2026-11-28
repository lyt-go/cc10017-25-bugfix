"""剖面图编绘领域服务：剖面交审关联测线归属裁定。

提交剖面与审核通过前，按归属裁定核对剖面引用的测线：
- 测线正式归属其他项目（仅被备注提及邻标）→ 拦截交审；
- 测线归属缺证（无采集记录）→ 生成待复核件，交成果复核员办理；
- 归属确证为本项目或未引用测线 → 正常流转。
"""
from __future__ import annotations

from typing import Any

from app.attribution import check_profile_lines, ensure_review_item
from app.services.base import BaseModuleService
from app.store import store


class ProfileSectionService(BaseModuleService):
    MODULE = "profile_section"
    ENTITY = "剖面资料"
    LIST_FIELDS = ["剖面编号", "所属项目", "剖面起点", "剖面终点", "水平比例尺", "垂直比例尺", "编绘人", "备注说明"]
    REQUIRED_FIELDS = ["剖面编号", "所属项目", "剖面起点"]
    STATUS_ORDER = ["待编绘", "编绘中", "已提交", "已审核"]
    ACTION_RULES = {"开始编绘": "编绘中", "提交剖面": "已提交", "审核通过": "已审核"}
    NEGATIVE_ACTIONS = []

    ATTRIBUTION_CHECK_ACTIONS = {"提交剖面", "审核通过"}

    def run_action(
        self,
        entry_id: int,
        action: str,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action in self.ATTRIBUTION_CHECK_ACTIONS:
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            verdict = check_profile_lines(entry)
            if verdict["blocked"]:
                details = "；".join(
                    f"测线{ruling['测线编号']}正式归属{ruling['正式归属']}（采集记录）"
                    for ruling in verdict["blocked"]
                )
                return None, f"归属核对拦截：{details}，本项目仅被备注提及，不能凭邻标提及交审"
            if verdict["uncertified"]:
                for ruling in verdict["uncertified"]:
                    ensure_review_item(profile=entry, ruling=ruling, reason="缺证")
                lines = "、".join(ruling["测线编号"] for ruling in verdict["uncertified"])
                return None, (
                    f"测线{lines}归属缺证，已生成待复核件交成果复核员办理，"
                    f"待采集人补登后重新提交"
                )
        return super().run_action(entry_id, action, remark=remark)
