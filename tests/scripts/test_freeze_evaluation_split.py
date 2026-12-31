"""留出集冻结：按来源表分组切分，合成元数据，不读取人工标签"""

import hashlib
import json
import sys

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


# CLI 入口：路径约束、拒绝覆盖与源文件哈希
def prepare_materials(tmp_path, monkeypatch):
    from scripts import freeze_evaluation_split as script

    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / script.MANUAL_FILE).write_bytes(b"synthetic-source")
    rows = {
        2: row("ST_DEMO_R"),
        3: row("ST_DEMO_F"),
        4: row("ST_ALPHA_R"),
        5: row("ST_BETA_R"),
    }
    monkeypatch.setattr(script, "manual_rows", lambda path, columns: rows)
    monkeypatch.setattr(script, "DEVELOPMENT_TABLES", frozenset({"ST_DEMO_R"}))
    return script, materials


def test_main_writes_manifest_with_source_hash(tmp_path, monkeypatch, capsys):
    script, materials = prepare_materials(tmp_path, monkeypatch)
    output = tmp_path / ".local" / "split.json"
    monkeypatch.setattr(
        sys,
        "argv",
        ["freeze", "--materials", str(materials), "--output", str(output)],
    )

    script.main()

    manifest = json.loads(output.read_text(encoding="utf-8"))
    assert manifest["version"] == script.SPLIT_VERSION
    assert manifest["source_sha256"] == hashlib.sha256(b"synthetic-source").hexdigest()
    assert manifest["partitions"]["development"][:2] == [2, 3]
    assert set(manifest["partitions"]["holdout"]) <= {4, 5}
    printed = json.loads(capsys.readouterr().out)
    assert printed["summary"] == manifest["summary"]


def test_main_rejects_output_inside_materials_or_non_json(tmp_path, monkeypatch, capsys):
    script, materials = prepare_materials(tmp_path, monkeypatch)
    for output in (materials / "split.json", tmp_path / ".local" / "split.txt"):
        monkeypatch.setattr(
            sys,
            "argv",
            ["freeze", "--materials", str(materials), "--output", str(output)],
        )
        with pytest.raises(SystemExit) as error:
            script.main()
        assert error.value.code == 1
        assert "材料目录之外" in capsys.readouterr().err
        assert not output.exists()


def test_main_refuses_to_overwrite_and_reports_input_errors(tmp_path, monkeypatch, capsys):
    script, materials = prepare_materials(tmp_path, monkeypatch)
    output = tmp_path / "split.json"
    output.write_text("{}")
    monkeypatch.setattr(
        sys,
        "argv",
        ["freeze", "--materials", str(materials), "--output", str(output)],
    )
    with pytest.raises(SystemExit) as error:
        script.main()
    assert error.value.code == 1 and "未覆盖" in capsys.readouterr().err
    assert output.read_text() == "{}"

    output.unlink()
    monkeypatch.setattr(script, "manual_rows", lambda path, columns: {2: row("ST_DEMO_R")})
    with pytest.raises(SystemExit) as error:
        script.main()
    assert error.value.code == 1
    assert "冻结评估清单失败" in capsys.readouterr().err
    assert not output.exists()
