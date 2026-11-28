"""测线归属裁定：正式归属只认采集记录，备注提及仅作参考。

业务背景：物探测线的备注说明里可能提到相邻标段（如“相邻标段PROJ-0001可参考”），
旧实现把备注提及当成归属，导致勘察链列表多出线、剖面交审查不到有效用证。
本模块统一归属判定口径：

- 正式归属 = 采集记录（seismic_survey.采集项目），由采集人登记/补登；
- 备注中的项目编号只算参考项目，不能作为该项目的正式用证；
- 无采集记录的旧资料归属状态为“缺证”，仍可按测线编号查询参考备注；
- 剖面交审与物探处理数据时都依本裁定核对，缺证件交成果复核员办理。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.store import store

SEISMIC_MODULE = "seismic_survey"
PROFILE_MODULE = "profile_section"
REVIEW_MODULE = "quality_check"

REVIEW_TYPE = "测线归属复核"
REVIEWER = "成果复核员"
REVIEW_STANDARD = "测线归属裁定：以采集记录为准"

# 历史剖面误用核对只覆盖已进入审核流转的剖面
ISSUED_PROFILE_STATUSES = ("已提交", "已审核")


def known_project_ids() -> list[str]:
    """项目登记模块中全部有效项目编号。"""
    return [
        str(p.get("项目编号", ""))
        for p in store.rows("project_register")
        if p.get("项目编号")
    ]


def project_refs_in(text: str) -> list[str]:
    """正文中提及的项目编号（仅作参考，不构成归属）。"""
    return [pid for pid in known_project_ids() if pid in text]


def formal_owner(line_row: dict[str, Any]) -> str | None:
    """测线正式归属：只认采集记录（采集项目字段），空则缺证。"""
    owner = str(line_row.get("采集项目") or "").strip()
    return owner or None


def find_line(line_no: str) -> dict[str, Any] | None:
    for row in store.rows(SEISMIC_MODULE):
        if str(row.get("测线编号", "")) == line_no:
            return row
    return None


def resolve_line_attribution(line_no: str) -> dict[str, Any] | None:
    """测线归属裁定：返回正式归属、参考项目与参考备注；测线不存在返回 None。"""
    row = find_line(line_no)
    if row is None:
        return None
    remark = str(row.get("备注说明", ""))
    owner = formal_owner(row)
    return {
        "测线编号": line_no,
        "正式归属": owner,
        "归属状态": "已确证" if owner else "缺证",
        "归属依据": "采集记录" if owner else "无采集记录",
        "参考项目": project_refs_in(remark),
        "参考备注": remark,
        "测线状态": row.get("status"),
    }


def profile_line_refs(profile: dict[str, Any]) -> list[str]:
    """剖面备注中引用的已登记测线编号。"""
    text = str(profile.get("备注说明", ""))
    refs: list[str] = []
    for row in store.rows(SEISMIC_MODULE):
        line_no = str(row.get("测线编号") or "").strip()
        if line_no and line_no in text:
            refs.append(line_no)
    return refs


def check_profile_lines(profile: dict[str, Any]) -> dict[str, Any]:
    """剖面交审核对：按归属裁定把引用测线分为确证/他项归属/缺证三组。"""
    project = str(profile.get("所属项目", ""))
    certified: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    uncertified: list[dict[str, Any]] = []
    for line_no in profile_line_refs(profile):
        ruling = resolve_line_attribution(line_no)
        if ruling is None:
            continue
        owner = ruling["正式归属"]
        if owner is None:
            uncertified.append(ruling)
        elif owner != project:
            blocked.append(ruling)
        else:
            certified.append(ruling)
    return {
        "certified": certified,
        "blocked": blocked,
        "uncertified": uncertified,
        "ok": not blocked and not uncertified,
    }


def ensure_review_item(
    *,
    profile: dict[str, Any],
    ruling: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    """生成测线归属待复核件（质量审查记录），同一剖面同一测线未办结前不重复建。"""
    line_no = ruling["测线编号"]
    object_name = f"{profile.get('剖面编号')}剖面（{profile.get('所属项目')}）引用测线{line_no}"
    for row in store.rows(REVIEW_MODULE):
        if (
            row.get("审查类型") == REVIEW_TYPE
            and row.get("审查对象") == object_name
            and row.get("status") != "已通过"
        ):
            return row
    rows = store.rows(REVIEW_MODULE)
    if reason == "缺证":
        nonconformity = f"测线{line_no}归属缺证，无采集记录"
        note = (
            f"剖面交审核对：测线{line_no}无采集记录，"
            f"备注「{ruling['参考备注']}」仅作参考，待采集人补登后重新提交。"
        )
    else:
        nonconformity = f"测线{line_no}正式归属{ruling['正式归属']}，剖面属{profile.get('所属项目')}"
        note = (
            f"原证据：备注「{ruling['参考备注']}」提及{profile.get('所属项目')}；"
            f"采集记录：{ruling['正式归属']}采集。"
            f"原已签发剖面保留待复核，可据此重新提交。"
        )
    item = {
        "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
        "status": "待审查",
        "pending": True,
        "abnormal": False,
        "审查对象": object_name,
        "审查类型": REVIEW_TYPE,
        "审查标准": REVIEW_STANDARD,
        "审查结论": "",
        "不符合项": nonconformity,
        "审查人": REVIEWER,
        "审查日期": date.today().isoformat(),
        "备注说明": note,
    }
    rows.append(item)
    return item


def scan_line_misuse(line_no: str) -> list[dict[str, Any]]:
    """物探处理数据时核对：历史剖面引用了归属其他项目的测线，生成待复核件。

    原已签发的剖面不撤下、仍可查询，仅标记异常并交成果复核员复核。
    """
    ruling = resolve_line_attribution(line_no)
    if ruling is None or ruling["正式归属"] is None:
        return []
    owner = ruling["正式归属"]
    findings: list[dict[str, Any]] = []
    for profile in store.rows(PROFILE_MODULE):
        if profile.get("status") not in ISSUED_PROFILE_STATUSES:
            continue
        if str(profile.get("所属项目", "")) == owner:
            continue
        if line_no not in profile_line_refs(profile):
            continue
        profile["abnormal"] = True
        item = ensure_review_item(profile=profile, ruling=ruling, reason="他项归属")
        findings.append({
            "剖面编号": profile.get("剖面编号"),
            "所属项目": profile.get("所属项目"),
            "复核件id": item["id"],
        })
    return findings
