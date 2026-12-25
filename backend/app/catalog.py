"""规则判定：按 SL 323 识别业务术语，再按当前任务的目录查规则给出分类分级

内置两份目录。REFERENCES 只含逐项核对过的 SL/T 864 最低参考，构建真实目录时附加；
CATALOG 是演示用合成目录，路径按 SL/T 864 表 A.1 写法，规则与级别不代表真实规则库。
判定只使用当前任务绑定的目录，演示目录不混入真实任务
"""

from .domain import Candidate, Catalog, Metadata, RecordRow, decide, term_key

STANDARD = "SL/T 864—2026 · 表 A.1 · PDF 第 18 页（印刷页 10）"
REALTIME = Candidate(path="水利业务数据 / 水文 / 实时", grade=2, source=STANDARD, reference=True)
REFERENCES = Catalog(
    version="reference-v1",
    rules={
        "含沙量表-含沙量": [REALTIME],
        "河道水情表-水位": [REALTIME],
        "水情预报成果表-预报水位": [
            Candidate(path="水利业务数据 / 水文 / 预报", grade=3, source=STANDARD, reference=True)
        ],
    },
)
CATALOG = Catalog(
    version="demo-v1",
    rules={
        **REFERENCES.rules,
        "灌区名称": [
            Candidate(
                path="水利基础数据 / 水利工程 / 灌区", grade=2, source="业务术语规则库 · 灌区名称"
            ),
            Candidate(
                path="水利基础数据 / 其他管理对象 / 取用水户",
                grade=3,
                source="业务术语规则库 · 灌区名称",
            ),
        ],
        "测站名称": [
            Candidate(
                path="水利基础数据 / 监测站（点） / 水文测站", grade=3, source="合成规则 · D01"
            )
        ],
        "时段降水量": [Candidate(path=REALTIME.path, grade=2, source="合成规则 · D02")],
        "流域名称": [
            Candidate(path="水利基础数据 / 江河湖泊 / 流域", grade=2, source="合成规则 · D03")
        ],
        "日平均流量": [
            Candidate(path="水利业务数据 / 水文 / 实时", grade=3, source="合成规则 · D04")
        ],
    },
)

TERMS = {
    ("ST_SED_R", "S"): "含沙量表-含沙量",
    ("ST_RIVER_R", "Z"): "河道水情表-水位",
    ("ST_FORECAST_F", "Z"): "水情预报成果表-预报水位",
    ("DEMO_IRR", "IRNM"): "灌区名称",
    ("DEMO_STATION", "STNM"): "测站名称",
    ("DEMO_RAIN", "DRP"): "时段降水量",
    ("DEMO_BASIN", "BSNM"): "流域名称",
    ("DEMO_FLOW", "DQ"): "日平均流量",
}


def descriptions_agree(
    field: Metadata, table: str, name: str, purpose: str = "", description: str = ""
) -> bool:
    # 缺失描述不否定联合标识，但不能仅凭描述包含关键词就认定一致
    return term_key(field.tableNote) in {"", "无", term_key(table), term_key(purpose)} and term_key(
        field.note
    ) in {"", "无", term_key(name), term_key(description), term_key(f"{table}-{name}")}


def classify(field: Metadata, catalog: Catalog) -> RecordRow:
    key = field.table.upper(), field.code.upper()
    term, name, source = "", "", "当前目录无对应字段"
    standard = catalog.fields.get(".".join(key)) if "." not in field.table + field.code else None
    if standard:
        name = standard.name
        term = f"{standard.tableName}-{name}"
        source = standard.source
        if standard.caution:
            term, source = "", f"{source} · {standard.caution}"
        elif not descriptions_agree(
            field, standard.tableName, name, standard.purpose, standard.description
        ):
            term, source = "", f"{source} · 输入描述与标准未能确认一致"
    elif "." not in field.code and (owner := catalog.fieldIndex.get(key[1])):
        # 等价映射经用户确认：所在表未定义该标识时，按附录 B 字段索引取首次定义。
        # 输入表不是标准表，表描述不可比，只核对字段描述
        standard = catalog.fields[owner]
        name = standard.name
        term = f"{standard.tableName}-{name}"
        source = f"等价映射 · SL 323 附录 B 字段索引 · {standard.source}"
        if standard.caution:
            term, source = "", f"{source} · {standard.caution}"
        elif not descriptions_agree(
            field.model_copy(update={"tableNote": ""}),
            standard.tableName,
            name,
            description=standard.description,
        ):
            term, source = "", f"{source} · 输入描述与标准未能确认一致"
    # 并入项目规则后目录是副本，按基础版本识别内置目录
    elif (builtin := catalog.base) in {CATALOG.version, REFERENCES.version}:
        candidate = TERMS.get(key, "")
        if candidate in REFERENCES.rules:
            term = candidate
            source = (
                "SL 323—2011 · "
                + {
                    "ST_SED_R": "第 6.12 节 · 表 53",
                    "ST_RIVER_R": "第 6.5 节",
                    "ST_FORECAST_F": "第 7.2 节 · 表 99",
                }[key[0]]
            )
            table_name, field_name = candidate.split("-", 1)
            if builtin == REFERENCES.version and not descriptions_agree(
                field, table_name, field_name
            ):
                term, source = "", f"{source} · 输入描述与内置参考未能确认一致"
        elif candidate and builtin == CATALOG.version:
            term, source = candidate, "演示字段对照表"
    context = field.tableNote + field.note
    if term and (
        (key[0].endswith("_R") and "预报" in context)
        or (key[0].endswith("_F") and "实时" in context)
    ):
        term, source = "", "描述中的业务环节与表标识冲突"
    return decide(field, term, source, catalog, [], name)
