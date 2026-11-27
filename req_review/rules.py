"""Analyzer 1 — лингвистический анализ формальными правилами.

Детерминированно и воспроизводимо ловит то, что можно поймать без ИИ:
размытые слова, отрицательные формулировки, «и т.д.», безличные конструкции,
технологии в тексте требования, нереализуемые абсолюты. Эти находки
передаются LLM как подсказки — модель подтверждает или отклоняет их с учётом контекста.
"""
from __future__ import annotations

import re

from .models import DocumentContext, Finding, Requirement

# (регулярка, тип дефекта, критичность, пояснение)
VAGUE_TERMS: list[tuple[str, str, str, str]] = [
    # неопределённые характеристики скорости/объёма
    (r"быстр\w*|оперативн\w*|мгновенн\w*|незамедлительн\w*|в кратчайш\w* срок\w*|quickly|fast|instant\w*",
     "ambiguity", "Major", "Не определено числовое значение времени."),
    (r"своевременн\w*|timely|в разумн\w* срок\w*|reasonabl\w*",
     "undefined_term", "Major", "Не определено, какой срок считается своевременным/разумным."),
    (r"больш\w* (количеств\w*|объ[её]м\w*|числ\w*)|много\w*|множеств\w*|высок\w* нагрузк\w*|large number|many",
     "no_quantity", "Major", "Нет количественного значения."),
    (r"минимальн\w*|максимальн\w*|оптимальн\w*|эффективн\w*|достаточн\w*|адекватн\w*|"
     r"optimal\w*|efficient\w*|sufficient\w*|adequate\w*",
     "ambiguity", "Major", "Оценочное слово без измеримого критерия."),
    # субъективность
    (r"удобн\w*|понятн\w*|интуитивн\w*|простой|простого|простым|прост\w{0,2} в\b|красив\w*|приятн\w*|"
     r"современн\w*|дружелюбн\w*|user[- ]friendly|intuitive\w*|easy|simple|nice|modern",
     "subjectivity", "Major", "Субъективная оценка, у каждого читателя своя."),
    # непроверяемость
    (r"корректн\w*|правильн\w*|надлежащ\w*|должным образом|нормальн\w*|стабильн\w*|надёжн\w*|надежн\w*|"
     r"correctly|properly|appropriate\w*|robust\w*|reliabl\w*",
     "unverifiable", "Major", "Нет критерия, по которому можно установить выполнение."),
    # условные/уклончивые обороты
    (r"при необходимости|по возможности|если возможно|по мере необходимости|в случае необходимости|"
     r"как правило|обычно|желательно|if necessary|as needed|if possible|where appropriate|usually",
     "undefined_term", "Major", "Не определено, кто и по какому признаку решает, что «необходимо»/«возможно»."),
    (r"\bи т\.\s?д\.?|\bи т\.\s?п\.?|\bи др\.?|\bи прочее|\betc\.?|\band so on|\bTBD\b|\bTBC\b|\bуточняется\b|\bуточнить\b|\?\?\?",
     "open_ended", "Major", "Открытый перечень или незаполненное значение — объём требования не определён."),
    (r"\bи/или\b|\band/or\b",
     "ambiguity", "Minor", "«и/или» допускает несколько толкований."),
    (r"\bнекотор\w*|\bразличн\w*|\bряд\b|\bнекий\b|\bнекая\b|\bsome\b|\bvarious\b|\bseveral\b",
     "undefined_term", "Minor", "Неопределённое количество/набор."),
    (r"\bпо умолчанию\b(?![^.]{0,40}(—|:|=|равн|включ|выключ|отключ|активн|неактивн|пуст|\d|true|false|\bда\b|\bнет\b))",
     "incomplete_condition", "Minor", "Значение по умолчанию упомянуто, но не указано."),
]

ABSOLUTES = re.compile(
    r"100\s?%|в любых условиях|без (каких-либо )?ошибок|без сбоев|"
    r"любое количество|неограниченн\w*|бесконечн\w*|unlimited|any number|without any error", re.I)
WEAK_ABSOLUTES = re.compile(r"\bникогда\b|\bвсегда\b|\bnever\b|\balways\b", re.I)

NEGATIVE = re.compile(r"\bне (долж(ен|на|но|ны)|допуска\w*|позволя\w*)|\bshall not\b|\bmust not\b", re.I)
# «не должна допускать неправильную/ошибочную/некорректную ...» — отрицание + размытость
NEGATIVE_VAGUE = re.compile(r"не\s+долж\w+\s+допуска\w*\s+\w*(неправильн|ошибочн|некорректн|сбо|ошиб)", re.I)

SUBJECT_WORDS = (r"систем\w*|приложени\w*|сервис\w*|модул\w*|пользовател\w*|администратор\w*|оператор\w*|"
                 r"клиент\w*|сервер\w*|API|портал\w*|платформ\w*|интерфейс\w*|компонент\w*|подсистем\w*|"
                 r"бот\w*|сайт\w*|менеджер\w*|сотрудник\w*|приложение|system|application|user|service")
# «должна выполняться проверка», «должен быть реализован», «необходимо обеспечить» — нет субъекта
PASSIVE = re.compile(
    r"^(\s*(при|в случае|после|перед|если)[^,]{0,80},\s*)?"
    r"(долж(ен|на|но|ны)\s+(быть\s+)?\w+(ться|ся|н|на|но|ны|ен|ено|ены)\b|необходимо\s+\w+|требуется\s+\w+)", re.I)

COMPOUND = re.compile(
    r"долж(ен|на|но|ны)\s+[^.;]{3,120}?\s+(и|а также|,\s*а также|and)\s+"
    r"(\w+(ть|ться|ить|ать|ять|еть|овать)|shall|must|долж\w+)\b", re.I)

INCOMPLETE_ERROR = re.compile(r"\b(при|в случае)\s+(ошибк\w*|сбо\w*|неудач\w*|проблем\w*)\b(?!\s+(авторизац|оплат|"
                              r"валидац|подключ|соединен|\w+ции|\w+ния|типа|кода|\d))", re.I)

TECH = re.compile(
    r"\b(PostgreSQL|MySQL|Oracle|MongoDB|Redis|Kafka|RabbitMQ|Elasticsearch|ClickHouse|SQLite|"
    r"React|Vue|Angular|Laravel|Django|Flask|Spring|Node\.?js|\.NET|Java|Python|PHP|Go(lang)?|Kotlin|Swift|"
    r"Docker|Kubernetes|k8s|AWS|Azure|GCP|nginx|Apache|jQuery|Bootstrap|Tailwind|"
    r"Microsoft SQL|MS SQL|1С|1C|Bitrix|WordPress)\b")
TECH_JUSTIFIED = re.compile(r"ограничени|обязательн|в соответствии|согласно|стандарт|корпоративн|"
                            r"уже используется|существующ|требовани[ея] заказчика|политик", re.I)

# слова «производительности», при которых ждём число
PERF_WORDS = re.compile(r"врем\w* (отклика|ответа|загрузки|обработки)|производительност\w*|нагрузк\w*|"
                        r"пропускн\w*|доступност\w*|response time|throughput|latency|uptime", re.I)
HAS_NUMBER = re.compile(r"\d")


def _quote(text: str, m: re.Match, pad: int = 40) -> str:
    a, b = max(0, m.start() - pad), min(len(text), m.end() + pad)
    s = text[a:b].strip()
    return ("…" if a > 0 else "") + s + ("…" if b < len(text) else "")


def analyze_requirement(req: Requirement, ctx: DocumentContext | None = None) -> list[Finding]:
    if req.kind.startswith("параметр API"):
        return []              # строки таблиц параметров проверяет api_lint и LLM, а не лингвистика
    t = req.text
    first_line = t.split("\n", 1)[0]
    out: list[Finding] = []
    glossary = {k.lower() for k in (ctx.glossary if ctx else {})}

    def add(defect, criterion, severity, m_or_quote, explanation, recommendation, confidence=0.75, wording=""):
        ev = _quote(t, m_or_quote) if isinstance(m_or_quote, re.Match) else m_or_quote
        out.append(Finding(
            req_ids=[req.req_id], criterion=criterion, defect_type=defect, severity=severity,
            evidence=ev, explanation=explanation, recommendation=recommendation,
            suggested_wording=wording, confidence=confidence, level="requirement",
            analyzer="rules", location=req.location))

    seen_spans: list[tuple[int, int]] = []
    for pattern, defect, sev, why in VAGUE_TERMS:
        for m in re.finditer(pattern, t, re.I):
            word = m.group(0).lower()
            if any(word in g or g in word for g in glossary):
                continue                      # термин определён в глоссарии — не дефект
            if any(a <= m.start() < b for a, b in seen_spans):
                continue
            # «максимальное время — 2 с», «надёжность 99,9 %» — число рядом снимает размытость
            if defect in ("ambiguity", "no_quantity", "unverifiable", "undefined_term") and \
                    HAS_NUMBER.search(t[m.end():m.end() + 45]):
                continue
            seen_spans.append((m.start(), m.end()))
            crit = {"subjectivity": "verifiability", "unverifiable": "verifiability",
                    "no_quantity": "verifiability", "open_ended": "completeness",
                    "incomplete_condition": "completeness"}.get(defect, "unambiguity")
            add(defect, crit, sev, m, f"«{m.group(0)}»: {why}",
                "Заменить на измеримое значение или явный критерий; значение согласовать с заказчиком.",
                confidence=0.7 if sev == "Major" else 0.6)
            break                              # один раз на шаблон, чтобы не спамить

    m = ABSOLUTES.search(t)
    if m:
        add("infeasible", "feasibility", "Major", m,
            f"«{m.group(0)}» — абсолютная формулировка, на практике недостижима или не проверяется.",
            "Задать реалистичный целевой показатель и условия (например, доступность X% в месяц).", 0.6)
    else:
        m = WEAK_ABSOLUTES.search(t)
        if m:
            add("infeasible", "feasibility", "Observation", m,
                f"«{m.group(0)}» — абсолют; стоит проверить, нет ли исключений (сбой, обслуживание, отказ сети).",
                "Описать исключения или заменить на измеримый показатель.", 0.4)

    m = NEGATIVE.search(t)
    if m:
        vague = NEGATIVE_VAGUE.search(t)
        add("negative", "verifiability", "Major" if vague else "Minor", m,
            "Отрицательная формулировка" + (" с размытым объектом — непонятно, что именно считается нарушением."
                                            if vague else " — проверить «отсутствие» сложнее, чем наличие поведения."),
            "Переформулировать позитивно: что система ДОЛЖНА делать в этой ситуации.", 0.6 if vague else 0.45)

    table_row = req.kind == "критерий приёмки"
    m = None if table_row else PASSIVE.search(first_line)
    if m and not re.search(rf"\b({SUBJECT_WORDS})\b", first_line[:m.end() + 60], re.I):
        add("no_subject", "completeness", "Major", m,
            "Не указан субъект: непонятно, кто/что выполняет действие.",
            "Указать субъект: «Система должна…», «Администратор должен иметь возможность…».", 0.65,
            "«<Субъект> должен(на) <действие> <объект> <условие>»")

    m = None if table_row else COMPOUND.search(first_line)
    if m:
        add("compound", "atomicity", "Minor", m,
            "В одном требовании несколько действий — их можно реализовать и проверить отдельно.",
            "Разделить на отдельные требования с собственными ID.", 0.55)

    m = INCOMPLETE_ERROR.search(t)
    if m:
        add("incomplete_condition", "completeness", "Major", m,
            f"«{m.group(0)}»: не указано, какая именно ошибка, и что/кому должно произойти.",
            "Перечислить типы ошибок, реакцию системы и получателя сообщения.", 0.6)

    m = TECH.search(t)
    if m and not TECH_JUSTIFIED.search(t) and req.kind != "constraint":
        add("design_decision", "abstraction", "Observation", m,
            f"Упомянута конкретная технология «{m.group(0)}» без обоснования. Это не обязательно дефект: "
            f"если это архитектурное ограничение — стоит указать причину или вынести в раздел ограничений.",
            "Проверить, является ли технология обязательным ограничением; если нет — описать потребность.", 0.45)

    if PERF_WORDS.search(t) and not HAS_NUMBER.search(t):
        m = PERF_WORDS.search(t)
        add("no_quantity", "verifiability", "Major", m,
            "Нефункциональная характеристика без числового значения — проверить нельзя.",
            "Указать целевое значение и условия измерения (нагрузка, объём данных, окружение).", 0.7,
            "«… не более X <ед.> при <условия Y>» (X и Y согласовать с заказчиком)")


    if len(first_line) > 400:
        add("compound", "clarity", "Minor", first_line[:150] + "…",
            "Очень длинная формулировка — вероятно, несколько требований или лишние детали.",
            "Сократить и при необходимости разбить на несколько требований.", 0.5)
    return out


def analyze_ids(reqs: list[Requirement]) -> list[Finding]:
    """Проверки набора, которые делаются без ИИ: дубли ID, ссылки на несуществующие требования."""
    out: list[Finding] = []
    ids = {r.req_id for r in reqs}
    gen = [r for r in reqs if r.id_generated and r.kind != "критерий приёмки"]
    if gen:      # одно замечание на документ вместо отдельного на каждое требование
        secs = sorted({r.section for r in gen if r.section})
        out.append(Finding(
            req_ids=[], criterion="traceability", defect_type="no_traceability",
            severity="Major" if len(gen) > len(reqs) / 3 else "Minor",
            evidence=f"{len(gen)} из {len(reqs)} требований без идентификатора: разделы {', '.join(secs[:6])}",
            explanation=f"У {len(gen)} требований нет идентификаторов в документе (агент присвоил "
                        f"{gen[0].req_id}…{gen[-1].req_id}). На них нельзя сослаться в задачах, тестах и при согласовании.",
            recommendation="Пронумеровать все требования, включая нефункциональные, требования к данным и интеграции.",
            confidence=0.9, level="document", analyzer="rules", location=gen[0].location))
    for r in reqs:
        if "#" in r.req_id:
            base = r.req_id.split("#")[0]
            out.append(Finding(
                req_ids=[base, r.req_id], criterion="consistency", defect_type="duplicate",
                severity="Major", evidence=f"{base}: {r.text[:100]}",
                explanation=f"Идентификатор {base} используется в документе несколько раз.",
                recommendation="Сделать ID уникальными.", confidence=0.95, level="set",
                analyzer="rules", location=r.location))
        for ref in r.references:
            if ref not in ids and re.match(r"^(REQ|FR|NFR|ФТ|НФТ|BR|SR|US|TR|UC)", ref, re.I):
                out.append(Finding(
                    req_ids=[r.req_id], criterion="coverage", defect_type="missing_dependency",
                    severity="Major", evidence=r.text[:160],
                    explanation=f"Требование ссылается на {ref}, которого нет в документе.",
                    recommendation=f"Добавить {ref} или исправить ссылку.", confidence=0.85,
                    level="set", analyzer="rules", location=r.location))
    return out


def analyze_scope(reqs: list[Requirement], ctx: DocumentContext) -> list[Finding]:
    """Требование затрагивает то, что документ явно вынес за границы системы («Не входит: …»)."""
    out: list[Finding] = []
    text = (ctx.out_of_scope or "").strip()
    if not text:
        return out
    items = [i.strip(" .;") for i in re.split(r"[,;\n]|\bи\b", re.sub(r"^[^:]{0,40}:", "", text)) if len(i.strip()) > 3]
    for item in items:
        words = re.findall(r"[а-яёa-z]{4,}", item.lower())
        if not words:
            continue
        head = words[0][:5]                       # главное слово пункта: «оплата», «телемедицина»
        for r in reqs:
            if re.search(rf"\b{re.escape(head)}\w*", r.text.lower()):
                m = re.search(rf"\b{re.escape(head)}\w*", r.text, re.I)
                out.append(Finding(
                    req_ids=[r.req_id], criterion="necessity", defect_type="scope_issue", severity="Major",
                    evidence=_quote(r.text, m),
                    explanation=f"Требование затрагивает «{item}», а документ относит это к тому, что не входит в область системы.",
                    impact="Работы вне согласованного объёма; противоречие между требованием и границами системы.",
                    recommendation="Удалить требование или пересмотреть границы системы и согласовать с заказчиком.",
                    confidence=0.55, level="requirement", analyzer="rules", status="needs_clarification",
                    location=r.location))
    return out
