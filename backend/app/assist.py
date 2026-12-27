"""模型辅助判定：按外发模式组装证据，调用模型并校验输出

第一阶段对待确认行建议业务术语，并与规则库术语做等价判断。第二阶段对待复核行在候选中
消歧，或在无规则、仅参考时给出分类分级建议。每条建议再经一次模型审查，需修订时重做一轮。
模型不读取人工标签、历史结果或任务名称，输出只作建议
"""

import json
import re
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from typing import NamedTuple

from pydantic import BaseModel, ValidationError

from .domain import Catalog, RecordRow, term_key
from .llm import ModelError, Reply, ServiceError
from .suggestions import (
    Assessment,
    Basis,
    ModelSettings,
    Proposal,
    Suggestion,
    TermProposal,
)

# 按内容归类见 ADR 0003，水文子类按 SL 323 表类见 ADR 0005 和 ADR 0007
POLICY = (
    "分类按数据内容：水位、流量、降水、蒸发、含沙量、水温、冰情、墒情等监测数据归“水利业务数据 / 水文”，"
    "不因数据描述的是水库、水闸或测站而改归水利工程或监测站。"
    "水文子类按 SL 323 表类：第 6 章实时信息类表（表标识后缀 _R）和由实时数据统计而来的"
    "第 8 章统计信息类表（_S）归实时，第 7 章预报信息类表（_F）归预报。"
    "不得编造数据规模、精度、覆盖范围等数据集条件；证据不足时在理由中写明需人工核实"
)


class Skip(Exception):
    """该行不需要或不允许调用模型，message 说明原因"""


class OutputError(Exception):
    """模型输出不符合约定"""


Call = Callable[..., Reply]


def standard_key(row: RecordRow, catalog: Catalog) -> str | None:
    # 标识能在 SL 323 中定位时返回标准字段键：本表定义优先，其次附录 B 字段索引
    key = f"{row.table}.{row.code}".upper()
    if key in catalog.fields:
        return key
    return catalog.fieldIndex.get(row.code.upper())


class PathGrade(NamedTuple):
    # 最低级别由程序强制；常用级别是缺少降级依据时的默认值，见 ADR 0004
    minimum: int
    usual: int


def allowed_paths(catalog: Catalog) -> dict[str, PathGrade]:
    """可选分类路径。最低级别取 SL/T 864 最低参考，无参考时为 1 级；常用级别优先取
    采信级别，其次取规则库该路径出现最多的级别（并列取高），都没有时取最低级别
    """
    grades: dict[str, Counter[int]] = {}
    for options in catalog.rules.values():
        for c in options:
            grades.setdefault(c.path, Counter())[c.grade] += 1
    floors = dict.fromkeys(grades, 1)
    references = [(i.path, i.minimumGrade) for i in catalog.standardReferences]
    references += [(c.path, c.grade) for c in catalog.tableReferences.values()]
    for path, grade in references:
        floors[path] = max(floors.get(path, 1), grade)
    paths = {}
    for path, floor in floors.items():
        counts = grades.get(path)
        usual = max(counts, key=lambda g: (counts[g], g)) if counts else floor
        if path in catalog.adoptedGrades:
            usual = catalog.adoptedGrades[path].grade
        paths[path] = PathGrade(floor, max(usual, floor))
    return dict(sorted(paths.items()))


def option_path(text: str) -> str:
    # 模型偶尔连同列表里的级别标注一起抄回路径
    return re.sub(r"\s*[（(]?(常用|最低)\s*\d.*$", "", text.split("|")[0]).strip()


def ids(proposal: Proposal | TermProposal) -> list[str]:
    # 模型偶尔连同方括号写出证据编号，如 [C1]
    return [i.strip("[] ") for i in proposal.evidence_ids]


STRICT_RULES = (
    "不发送输入的表描述、字段描述和任务名称",
    "只处理字段标识能在 SL 323 定位的行（本表定义或附录 B 字段索引），其余行跳过",
    "人工修正过术语的行跳过，人工输入可能含委托方信息",
    "同表字段只列 SL 323 已定义的字段",
    "其余发送内容限于表标识、字段标识、SL 323 与 SL/T 864 原文摘录、规则库术语和分类路径",
)


def field_evidence(row: RecordRow, catalog: Catalog, settings: ModelSettings) -> dict[str, str]:
    """输入字段与标准字段证据。严格模式按 STRICT_RULES 限制外发内容"""
    key = standard_key(row, catalog)
    if settings.disclosure == "严格" and row.history:
        raise Skip("严格模式不外发人工修正过术语的行")
    evidence = {}
    if settings.disclosure == "宽松":
        evidence["F"] = (
            f"输入字段：表标识 {row.table}，表描述「{row.tableNote or '无'}」，"
            f"字段标识 {row.code}，字段描述「{row.note or '无'}」"
        )
    elif key:
        evidence["F"] = f"输入字段：表标识 {row.table}，字段标识 {row.code}"
    else:
        raise Skip("严格模式不外发 SL 323 未定义的字段")
    if key:
        s = catalog.fields[key]
        located = (
            "本表定义" if key == f"{row.table}.{row.code}".upper() else "附录 B 字段索引的首次定义"
        )
        evidence["S"] = (
            f"SL 323 标准字段（{located}）：{key}，{s.tableName}-{s.name}，{s.dataType}"
            f"{' ' + s.unit if s.unit else ''}。表用途：{s.purpose[:200]}"
            f"。定义：{(s.description or '未定位')[:300]}"
        )
    return evidence


def group(path: str) -> str:
    return " / ".join(path.split(" / ")[:2])


def standard_evidence(catalog: Catalog, paths: set[str]) -> dict[str, str]:
    """SL/T 864 证据。表 A.1 只列与给定路径同属一个二级类的条目和水文条目，
    其余路径的最低级别已在可选分类路径中给出。编号按表 A.1 顺序，不随行变化
    """
    groups = {group(p) for p in paths} | {"水利业务数据 / 水文"}
    evidence = {}
    for i, item in enumerate(catalog.standardReferences, 1):
        if group(item.path) in groups:
            evidence[f"R{i}"] = (
                f"SL/T 864 最低参考：{item.path}，最低 {item.minimumGrade} 级。{item.note[:200]}"
            )
    for i, item in enumerate(catalog.gradeFactors, 1):
        evidence[f"G{i}"] = f"SL/T 864 定级要素「{item.name}」：{item.description[:150]}"
    for i, item in enumerate(catalog.importanceReferences, 1):
        evidence[f"I{i}"] = f"SL/T 864 可认定为 {item.grade} 级的情形：{item.scenario[:150]}"
    return evidence


def parse[T: BaseModel](model: type[T], reply: Reply) -> T:
    try:
        return model.model_validate(json.loads(reply.content))
    except (json.JSONDecodeError, ValidationError) as error:
        raise OutputError(f"模型输出不符合约定：{str(error).splitlines()[0][:120]}") from None


def render(evidence: dict[str, str]) -> str:
    return "\n".join(f"[{key}] {text}" for key, text in evidence.items())


def similar_terms(term: str, catalog: Catalog, limit: int = 20) -> list[str]:
    # 用字符二元组重合度召回规则库术语，只用于缩小等价判断的候选范围
    name = term.split("-", 1)[-1]

    def grams(text: str) -> set[str]:
        text = term_key(text)
        return {text[i : i + 2] for i in range(len(text) - 1)} or {text}

    target = grams(name)
    scored = [(len(target & grams(key)) / len(grams(key) | target), key) for key in catalog.rules]
    return [key for score, key in sorted(scored, reverse=True)[:limit] if score > 0]


class Assistant:
    def __init__(self, call: Call):
        self.call = call
        self.tokens = 0
        self.cached_tokens = 0
        self.model = ""

    def ask[T: BaseModel](
        self, model: type[T], system: str, user: str, thinking_disabled: bool = False
    ) -> T:
        reply = self.call(system, user, thinking_disabled=thinking_disabled)
        self.tokens += reply.prompt_tokens + reply.completion_tokens
        self.cached_tokens += reply.cached_prompt_tokens
        self.model = reply.model
        return parse(model, reply)

    def assess(
        self, evidence: dict[str, str], subject: str, proposal: BaseModel, thinking_disabled: bool
    ) -> Assessment:
        # 字段元数据不含数据规模、精度和覆盖范围，这些条件未知本身不作为不通过的理由，
        # 否则几乎所有定级都无法通过审查。采纳时人工仍须填写复核依据
        system = (
            "你是水利数据分类分级的审查员。检查建议是否只依据给定证据、引用是否对应、口径是否正确、"
            f"理由是否成立。口径：{POLICY}。"
            "字段元数据本身不含数据规模、精度、覆盖范围，缺少降级依据时取路径常用级别是约定做法，"
            "不因这些条件未知而判为人工复核，可在 feedback 中提示需核实。"
            '只输出 JSON：{"status": "通过" | "修订" | "人工复核", '
            '"feedback": "未通过时的具体意见，不超过 200 字"}。'
            "证据不足以判断时选人工复核，有可改正的错误时选修订"
        )
        user = (
            f"{subject}\n\n证据：\n{render(evidence)}\n\n待审建议：\n{proposal.model_dump_json()}"
        )
        return self.ask(Assessment, system, user, thinking_disabled=thinking_disabled)

    def classify(
        self,
        row: RecordRow,
        catalog: Catalog,
        settings: ModelSettings,
        review_thinking_disabled: bool,
        skip_reference_review: bool,
        cache_paths_in_system: bool,
    ) -> tuple[Proposal, int | None, Assessment, int]:
        evidence = field_evidence(row, catalog, settings)
        evidence["T"] = f"已确认业务术语：{row.term}"
        for i, c in enumerate(row.candidates, 1):
            evidence[f"C{i}"] = f"候选 {i}：{c.path}，{c.grade} 级，来源 {c.source[:160]}"
        evidence.update(standard_evidence(catalog, {c.path for c in row.candidates}))
        paths = allowed_paths(catalog)
        situation = {
            "同名候选": "候选仅因标准字段名相同而召回，可能属于其他业务对象",
            "多条规则": "同一术语有多条规则，需判断适用哪一条",
            "仅标准参考": "规则库无条目，只有按所属表推定的 SL/T 864 最低参考",
            "无适用规则": "规则库无条目，也没有表级参考",
        }[row.reason]
        options = "\n".join(
            f"- {p} | 常用 {g.usual} 级，最低 {g.minimum} 级" for p, g in paths.items()
        )
        system = (
            "你是水利数据分类分级助手，为一个字段给出分类路径和安全级别建议，供人工复核。"
            f"口径：{POLICY}。path 必须从“可选分类路径”中原样选择，不含级别标注；"
            "grade 为 1 至 5 的整数，不得低于所选路径的最低级别。"
            "证据中没有可据以降级的要素时，取所选路径的常用级别；只有证据明确支持时才低于常用级别。"
            "与某个候选一致时直接沿用该候选。"
            "分类理由和定级理由分开写，各不超过 200 字，"
            "evidence_ids 只能引用证据方括号中的编号。"
            '只输出 JSON：{"path": "", "grade": 2, "classification_reason": "", '
            '"grading_reason": "", "evidence_ids": [""]}'
            + (f"\n可选分类路径：\n{options}" if cache_paths_in_system else "")
        )
        subject = f"情形：{situation}"
        user = f"{subject}\n\n证据：\n{render(evidence)}"
        if not cache_paths_in_system:
            user += f"\n\n可选分类路径：\n{options}"
        feedback = ""
        for rounds in (1, 2):
            proposal = self.ask(Proposal, system, user + feedback)
            proposal = proposal.model_copy(
                update={"path": option_path(proposal.path), "evidence_ids": ids(proposal)}
            )
            problem = self.check(proposal, evidence, paths)
            if problem:
                # 结构合法但违反约束时带着具体问题重做一轮，仍不合格则判为失败
                if rounds == 2:
                    raise OutputError(problem)
                feedback = f"\n\n上一次输出有误：{problem}。请改正后重新输出"
                continue
            grade = paths[proposal.path]
            if skip_reference_review and row.reason == "仅标准参考":
                assessment = Assessment(
                    status="未审查", feedback="仅标准参考建议按配置跳过模型审查"
                )
            else:
                assessment = self.assess(
                    evidence,
                    f"{subject}\n所选路径常用 {grade.usual} 级，最低 {grade.minimum} 级",
                    proposal,
                    thinking_disabled=review_thinking_disabled,
                )
            if assessment.status != "修订" or rounds == 2:
                break
            feedback = f"\n\n审查意见：{assessment.feedback}。请据此修订后重新输出"
        candidate = next(
            (
                i
                for i, c in enumerate(row.candidates)
                if c.path == proposal.path and c.grade == proposal.grade
            ),
            None,
        )
        return proposal, candidate, assessment, rounds

    @staticmethod
    def check(proposal: Proposal, evidence: dict[str, str], paths: dict[str, PathGrade]) -> str:
        if proposal.path not in paths:
            return f"路径「{proposal.path}」不在可选分类路径中"
        if proposal.grade < paths[proposal.path].minimum:
            return f"级别低于该路径的最低 {paths[proposal.path].minimum} 级"
        missing = set(proposal.evidence_ids) - evidence.keys()
        if missing:
            return f"引用了不存在的证据 {', '.join(sorted(missing))}"
        return ""

    def name(
        self,
        row: RecordRow,
        catalog: Catalog,
        rows: list[RecordRow],
        settings: ModelSettings,
        review_thinking_disabled: bool,
    ) -> tuple[TermProposal, Assessment, int]:
        evidence = field_evidence(row, catalog, settings)
        if row.termSource and row.termSource != "当前目录无对应字段":
            evidence["W"] = f"系统未确认术语的原因：{row.termSource[-160:]}"
        siblings = [
            r
            for r in rows
            if r.table == row.table
            and r.term
            and r.id != row.id
            and (settings.disclosure == "宽松" or (standard_key(r, catalog) and not r.history))
        ][:30]
        if siblings:
            evidence["N"] = "同表已确认字段：" + "；".join(f"{r.code}={r.term}" for r in siblings)
        system = (
            "你是水利数据元数据分析助手。根据表标识、字段标识（常为英文或拼音缩写）、描述和同表字段，"
            "推断该字段的业务术语，格式为“表中文名-字段中文名”。依据不足时仍给出最可能的术语，"
            "并在理由中说明不确定之处，理由不超过 200 字。evidence_ids 只能引用证据方括号中的编号。"
            '只输出 JSON：{"term": "", "reason": "", "evidence_ids": [""]}'
        )
        user = f"证据：\n{render(evidence)}"
        proposal = self.ask(TermProposal, system, user)
        proposal = proposal.model_copy(update={"evidence_ids": ids(proposal)})
        if set(proposal.evidence_ids) - evidence.keys():
            raise OutputError("术语建议引用了不存在的证据")
        # 等价判断：规则库中有含义相同的术语时改用规则术语，便于第二阶段完整匹配
        options = similar_terms(proposal.term, catalog)
        if options:
            listed = "\n".join(f"- {o}" for o in options)
            judged = self.ask(
                Equivalence,
                "判断规则库术语中是否有与给定业务术语含义完全相同的一项，仅名称写法不同才算相同，"
                "业务对象不同不算。"
                '只输出 JSON：{"match": "规则库术语原文，或空字符串", "reason": ""}',
                f"业务术语：{proposal.term}\n理由：{proposal.reason}\n\n规则库术语：\n{listed}",
            )
            if judged.match and judged.match in options:
                proposal = TermProposal(
                    term=judged.match,
                    reason=f"{proposal.reason}；与规则库术语「{judged.match}」等价：{judged.reason or ''}",
                    evidence_ids=proposal.evidence_ids,
                )
        assessment = self.assess(
            evidence, "审查业务术语建议", proposal, thinking_disabled=review_thinking_disabled
        )
        return proposal, assessment, 1


class Equivalence(BaseModel):
    # 无等价项时模型常输出 null 或省略理由，均视为不等价
    match: str | None = None
    reason: str | None = None


def suggest(
    row: RecordRow,
    catalog: Catalog,
    rows: list[RecordRow],
    settings: ModelSettings,
    call: Call,
    review_thinking_disabled: bool = False,
    skip_reference_review: bool = False,
    cache_paths_in_system: bool = False,
    term_review_thinking_disabled: bool = False,
) -> Suggestion:
    """为一行生成建议。不需要或不允许外发时抛出 Skip，服务不可用时抛出 ServiceError，
    其余调用失败写入 error 返回
    """
    if row.status not in ("待确认", "待复核"):
        raise Skip("该行已有规则结论或人工结论")
    assistant = Assistant(call)
    stage = "术语" if row.status == "待确认" else "分类分级"
    base = {
        "stage": stage,
        "basis": Basis(version=len(row.history), term=row.term),
        "disclosure": settings.disclosure,
        "time": datetime.now(UTC),
    }
    try:
        if stage == "术语":
            term, assessment, rounds = assistant.name(
                row,
                catalog,
                rows,
                settings,
                review_thinking_disabled or term_review_thinking_disabled,
            )
            extra = {"term": term}
        else:
            proposal, candidate, assessment, rounds = assistant.classify(
                row,
                catalog,
                settings,
                review_thinking_disabled,
                skip_reference_review,
                cache_paths_in_system,
            )
            extra = {"proposal": proposal, "candidate": candidate}
        return Suggestion(
            **base,
            **extra,
            assessment=assessment,
            rounds=rounds,
            model=assistant.model,
            tokens=assistant.tokens,
            cachedTokens=assistant.cached_tokens,
        )
    except ServiceError:
        raise
    except (ModelError, OutputError) as error:
        return Suggestion(
            **base,
            error=str(error),
            model=assistant.model,
            tokens=assistant.tokens,
            cachedTokens=assistant.cached_tokens,
        )


def preview(row: RecordRow, catalog: Catalog, settings: ModelSettings) -> dict[str, str]:
    """按当前外发模式列出会发送的字段证据，供界面展示"""
    evidence = field_evidence(row, catalog, settings)
    if row.status == "待复核":
        evidence["T"] = f"已确认业务术语：{row.term}"
    return evidence
