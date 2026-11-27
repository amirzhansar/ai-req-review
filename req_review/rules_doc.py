"""Формальные правила уровня документа (дополняют Analyzer 1).

1. Незаполненные места: «—» в полях паспорта/API, «заполняются позже», пустые разделы,
   чек-листы с вариантами «Да / Нет» без отметки, пустые таблицы (согласующие).
2. Линт API-спецификации: метод GET для изменяющей операции, ошибка под кодом 2xx,
   коды ответов, упомянутые, но не описанные, заголовок кода против текста, Content-Type без тела,
   один параметр с разными типами в запросе и ответе.
3. Денежные суммы в разных единицах (тиыны/копейки и тенге/рубли).

Правила дешёвые, воспроизводимые и с высокой точностью; LLM-контролёр затем
подтверждает или отклоняет их находки.
"""
from __future__ import annotations

import re
from collections import defaultdict

from .models import Block, DocumentContext, Finding, Requirement

PLACEHOLDER_CELL = re.compile(r"^\s*([—–\-]|TBD|TBC|N/?A|н/д|\?+|\.\.\.|…)\s*\.?\s*$", re.I)
PLACEHOLDER_INNER = re.compile(r"(\b[A-Za-zА-Яа-яЁё]{2,15})\s*:\s*[—–]\s*(?=$|[.;,])")
PLACEHOLDER_TEXT = re.compile(
    r"заполня(ю|е)тся\s+\w+|не заполнен\w*|\bTBD\b|\bTBC\b|to be (defined|determined)|будет описан\w*|"
    r"будет уточн\w*|\bуточняется\b|\bXXX\b|lorem ipsum", re.I)
CHECKBOX_PAIR = re.compile(r"\bДа\s*/\s*Нет\b|\bYes\s*/\s*No\b", re.I)
KV_HEADERS = {"поле", "field", "параметр", "атрибут", "наименование", "key", "свойство"}
SKIP_SECTIONS = re.compile(r"^(содержание|оглавление|contents)$", re.I)

HTTP_METHOD_KEY = re.compile(r"rest type|http method|method|метод|тип запроса", re.I)
MUTATING = re.compile(r"save|update|create|delete|remove|set[A-Z_]|add[A-Z_]|change|"
                      r"сохран\w*|измен\w*|удал\w*|созда\w*|замен\w*|запис\w*|обнов\w*", re.I)
CODE_HEADING = re.compile(r"^\s*(\d{3})\b")
CODE_DEF_LINE = re.compile(r"^\s*(\d{3})\.\s+\S")
CODE_CONTEXT = re.compile(r"результат|код|статус|status|возвраща\w*|returns?|ответ", re.I)
MINOR_UNITS = re.compile(r"\bтиын\w*|\bкопе(йк|ек)\w*|\bcents?\b", re.I)
MAJOR_UNITS = re.compile(r"\bв\s+тенге\b|\bтенге\b|\b₸|\bрубл\w*|\bUSD\b|\bKZT\b", re.I)


def _f(defect, criterion, severity, evidence, explanation, recommendation, location="", req_ids=None,
       confidence=0.8, level="document", impact="", status="confirmed", question="") -> Finding:
    return Finding(req_ids=req_ids or [], criterion=criterion, defect_type=defect, severity=severity,
                   evidence=evidence, explanation=explanation, recommendation=recommendation, impact=impact,
                   confidence=confidence, level=level, analyzer="rules", location=location, status=status,
                   question=question)


def _tables(blocks: list[Block]) -> dict[int, dict]:
    t: dict[int, dict] = {}
    for b in blocks:
        if not b.table:
            continue
        d = t.setdefault(b.table, {"header": None, "rows": [], "heading": b.heading})
        if b.is_table_header:
            d["header"] = b
        else:
            d["rows"].append(b)
    return t


def _req_for_location(reqs: list[Requirement], loc: str) -> list[str]:
    return [r.req_id for r in reqs if r.location == loc]


# ------------------------------------------------------------- незаполненное
def placeholders(blocks: list[Block], reqs: list[Requirement]) -> list[Finding]:
    out: list[Finding] = []
    tables = _tables(blocks)

    # поля «ключ | значение» со значением «—», и «Prod: —» внутри ячейки
    for t in tables.values():
        hdr = t["header"]
        is_kv = hdr is not None and len([c for c in hdr.cells if c]) == 2 and \
            (hdr.cells[0] or "").strip().lower() in KV_HEADERS
        empty = []
        for row in t["rows"]:
            if not is_kv or len(row.cells) < 2:
                continue
            key, val = row.cells[0], " ".join(row.cells[1:])
            if PLACEHOLDER_CELL.match(val) or not val.strip():
                empty.append((f"{key}: {val or '(пусто)'}", row))
            for m in PLACEHOLDER_INNER.finditer(val):
                empty.append((f"{key}: {m.group(0).strip()}", row))
        if empty:
            names = ", ".join(e[0] for e in empty)
            out.append(_f("open_ended", "completeness", "Major", names,
                          f"В разделе «{t['heading']}» не заполнены поля: {names}.",
                          "Заполнить значения или явно указать, что поле неприменимо и почему.",
                          location=", ".join(e[1].location for e in empty),
                          impact="Нельзя реализовать или проверить то, что зависит от этих значений "
                                 "(например, адрес продуктивного окружения).", confidence=0.85,
                          question=f"Какие значения у полей: {', '.join(e[0].split(':')[0] for e in empty)}? "
                                   f"Если поле неприменимо — почему?"))

    # «заполняются тестировщиками», «в источнике не заполнен»
    for b in blocks:
        if b.is_heading or b.table:
            continue
        m = PLACEHOLDER_TEXT.search(b.text)
        if m:
            out.append(_f("open_ended", "completeness", "Major", b.text[:160],
                          f"Раздел «{b.heading}» содержит заглушку вместо содержания («{m.group(0)}»).",
                          "Заполнить раздел до передачи документа в разработку.", location=b.location,
                          req_ids=_req_for_location(reqs, b.location), confidence=0.85))

    # пустые разделы: заголовок, за которым сразу идёт заголовок того же или более высокого уровня
    for i, b in enumerate(blocks):
        if not b.is_heading or SKIP_SECTIONS.match(b.text):
            continue
        nxt = blocks[i + 1] if i + 1 < len(blocks) else None
        if nxt is None or (nxt.is_heading and nxt.level <= b.level):
            out.append(_f("open_ended", "completeness", "Minor", f"{b.text} — (нет содержания)",
                          f"Раздел «{b.text}» пуст.", "Заполнить раздел или удалить его.",
                          location=b.location, confidence=0.7))

    # чек-листы «Да / Нет» без отметки
    for t in tables.values():
        unfilled = [r for r in t["rows"] if sum(1 for c in r.cells if CHECKBOX_PAIR.search(c or "")) >= 1]
        if len(unfilled) >= 2:
            out.append(_f("open_ended", "completeness", "Major",
                          f"{unfilled[0].text[:110]} … (всего {len(unfilled)} строк)",
                          f"Чек-лист в разделе «{t['heading']}» не заполнен: в {len(unfilled)} пунктах оставлены "
                          f"варианты «Да / Нет» без отметки. Ревью требований фактически не проведено.",
                          "Провести ревью и проставить отметки по каждому пункту.",
                          location=f"{unfilled[0].location} – {unfilled[-1].location}", confidence=0.9))

    # пустые таблицы (только заголовок)
    for t in tables.values():
        if t["header"] is not None and not t["rows"]:
            out.append(_f("open_ended", "completeness", "Major", t["header"].text,
                          f"Таблица «{t['header'].text}» в разделе «{t['heading']}» пуста.",
                          "Заполнить таблицу (например, согласующих) до передачи документа в разработку.",
                          location=t["header"].location, confidence=0.85))
    return out


# ------------------------------------------------------------------ линт API
def api_lint(blocks: list[Block], reqs: list[Requirement]) -> list[Finding]:
    out: list[Finding] = []
    text_all = "\n".join(b.text for b in blocks)
    if not re.search(r"\b(GET|POST|PUT|PATCH|DELETE)\b|\b[2-5]\d\d\b.*(ответ|response|ok|error)", text_all, re.I):
        return out

    # 1. GET для изменяющей операции
    method_rows = [b for b in blocks if b.table and len(b.cells) >= 2 and HTTP_METHOD_KEY.fullmatch(b.cells[0].strip())]
    for row in method_rows:
        if row.cells[1].strip().upper() != "GET":
            continue
        same = [b for b in blocks if b.table == row.table and b is not row and not b.is_table_header]
        hits = [b for b in same if re.search(r"url|описан|description|curl|endpoint|назначени", b.cells[0] if b.cells else "", re.I)
                and MUTATING.search(" ".join(b.cells[1:]))]
        logic = [b for b in blocks if b.heading and re.search(r"логик|logic", b.heading, re.I) and MUTATING.search(b.text)]
        if hits or logic:
            ev = [row.text] + [h.text[:80] for h in hits[:2]] + [l.text[:60] for l in logic[:1]]
            out.append(_f("contradiction", "consistency", "Critical", " / ".join(ev),
                          "Метод GET указан для операции, которая изменяет данные (сохранение/замена настройки). "
                          "GET по HTTP-семантике безопасный и не меняет состояние: его кэшируют, повторяют и "
                          "логируют прокси вместе с параметрами.",
                          "Использовать POST/PUT (или PATCH) с телом запроса; привести в соответствие CURL и URL.",
                          question="Какой HTTP-метод и формат тела запроса утверждены для сохранения настройки?",
                          location=row.location, impact="Повторы и кэширование запроса могут менять настройки клиента; "
                          "параметры попадают в логи.", confidence=0.85))

    # 2. разделы кодов ответа
    sections: list[tuple[str, Block, list[Block]]] = []      # (код, заголовок, содержимое)
    cur = None
    for b in blocks:
        if b.is_heading:
            m = CODE_HEADING.match(b.text)
            cur = (m.group(1), b, []) if m else None
            if cur:
                sections.append(cur)
            continue
        if cur:
            cur[2].append(b)

    defined = {CODE_DEF_LINE.match(b.text).group(1): b for b in blocks
               if not b.is_heading and CODE_DEF_LINE.match(b.text)}
    mentioned: dict[str, Block] = {}
    for b in blocks:
        if b.is_heading or b.table:
            continue
        if CODE_CONTEXT.search(b.text) or re.fullmatch(r"\d{3}", b.text.strip()):
            for c in re.findall(r"\b([1-5]\d{2})\b", b.text):
                mentioned.setdefault(c, b)
    for code, hb, _ in sections:
        mentioned.setdefault(code, hb)

    if defined:
        missing = [c for c in sorted(mentioned) if c not in defined]
        for c in missing:
            b = mentioned[c]
            out.append(_f("missing_dependency", "coverage", "Major", b.text[:140],
                          f"Код ответа {c} используется в документе, но не описан в перечне статусов "
                          f"({', '.join(sorted(defined))}).",
                          f"Добавить код {c} в перечень статусов с условием и примером ответа, либо убрать упоминание.",
                          location=b.location, confidence=0.8))

    for code, hb, content in sections:
        body = " ".join(x.text for x in content)
        # заголовок одного кода, а в тексте «возвращается другой»
        m = re.search(r"возвраща\w*\s+(\d{3})|returns?\s+(\d{3})", body, re.I)
        other = (m.group(1) or m.group(2)) if m else None
        if other and other != code:
            out.append(_f("contradiction", "consistency", "Major", f"{hb.text} / {m.group(0)}",
                          f"Раздел озаглавлен кодом {code}, но текст раздела говорит, что возвращается {other}.",
                          f"Определить, какой код возвращается в этом случае, и привести заголовок и перечень статусов к одному.",
                          location=hb.location, confidence=0.85,
                          question=f"Какой код должен вернуться в этом случае: {code} или {other}?"))
        # ошибка под кодом успеха
        if code.startswith("2") and re.search(r'"(result|status)"\s*:\s*"(ERROR|FAIL\w*)"|"error"\s*:', body, re.I):
            out.append(_f("contradiction", "consistency", "Major",
                          f"{hb.text} / " + next(x.text for x in content if re.search(r"ERROR|error", x.text)),
                          f"Ответ с ошибкой (ERROR) описан под успешным кодом {code}. Клиент, который проверяет "
                          f"HTTP-статус, примет отказ за успех.",
                          "Возвращать ошибку валидации с кодом 4xx (например, 400/422) и описать это в перечне статусов.",
                          location=hb.location, confidence=0.85,
                          question="С каким HTTP-кодом возвращать ошибку валидации суммы?"))
        if code == "200" and re.search(r"created", hb.text, re.I):
            out.append(_f("terminology", "consistency", "Minor", hb.text,
                          "Код 200 подписан как «Created», хотя «Created» — это 201. Неясно, какой код возвращается при создании.",
                          "Указать один код: 200 OK для замены настройки или 201 Created для создания.",
                          location=hb.location, confidence=0.75))

    # 3. Content-Type задан, а тело не используется
    for b in blocks:
        if re.search(r"content-type", b.text, re.I) and re.search(r"json|xml", b.text, re.I):
            sib = [x for x in blocks if x.heading == b.heading and x is not b and
                   re.search(r"тело не используется|без тела|body is not used|no body", x.text, re.I)]
            if sib:
                out.append(_f("internal_contradiction", "consistency", "Minor", f"{b.text} / {sib[0].text}",
                              "Указан Content-Type с форматом тела, но сказано, что тело запроса не используется.",
                              "Убрать Content-Type или описать тело запроса.", location=b.location, confidence=0.75))

    # 4. один параметр — разные типы в разных таблицах
    fmt: dict[str, list[tuple[str, Block]]] = defaultdict(list)
    for b in blocks:
        if b.table and b.header and not b.is_table_header:
            hdr = [h.lower() for h in b.header]
            if hdr and hdr[0] in ("parameter", "параметр", "поле", "field", "name") and any(h in ("format", "тип", "type", "формат") for h in hdr):
                i = next(i for i, h in enumerate(hdr) if h in ("format", "тип", "type", "формат"))
                if i < len(b.cells) and b.cells[0]:
                    fmt[b.cells[0]].append((b.cells[i].lower(), b))
    for name, items in fmt.items():
        kinds = {k for k, _ in items}
        if len(kinds) > 1:
            ids = [r.req_id for r in reqs for _, blk in items if r.location == blk.location]
            out.append(_f("terminology", "consistency", "Major",
                          " / ".join(f"{name}: {k} ({blk.heading})" for k, blk in items),
                          f"Параметр «{name}» описан с разными типами: {', '.join(sorted(kinds))}.",
                          f"Использовать один тип для «{name}» в запросе, ответе и модели данных.",
                          location=", ".join(blk.location for _, blk in items), req_ids=ids, level="set",
                          confidence=0.85))
    return out


# --------------------------------------------------------------- единицы сумм
def money_units(blocks: list[Block], reqs: list[Requirement]) -> list[Finding]:
    minor = [b for b in blocks if not b.is_heading and MINOR_UNITS.search(b.text)]
    major = [b for b in blocks if not b.is_heading and MAJOR_UNITS.search(b.text) and
             re.search(r"порог|сумм|amount|лимит|limit|расход", b.text, re.I)]
    if not minor or not major:
        return []
    mb = minor[0]
    other = next((b for b in major if b is not mb), major[0])
    mm, om = MINOR_UNITS.search(mb.text), MAJOR_UNITS.search(other.text)
    ev_a = mb.text[max(0, mm.start() - 40):mm.end() + 20].strip()
    ev_b = other.text[max(0, om.start() - 40):om.end() + 10].strip()
    ids = sorted(set(_req_for_location(reqs, mb.location) + _req_for_location(reqs, other.location)))
    return [_f("terminology", "consistency", "Major", f"{ev_a} / {ev_b}",
               "Денежные суммы описаны в разных единицах (дробные и целые единицы валюты), правило пересчёта "
               "и округления не задано. Сравнение суммы расходов с порогом может дать ошибку в 100 раз.",
               "Зафиксировать одну единицу хранения и сравнения (например, тиыны) и правило перевода для UI и API.",
               location=f"{mb.location}, {other.location}", req_ids=ids, level="set", confidence=0.7,
               question="В каких единицах хранить и сравнивать суммы и как округлять при переводе?")]


def analyze_document(blocks: list[Block], reqs: list[Requirement], ctx: DocumentContext) -> list[Finding]:
    out = placeholders(blocks, reqs) + api_lint(blocks, reqs) + money_units(blocks, reqs)
    if not ctx.version and not any("верси" in f.evidence.lower() for f in out):
        out.append(_f("missing_constraints", "document", "Minor", "отсутствует в документе: версия документа",
                      "Не указана версия документа — нельзя однозначно сослаться на проверенную редакцию.",
                      "Добавить версию и дату редакции, вести историю изменений.", confidence=0.7))
    return out
