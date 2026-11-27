"""Каталог критериев качества, типов дефектов и уровней критичности.

Методологическая основа: ISO/IEC/IEEE 29148, INCOSE Guide for Writing
Requirements, IREB CPRE, NASA SE Handbook. Это собственная матрица,
а не механический перенос всех критериев из всех источников.

Каталог можно править: промпты и отчёты строятся из этих словарей.
"""

# ---------------------------------------------------------------------------
# 2.1. Качество отдельного требования
# ---------------------------------------------------------------------------
REQUIREMENT_CRITERIA = {
    "unambiguity": {
        "std": "ISO/IEC/IEEE 29148 §5.2.5 c) Unambiguous; IEEE 830 §4.3.2",
        "name": "Однозначность",
        "question": "Допускает ли формулировка только одно толкование?",
        "rule_2": "Все термины и величины определены, второе разумное толкование невозможно.",
        "rule_1": "Есть слово/оборот с размытым значением, но контекст документа почти снимает неоднозначность.",
        "rule_0": "Есть конкретное слово/оборот, допускающий два и более разумных толкования, и контекст его не определяет.",
    },
    "completeness": {
        "std": "ISO/IEC/IEEE 29148 §5.2.5 d) Complete; IEEE 830 §4.3.3",
        "name": "Полнота",
        "question": "Достаточно ли информации для понимания и реализации требования?",
        "rule_2": "Указаны субъект, действие, объект, условия и (если нужно) ограничения.",
        "rule_1": "Не хватает второстепенной детали (например, формата), основной смысл понятен.",
        "rule_0": "Не указано, кто/что/когда/при каком условии — без этого реализовать однозначно нельзя.",
    },
    "verifiability": {
        "std": "ISO/IEC/IEEE 29148 §5.2.5 g) Verifiable; IEEE 830 §4.3.6",
        "name": "Проверяемость",
        "question": "Можно ли объективно установить выполнение требования?",
        "rule_2": "Есть измеримый критерий или наблюдаемое поведение с ожидаемым результатом.",
        "rule_1": "Поведение наблюдаемо, но критерий успеха нужно доопределить.",
        "rule_0": "Нет измеримого показателя или наблюдаемого результата ('корректно', 'быстро', 'удобно').",
    },
    "atomicity": {
        "std": "ISO/IEC/IEEE 29148 §5.2.5 e) Singular",
        "name": "Атомарность",
        "question": "Не объединены ли несколько независимых требований?",
        "rule_2": "Описано одно поведение/свойство.",
        "rule_1": "Два тесно связанных действия, которые обычно реализуются и проверяются вместе.",
        "rule_0": "Несколько независимых требований, которые можно реализовать и проверить отдельно.",
    },
    "internal_consistency": {
        "std": "IEEE 830 §4.3.4 Consistent",
        "name": "Непротиворечивость",
        "question": "Нет ли внутренних противоречий в самом требовании?",
        "rule_2": "Части формулировки не противоречат друг другу.",
        "rule_1": "Есть напряжение между частями, но его можно разрешить толкованием.",
        "rule_0": "Части требования прямо несовместимы.",
    },
    "necessity": {
        "std": "ISO/IEC/IEEE 29148 §5.2.5 a) Necessary",
        "name": "Необходимость",
        "question": "Есть ли понятная бизнес- или системная цель?",
        "rule_2": "Цель требования очевидна или указана.",
        "rule_1": "Цель угадывается, но не связана явно с целями документа.",
        "rule_0": "Требование не несёт самостоятельной ценности или дублирует другое.",
    },
    "feasibility": {
        "std": "ISO/IEC/IEEE 29148 §5.2.5 f) Feasible",
        "name": "Реализуемость",
        "question": "Возможно ли выполнить требование с учётом заданных ограничений?",
        "rule_2": "Нет признаков невыполнимости.",
        "rule_1": "Выполнимость под вопросом (жёсткие значения без обоснования).",
        "rule_0": "Требование невыполнимо в принципе ('100% доступность', 'без ошибок никогда') или противоречит ограничениям документа.",
    },
    "clarity": {
        "std": "ISO/IEC/IEEE 29148 §5.2.5 i) Conforming",
        "name": "Понятность и единый стиль",
        "question": "Ясна ли формулировка и соответствует ли она принятому в документе шаблону и стилю?",
        "rule_2": "Формулировка короткая, конкретная, в активном залоге с явным субъектом.",
        "rule_1": "Общий смысл ясен, но формулировка громоздкая или неточная.",
        "rule_0": "Смысл приходится восстанавливать догадками.",
    },
    "traceability": {
        "std": "IEEE 830 §4.3.8 Traceable",
        "name": "Прослеживаемость",
        "question": "Есть ли связь с источником, целью или родительским требованием?",
        "rule_2": "Есть уникальный ID и связь с целью/источником/родителем.",
        "rule_1": "Есть ID, но связи с целью или источником нет.",
        "rule_0": "Нет ID и нет никакой связи с целями.",
    },
    "abstraction": {
        "std": "ISO/IEC/IEEE 29148 §5.2.5 b) Appropriate",
        "name": "Корректность абстракции",
        "question": "Не подменяет ли требование потребность пользователя необоснованным проектным решением?",
        "rule_2": "Описано ЧТО нужно, а не КАК делать; либо технология — обоснованное ограничение.",
        "rule_1": "Упомянуто проектное решение, обоснование неявно.",
        "rule_0": "Требование навязывает реализацию без обоснования и вместо потребности.",
    },
}

REQUIREMENT_CRITERIA["correctness"] = {
    "std": "ISO/IEC/IEEE 29148 §5.2.5 h) Correct; IEEE 830 §4.3.1",
    "name": "Корректность",
    "question": "Верно ли требование отражает потребность и согласуется ли с другими разделами "
                "(критерии приёмки, API, модель данных, диаграммы)?",
    "rule_2": "Требование согласуется с целями и всеми связанными разделами.",
    "rule_1": "Есть неточность относительно другого раздела, смысл не искажён.",
    "rule_0": "Другой раздел документа (критерий приёмки, API, данные) прямо противоречит требованию.",
}

# ---------------------------------------------------------------------------
# Качество набора и документа (ISO/IEC/IEEE 29148 §5.2.6, IEEE 830 §4.3)
# ---------------------------------------------------------------------------
DOCUMENT_CRITERIA = {
    "complete": ("Полнота набора", "ISO/IEC/IEEE 29148 §5.2.6 a); IEEE 830 §4.3.3",
                 "Описано всё нужное для заявленных целей и границ, без заглушек и пустых разделов."),
    "consistent": ("Непротиворечивость набора", "ISO/IEC/IEEE 29148 §5.2.6 b); IEEE 830 §4.3.4",
                   "Требования, критерии приёмки, API и данные не противоречат друг другу; термины и единицы едины."),
    "feasible": ("Реализуемость набора", "ISO/IEC/IEEE 29148 §5.2.6 c)",
                 "Набор можно реализовать в заданных ограничениях."),
    "comprehensible": ("Понятность набора", "ISO/IEC/IEEE 29148 §5.2.6 d)",
                       "Ясно, что ожидается от системы и как требования связаны между собой."),
    "validatable": ("Возможность валидации", "ISO/IEC/IEEE 29148 §5.2.6 e)",
                    "По набору можно убедиться, что система удовлетворит потребность (есть критерии приёмки)."),
    "ranked": ("Ранжирование по важности", "IEEE 830 §4.3.5",
               "У требований есть приоритет/стабильность."),
    "modifiable": ("Модифицируемость", "IEEE 830 §4.3.7",
                   "Структура, нумерация, версия и история изменений позволяют вносить правки."),
    "traceable": ("Трассируемость", "IEEE 830 §4.3.8",
                  "У требований есть уникальные ID и связь с источником/целью."),
}

# ---------------------------------------------------------------------------
# 2.2. Типы дефектов формулировок
# ---------------------------------------------------------------------------
DEFECT_TYPES = {
    "ambiguity": ("Двусмысленность", "«Система должна быстро отвечать»", "unambiguity"),
    "subjectivity": ("Субъективность", "«Интерфейс должен быть удобным»", "verifiability"),
    "unverifiable": ("Непроверяемость", "«Система должна работать корректно»", "verifiability"),
    "no_quantity": ("Отсутствие количественного значения", "«обрабатывать большое количество запросов»", "verifiability"),
    "undefined_term": ("Неопределённый термин", "«своевременное уведомление»", "unambiguity"),
    "compound": ("Смешение требований", "«авторизовать пользователя и отправить уведомление»", "atomicity"),
    "negative": ("Отрицательная формулировка", "«не должна допускать неправильную работу»", "verifiability"),
    "design_decision": ("Лишнее проектное решение", "«должна использовать PostgreSQL» без обоснования", "abstraction"),
    "no_subject": ("Неопределённый субъект", "«Должна выполняться проверка»", "completeness"),
    "incomplete_condition": ("Неполное условие", "«При ошибке система должна отправить сообщение»", "completeness"),
    "open_ended": ("Открытый перечень / TBD", "«и т.д.», «и др.», «TBD»", "completeness"),
    "infeasible": ("Нереализуемость", "«100% доступность»", "feasibility"),
    "internal_contradiction": ("Внутреннее противоречие", "части требования несовместимы", "internal_consistency"),
    "no_traceability": ("Нет прослеживаемости", "нет ID / связи с целью", "traceability"),
    # межтребовательные (2.3)
    "contradiction": ("Противоречие между требованиями", "REQ-001: 15 мин vs REQ-002: 30 мин", None),
    "duplicate": ("Дублирование", "одно поведение описано дважды", None),
    "terminology": ("Несогласованность терминологии", "один термин в разных значениях / разные термины для одного", None),
    "missing_dependency": ("Пропущенная зависимость", "ссылка на несуществующее требование или функцию", None),
    "missing_scenario": ("Пропущенный сценарий", "нет альтернативного/ошибочного сценария", None),
    "decomposition_gap": ("Разрыв декомпозиции", "дочерние требования не покрывают родителя", None),
    "redundancy": ("Избыточность", "требование не добавляет ценности", None),
    # документные (2.4)
    "coverage_gap": ("Пробел в покрытии", "бизнес-цель не обеспечена требованиями", None),
    "scope_issue": ("Нарушение границ", "требование вне заявленной области / границы не определены", None),
    "missing_nfr": ("Нет нефункциональных требований", "нет требований к безопасности/производительности, хотя они нужны", None),
    "missing_constraints": ("Нет ограничений и допущений", "не описаны ограничения/предположения", None),
    "excessive_detail": ("Избыточная техническая детализация", "документ требований описывает реализацию", None),
    "other": ("Прочее", "", None),
}

SET_CRITERIA = {
    "consistency": "Непротиворечивость: два требования задают несовместимое поведение",
    "terminology": "Согласованность терминологии: один термин в разных значениях",
    "no_duplication": "Отсутствие дублирования",
    "coverage": "Полнота покрытия: есть всё нужное для заявленных функций",
    "agreement": "Согласованность условий, ограничений и правил",
    "no_gaps": "Отсутствие пробелов: описаны альтернативные и ошибочные сценарии",
    "decomposition": "Корректность декомпозиции родитель → дочерние",
    "no_redundancy": "Отсутствие избыточности",
}

DOCUMENT_QUESTIONS = [
    "Достаточно ли требований для описания заявленной области системы?",
    "Все ли заявленные бизнес-цели обеспечены требованиями?",
    "Есть ли требования к обработке ошибок и исключительных ситуаций?",
    "Описаны ли ограничения и предположения?",
    "Есть ли нужные для проекта нефункциональные требования (безопасность, производительность, доступность)?",
    "Согласованы ли функциональные и нефункциональные требования?",
    "Нет ли неоправданно детализированных технических решений?",
    "Нет ли требований за границами заявленного объёма системы?",
]

# ---------------------------------------------------------------------------
# Критичность
# ---------------------------------------------------------------------------
SEVERITIES = {
    "Critical": "Препятствует однозначной реализации или создаёт серьёзное противоречие.",
    "Major": "Существенный дефект, требующий исправления.",
    "Minor": "Локальный недостаток, не мешающий пониманию основного смысла.",
    "Observation": "Рекомендация или потенциальный риск, требующий внимания.",
}
SEVERITY_ORDER = ["Critical", "Major", "Minor", "Observation"]

# Статус замечания (правило: не выдавать предположение за установленный дефект)
FINDING_STATUSES = {
    "confirmed": "Подтверждён",
    "needs_clarification": "Требует уточнения",
    "rejected": "Отклонён контролёром",
}


SET_DEFECT_STD = {
    "contradiction": "ISO/IEC/IEEE 29148 §5.2.6 b) Consistent; IEEE 830 §4.3.4",
    "terminology": "ISO/IEC/IEEE 29148 §5.2.6 b) Consistent; IEEE 830 §4.3.4",
    "duplicate": "IEEE 830 §4.3.7 Modifiable (без избыточности)",
    "redundancy": "IEEE 830 §4.3.7 Modifiable (без избыточности)",
    "missing_dependency": "ISO/IEC/IEEE 29148 §5.2.6 a) Complete; IEEE 830 §4.3.3",
    "missing_scenario": "ISO/IEC/IEEE 29148 §5.2.6 a) Complete; IEEE 830 §4.3.3",
    "coverage_gap": "ISO/IEC/IEEE 29148 §5.2.6 a) Complete; IEEE 830 §4.3.3",
    "decomposition_gap": "ISO/IEC/IEEE 29148 §5.2.6 a) Complete",
    "open_ended": "ISO/IEC/IEEE 29148 §5.2.6 a) Complete; IEEE 830 §4.3.3",
    "missing_nfr": "ISO/IEC/IEEE 29148 §5.2.6 a) Complete",
    "missing_constraints": "ISO/IEC/IEEE 29148 §5.2.6 a) Complete; IEEE 830 §4.3.7",
    "scope_issue": "ISO/IEC/IEEE 29148 §5.2.5 a) Necessary",
    "excessive_detail": "ISO/IEC/IEEE 29148 §5.2.5 b) Appropriate",
    "no_traceability": "IEEE 830 §4.3.8 Traceable",
    "internal_contradiction": "IEEE 830 §4.3.4 Consistent",
    "infeasible": "ISO/IEC/IEEE 29148 §5.2.6 c) Feasible",
}


def finding_standard(level: str, criterion: str, defect_type: str) -> str:
    if level == "requirement" and criterion in REQUIREMENT_CRITERIA:
        return REQUIREMENT_CRITERIA[criterion]["std"]
    if defect_type in SET_DEFECT_STD:
        return SET_DEFECT_STD[defect_type]
    crit = DEFECT_TYPES.get(defect_type, (None, None, None))[2]
    if crit in REQUIREMENT_CRITERIA:
        return REQUIREMENT_CRITERIA[crit]["std"]
    return "ISO/IEC/IEEE 29148 §5.2.6"


# Категории для сводки (§6 ТЗ: непроверяемые, противоречивые, неполные)
SUMMARY_CATEGORY = {
    "unverifiable": "Непроверяемые", "subjectivity": "Непроверяемые", "no_quantity": "Непроверяемые",
    "ambiguity": "Непроверяемые", "undefined_term": "Непроверяемые", "negative": "Непроверяемые",
    "infeasible": "Непроверяемые",
    "contradiction": "Противоречивые", "internal_contradiction": "Противоречивые", "terminology": "Противоречивые",
    "duplicate": "Противоречивые",
    "incomplete_condition": "Неполные", "no_subject": "Неполные", "open_ended": "Неполные",
    "missing_scenario": "Неполные", "missing_dependency": "Неполные", "coverage_gap": "Неполные",
    "decomposition_gap": "Неполные", "missing_nfr": "Неполные", "missing_constraints": "Неполные",
}


def summary_category(defect_type: str) -> str:
    return SUMMARY_CATEGORY.get(defect_type, "Прочие")


def criterion_name(key: str) -> str:
    if key in REQUIREMENT_CRITERIA:
        return REQUIREMENT_CRITERIA[key]["name"]
    if key in SET_CRITERIA:
        return SET_CRITERIA[key].split(":")[0]
    if key in DOCUMENT_CRITERIA:
        return DOCUMENT_CRITERIA[key][0]
    if key in ("document", "", None):
        return "Документ целиком"
    return key


def defect_name(key: str) -> str:
    return DEFECT_TYPES.get(key, (key,))[0]


def criteria_prompt_block() -> str:
    lines = []
    for key, c in REQUIREMENT_CRITERIA.items():
        lines.append(
            f"- {key} ({c['name']}; {c['std']}): {c['question']}\n"
            f"    2 = {c['rule_2']}\n    1 = {c['rule_1']}\n    0 = {c['rule_0']}"
        )
    return "\n".join(lines)


def defects_prompt_block(scope: str = "single") -> str:
    lines = []
    for key, (name, example, crit) in DEFECT_TYPES.items():
        if scope == "single" and crit is None and key != "other":
            continue
        if scope == "set" and key not in (
            "contradiction", "duplicate", "terminology", "missing_dependency",
            "missing_scenario", "decomposition_gap", "redundancy", "other"):
            continue
        if scope == "document" and key not in (
            "coverage_gap", "scope_issue", "missing_nfr", "missing_constraints",
            "excessive_detail", "missing_scenario", "terminology", "contradiction", "other"):
            continue
        lines.append(f"- {key}: {name}" + (f" — пример: {example}" if example else ""))
    return "\n".join(lines)


# Классы дефектов в стиле журнала инспекции (Missing / Wrong / Extra / Clarity, K. Wiegers)
DEFECT_CLASS = {
    "missing": "Пропущено", "wrong": "Ошибочно", "extra": "Лишнее", "unclear": "Неясно",
}
_CLASS_OF = {
    **{k: "Пропущено" for k in ("incomplete_condition", "no_subject", "open_ended", "missing_scenario",
                                "missing_dependency", "coverage_gap", "decomposition_gap", "missing_nfr",
                                "missing_constraints", "no_traceability")},
    **{k: "Ошибочно" for k in ("contradiction", "internal_contradiction", "terminology", "infeasible")},
    **{k: "Лишнее" for k in ("design_decision", "excessive_detail", "redundancy", "duplicate", "scope_issue")},
    **{k: "Неясно" for k in ("ambiguity", "subjectivity", "unverifiable", "no_quantity", "undefined_term",
                             "negative", "compound")},
}


def defect_class(defect_type: str) -> str:
    return _CLASS_OF.get(defect_type, "Неясно")


def owner_role(defect_type: str, evidence: str = "", explanation: str = "") -> str:
    """Кто обычно исправляет такой дефект — для колонки «Ответственный» в журнале."""
    text = f"{evidence} {explanation}".lower()
    if any(w in text for w in ("api", "get", "http", "код ответа", "content-type", "url", "параметр")):
        return "Аналитик + разработчик API"
    if defect_type in ("scope_issue", "coverage_gap", "missing_nfr") or "цел" in text:
        return "Product owner + аналитик"
    if any(w in text for w in ("чек-лист", "согласующ", "тестировщик")):
        return "Автор документа (организует ревью)"
    return "Автор документа (аналитик)"
