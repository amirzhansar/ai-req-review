"""Общие структуры данных — единый формат результатов для всех анализаторов."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional


@dataclass
class Block:
    """Кусок текста документа с указанием места (для трассируемости)."""
    text: str
    location: str           # "абз. 12", "стр. 3", "Лист1!B7", "табл. 2, стр. 4"
    heading: str = ""       # ближайший заголовок раздела
    is_heading: bool = False
    level: int = 0
    table: int = 0                  # номер таблицы (0 — не таблица)
    cells: list[str] = field(default_factory=list)       # ячейки строки таблицы (с пустыми — для выравнивания)
    header: list[str] = field(default_factory=list)      # заголовок таблицы, к которой относится строка
    is_table_header: bool = False


@dataclass
class Requirement:
    req_id: str
    text: str
    location: str
    section: str = ""
    kind: str = ""                      # functional / non-functional / constraint / ...
    parent_id: Optional[str] = None
    references: list[str] = field(default_factory=list)
    source: str = ""                    # ссылка на источник/цель, если указана
    id_generated: bool = False          # True — ID присвоен агентом, в документе его не было
    doc_id: str = ""                    # идентификатор в документе («» — не было)


@dataclass
class Finding:
    req_ids: list[str]                  # одно требование или несколько (противоречие, дубль)
    criterion: str                      # ключ из REQUIREMENT_CRITERIA / SET_CRITERIA / "document"
    defect_type: str                    # ключ из DEFECT_TYPES
    severity: str                       # Critical / Major / Minor / Observation
    evidence: str                       # точная цитата из документа
    explanation: str
    impact: str = ""
    recommendation: str = ""
    suggested_wording: str = ""
    confidence: float = 0.7
    level: str = "requirement"          # requirement / set / document
    analyzer: str = ""                  # кто нашёл: rules / quality / relations / system
    status: str = "confirmed"           # confirmed / needs_clarification / rejected
    reviewer_note: str = ""
    finding_id: str = ""
    location: str = ""
    standard: str = ""                  # пункт ISO/IEC/IEEE 29148 / IEEE 830
    question: str = ""                  # вопрос автору/заказчику, если для исправления нужна информация от него

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CriterionScore:
    criterion: str
    score: Optional[int]                # 0 / 1 / 2 / None (=N/A)
    rationale: str = ""


@dataclass
class RequirementAssessment:
    requirement: Requirement
    scores: list[CriterionScore] = field(default_factory=list)
    quality: Optional[float] = None     # 0..100
    status: str = ""
    findings: list[Finding] = field(default_factory=list)


@dataclass
class DocumentContext:
    title: str = ""
    version: str = ""
    goals: list[str] = field(default_factory=list)
    scope: str = ""
    out_of_scope: str = ""
    glossary: dict[str, str] = field(default_factory=dict)
    constraints: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    extra_context: str = ""             # текст, переданный пользователем через --context
