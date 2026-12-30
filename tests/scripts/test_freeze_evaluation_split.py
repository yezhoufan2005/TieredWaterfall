"""留出集冻结：按来源表分组切分，合成元数据，不读取人工标签"""

import pytest

from scripts.freeze_evaluation_split import make_split


def row(table, field="Z", description="无"):
    return {"表名": table, "字段名": field, "字段描述": description}


def test_split_keeps_related_tables_together_and_is_reproducible():
    rows = {3: row("ST_DEMO_R"), 4: row("st_demo_f"), 5: row("ST_OTHER_R")}
    forced = frozenset({"ST_DEMO_R"})

    report = make_split(rows, forced)

    assert report == make_split(dict(reversed(list(rows.items()))), forced)
    assert report["partitions"] == {"development": [3, 4], "holdout": [5]}
    assert report["summary"]["development"] == {"rows": 2, "tables": 2, "table_families": 1}
    assert report["overlap"] == {"field_identifiers": 1, "field_and_nonempty_description": 0}


def test_split_rejects_missing_or_insufficient_groups():
    rows = {3: row("ST_DEMO_R"), 4: row("ST_DEMO_F")}
    with pytest.raises(ValueError, match="找不到登记的开发表"):
        make_split(rows, frozenset({"ST_OTHER_R"}))
    with pytest.raises(ValueError, match="来源表分组不足"):
        make_split(rows, frozenset())
