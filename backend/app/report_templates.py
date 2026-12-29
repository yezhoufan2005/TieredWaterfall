"""报告类型模板：补充元数据、上下文和章节/表格缺失项提示

模板只提供检查清单，不替代 SL/T 864 规则，不补齐未知定级要素，也不改变报告结论；
报告创建时冻结模板快照和版本，之后模板目录更新不影响已有报告
"""

from .documents import ReportDocument
from .reporting import ContextKind, ReportMetadata, ReportTemplate, TemplateHint, TemplateItem

METADATA_LABELS: dict[str, str] = {
    "title": "报告标题",
    "reportType": "报告类型",
    "issuer": "编制单位",
    "issuedAt": "发布日期",
    "region": "区域",
    "period": "时间范围",
    "purpose": "用途",
    "sharingScope": "共享范围",
    "releaseForm": "发布形式",
    "description": "报告说明",
}
SCENE_FIELDS = {
    "覆盖度": "coverage",
    "精度": "precision",
    "规模": "scale",
    "深度": "depth",
    "重要性": "importance",
}


REPORT_TEMPLATES: tuple[ReportTemplate, ...] = (
    ReportTemplate(
        id="annual-water-resources",
        version="tpl-annual-v1",
        name="年度水资源公报",
        reportTypes=["年度水资源公报", "水资源公报", "统计公报"],
        description="年度或阶段性水资源统计公报，包含综述、水资源量、供用水量和水质等常见章节",
        requiredFields=[
            "title",
            "issuer",
            "issuedAt",
            "region",
            "period",
            "sharingScope",
            "releaseForm",
        ],
        expectedSections=[
            TemplateItem(label="综述", keywords=["综述", "概述", "概况"]),
            TemplateItem(label="水资源量", keywords=["水资源量", "水资源总量"]),
            TemplateItem(label="供用水量", keywords=["供水量", "用水量", "供用水"]),
            TemplateItem(label="水质", keywords=["水质"]),
        ],
        expectedTables=[
            TemplateItem(label="供用水量统计", keywords=["供水量", "用水量", "供用水"]),
            TemplateItem(label="分区统计", keywords=["行政分区", "流域分区", "分区"]),
        ],
    ),
    ReportTemplate(
        id="hydrology-annual",
        version="tpl-hydrology-v1",
        name="水文年报",
        reportTypes=["水文年报", "专题年报"],
        description="章节较多的水文年度或专题年报，通常包含降水、径流、泥沙、地下水等结构和代表站表格",
        requiredFields=[
            "title",
            "issuer",
            "region",
            "period",
            "sharingScope",
            "releaseForm",
        ],
        expectedSections=[
            TemplateItem(label="降水", keywords=["降水"]),
            TemplateItem(label="径流", keywords=["径流"]),
            TemplateItem(label="泥沙", keywords=["泥沙"]),
            TemplateItem(label="地下水", keywords=["地下水"]),
        ],
        expectedTables=[
            TemplateItem(label="代表站统计", keywords=["代表站", "测站", "站点"]),
        ],
    ),
    ReportTemplate(
        id="flood-bulletin",
        version="tpl-flood-v1",
        name="汛情/水情简报",
        reportTypes=["汛情简报", "水情简报", "汛情快报"],
        description="事件驱动的汛情或水情简报，重点关注时间、区域、事件场景和雨情水情章节",
        requiredFields=[
            "title",
            "issuer",
            "issuedAt",
            "region",
            "period",
            "sharingScope",
            "releaseForm",
        ],
        requiredContext=["事件场景"],
        expectedSections=[
            TemplateItem(label="雨情", keywords=["雨情", "降雨"]),
            TemplateItem(label="水情", keywords=["水情", "水位", "流量"]),
        ],
    ),
    ReportTemplate(
        id="engineering-report",
        version="tpl-engineering-v1",
        name="评价/论证/工程报告",
        reportTypes=["工程评价报告", "评价报告", "论证报告", "工程报告"],
        description="评价、论证或工程类报告，关注用途、精度、规模以及工程概况和监测评价章节",
        requiredFields=[
            "title",
            "issuer",
            "region",
            "period",
            "purpose",
            "sharingScope",
            "releaseForm",
        ],
        requiredContext=["精度", "规模"],
        expectedSections=[
            TemplateItem(label="工程概况", keywords=["工程概况", "项目概况", "概况"]),
            TemplateItem(label="监测评价", keywords=["监测", "评价", "论证"]),
        ],
        expectedTables=[
            TemplateItem(label="工程参数", keywords=["参数", "特征值", "规模"]),
        ],
    ),
)


def find_template(template_id: str | None, report_type: str = "") -> ReportTemplate | None:
    """按显式模板编号或报告类型精确匹配模板；显式编号不存在时返回 None 由调用方报错"""
    if template_id is not None:
        return next((item for item in REPORT_TEMPLATES if item.id == template_id), None)
    name = report_type.strip()
    if not name:
        return None
    return next((item for item in REPORT_TEMPLATES if name in item.reportTypes), None)


def _has_context(metadata: ReportMetadata, kind: ContextKind) -> bool:
    if any(item.kind == kind and item.value.strip() for item in metadata.context):
        return True
    scene_key = SCENE_FIELDS.get(kind)
    if scene_key:
        factor = getattr(metadata.sceneProfile, scene_key)
        return bool(factor.value.strip())
    return False


def _matches(item: TemplateItem, texts: list[str]) -> bool:
    return any(keyword in text for text in texts for keyword in item.keywords)


def template_hints(
    template: ReportTemplate,
    metadata: ReportMetadata,
    documents: list[ReportDocument] | tuple[ReportDocument, ...] = (),
) -> list[TemplateHint]:
    """列出模板要求但报告当前缺少的项，只提示不自动补齐或改变级别"""
    hints: list[TemplateHint] = []
    for field in template.requiredFields:
        value = getattr(metadata, field, "")
        if not str(value).strip():
            label = METADATA_LABELS.get(field, field)
            hints.append(
                TemplateHint(
                    code=f"metadata:{field}",
                    kind="元数据",
                    label=label,
                    message=f"模板“{template.name}”提示补充元数据：{label}",
                )
            )
    for kind in template.requiredContext:
        if not _has_context(metadata, kind):
            hints.append(
                TemplateHint(
                    code=f"context:{kind}",
                    kind="上下文",
                    label=kind,
                    message=f"模板“{template.name}”提示补充上下文或场景画像：{kind}",
                )
            )
    documents = list(documents)
    has_documents = bool(documents)
    headings = [
        section.heading.strip()
        for document in documents
        for section in document.sections
        if section.heading.strip()
    ]
    for item in template.expectedSections:
        if has_documents and _matches(item, headings):
            continue
        message = (
            f"报告章节未找到：{item.label}（关键词：{'、'.join(item.keywords)}）"
            if has_documents
            else f"尚未上传报告原文，无法核对章节：{item.label}"
        )
        hints.append(
            TemplateHint(
                code=f"section:{item.label}",
                kind="章节",
                label=item.label,
                message=message,
            )
        )
    table_texts = [
        " ".join([table.caption, *table.headers])
        for document in documents
        for table in document.tables
    ]
    for item in template.expectedTables:
        if has_documents and _matches(item, table_texts):
            continue
        message = (
            f"报告表格未找到：{item.label}（关键词：{'、'.join(item.keywords)}）"
            if has_documents
            else f"尚未上传报告原文，无法核对表格：{item.label}"
        )
        hints.append(
            TemplateHint(
                code=f"table:{item.label}",
                kind="表格",
                label=item.label,
                message=message,
            )
        )
    return hints
