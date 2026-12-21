"""M1 小型本地目录：标准参考与合成规则明确分开。"""

from .domain import Candidate, Catalog, Metadata, RecordRow, decide

STANDARD = "SL/T 864—2026 · 表 A.1 · 第 10 页"
REALTIME = Candidate(path="水利业务数据 / 水文 / 实时", grade=2, source=STANDARD, reference=True)
CATALOG = Catalog(
    version="local-v1",
    rules={
        "含沙量表-含沙量": [REALTIME],
        "河道水情表-水位": [REALTIME],
        "水情预报成果表-预报水位": [
            Candidate(path="水利业务数据 / 水文 / 预报", grade=3, source=STANDARD, reference=True)
        ],
        "灌区名称": [
            Candidate(
                path="基础数据 / 水利工程 / 灌区", grade=2, source="业务术语规则库 · 灌区名称"
            ),
            Candidate(
                path="基础数据 / 其他管理对象 / 取用水户",
                grade=3,
                source="业务术语规则库 · 灌区名称",
            ),
        ],
        "测站名称": [
            Candidate(
                path="水利基础数据 / 监测站（点） / 水文测站", grade=2, source="合成规则 · D01"
            )
        ],
        "时段降水量": [Candidate(path=REALTIME.path, grade=2, source="合成规则 · D02")],
        "流域名称": [
            Candidate(path="基础数据 / 江河湖泊 / 流域", grade=2, source="合成规则 · D03")
        ],
        "日平均流量": [
            Candidate(path="水利业务数据 / 水文 / 整编", grade=3, source="合成规则 · D04")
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


def classify(field: Metadata) -> RecordRow:
    key = field.table.upper(), field.code.upper()
    term = TERMS.get(key, "")
    source = "演示字段对照表" if term else "当前目录无对应字段"
    if key == ("ST_SED_R", "S"):
        source = "SL 323—2011 · 第 6.12 节 · 表 53"
    context = field.tableNote + field.note
    if term and (
        (key[0].endswith("_R") and "预报" in context)
        or (key[0].endswith("_F") and "实时" in context)
    ):
        term, source = "", "描述中的业务环节与表标识冲突"
    return decide(field, term, source, CATALOG, [])
