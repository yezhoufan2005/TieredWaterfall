"""材料基线审计：合成工作簿，校验聚合基线、评分口径和表头检查，不读取真实材料"""

import pytest
from openpyxl import Workbook

from scripts import audit_materials as audit


def write_xlsx(path, sheet, rows):
    workbook = Workbook()
    workbook.active.title = sheet
    for row in rows:
        workbook.active.append(row)
    workbook.save(path)
    workbook.close()


@pytest.mark.parametrize("misaligned", [False, True])
def test_audit_baselines(tmp_path, monkeypatch, misaligned):
    labels = ("业务术语", "分类", "分级")
    levels = ("一级分类", "二级分类", "三级分类")
    metadata = ("DEMO_TABLE", None, "FIELD", "无")
    manual_rows = [(), (*audit.METADATA, *labels), (*metadata, "示例", "示例（甲）-乙-丙", "2级")]

    class ManualSheet:
        nrows = len(manual_rows)

        def row_values(self, index):
            return manual_rows[index]

    class ManualWorkbook:
        def sheet_by_name(self, name):
            assert name == "任务"
            return ManualSheet()

        def release_resources(self):
            pass

    monkeypatch.setattr(audit.xlrd, "open_workbook", lambda *a, **kw: ManualWorkbook())
    write_xlsx(
        tmp_path / audit.RULE_FILE,
        "业务术语",
        [
            (),
            (
                "业务术语*",
                "固定分级*",
                *levels,
                "四级分类",
                "五级分类",
                "动态分级(XXXX行)",
                "分级依据",
            ),
            ("示例　（甲）", "2级", "示例(甲)", "乙", "丙"),
            ("示例(甲)", "3级", "示例(甲)", "乙", "丙"),
        ],
    )
    write_xlsx(
        tmp_path / audit.HISTORICAL_FILE,
        "分类分级结果",
        [
            (),
            (),
            (),
            (
                "源行号",
                *audit.METADATA,
                "状态",
                "判定来源",
                "匹配到的标准术语",
                *levels,
                "安全级别",
            ),
            (
                4 if misaligned else 3,
                *metadata,
                "完成",
                "精确匹配",
                "示例(甲)",
                "示例(甲)",
                "乙",
                "丙",
                "2级",
            ),
        ],
    )
    if misaligned:
        with pytest.raises(ValueError, match="唯一对齐"):
            audit.audit(tmp_path)
        return

    report = audit.audit(tmp_path)
    assert report["rules"] == {
        "rows": 2,
        "normalized_terms": 1,
        "ambiguous_terms": 1,
        "multi_grade_terms": 1,
        "blank_dynamic_grade": 2,
        "blank_basis": 2,
    }
    assert report["manual"]["no_descriptions"] == 1
    assert report["historical"]["exact_term_hits_in_current_library"] == 1
    assert report["historical"]["agreements"] == {
        "completed_labeled": 1,
        "classification": 1,
        "grade": 1,
        "joint": 1,
    }


def test_scoring_is_stricter_than_search():
    assert audit.term_key("名 － Ａ（示例）") == "名-A(示例)"
    assert audit.comparison_key("名 － Ａ（示例）") == "名－Ａ(示例)"


def test_named_rows_rejects_repeated_required_header():
    with pytest.raises(ValueError, match="重复必要列"):
        list(audit.named_rows(iter([(), ("表名", "表名")]), 2, ("表名",)))
