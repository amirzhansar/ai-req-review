"""Requirements Extractor: отделяет требования, ID, контекст документа и связи."""
from __future__ import annotations

import re

from .models import Block, DocumentContext, Requirement

# REQ-001, FR-01, NFR.1, ФТ-1, НФТ-02, BR-1, US-12, SR-1.2, TR_05, [REQ-7]
ID_CORE = r"[A-ZА-ЯЁ]{1,6}(?:[-_.][A-ZА-ЯЁ]{1,6})*[-_.]?\d{1,4}(?:\.\d{1,3})*"
ID_AT_START = re.compile(rf"^\s*\[?(?P<id>{ID_CORE})\]?\s*(?:[.:)\-–—|]\s*)?(?P<text>.*)$", re.S)
ID_ANYWHERE = re.compile(rf"(?<![\wА-Яа-яЁё-])({ID_CORE})(?![\wА-Яа-яЁё])")
MODAL = re.compile(
    r"\b(долж(ен|на|но|ны)|необходимо|требуется|обязан[аоы]?|"
    r"shall|must|should|is required to|will)\b", re.I)
BULLET = re.compile(r"^\s*([•\-–—*·]|\d+[.)]|[а-яa-z][.)])\s+")
# слова, которые выглядят как ID, но им не являются
ID_STOPLIST = {"ISO", "IEC", "IEEE", "UTF-8", "HTTP", "HTTPS", "TLS", "SSL", "SHA", "MD5", "PDF", "API", "ГОСТ"}

SECTION_KEYS = {
    "goals": ("цел", "goal", "objective", "бизнес-задач", "назначение"),
    "out_of_scope": ("не входит", "вне област", "out of scope", "исключ"),
    "scope": ("область", "границ", "scope", "объём", "объем", "контекст системы"),
    "glossary": ("термин", "глоссар", "определени", "glossary", "сокращени"),
    "constraints": ("ограничени", "constraint"),
    "assumptions": ("допущени", "предположени", "assumption"),
}


def _looks_like_id(token: str) -> bool:
    up = token.upper()
    if any(up.startswith(s) for s in ID_STOPLIST):
        return False
    # «1.2.3» без букв — номер раздела, а не ID
    return bool(re.search(r"[A-ZА-ЯЁ]", up))


def extract_requirements(blocks: list[Block]) -> list[Requirement]:
    reqs: list[Requirement] = []
    seen: set[str] = set()
    current: Requirement | None = None
    pending_id: tuple[str, Block] | None = None    # ID в отдельной строке (таблица в TXT/PDF)

    ac_n = 0
    for b in blocks:
        if b.is_heading or b.is_table_header:
            current = None
            pending_id = None
            continue
        text = b.text.strip()
        if b.table:
            current = None
            m_id = ID_AT_START.match(text)
            if not (m_id and _looks_like_id(m_id.group("id"))):
                kind = _table_kind(b)
                if kind == "ac":
                    ac_n += 1
                    reqs.append(Requirement(req_id=f"КП-{ac_n}", text=_pair(b), location=b.location,
                                            section=b.heading, kind="критерий приёмки", id_generated=True))
                elif kind in ("api-request", "api-response"):
                    name = next((c for c in b.cells if c), "")
                    side = "ответ" if kind == "api-response" else "запрос"
                    uid = f"API-{side}-{name}"
                    if uid in seen:
                        continue
                    seen.add(uid)
                    reqs.append(Requirement(req_id=uid, text=_pair(b), location=b.location, section=b.heading,
                                            kind=f"параметр API ({side})", doc_id=f"{name} ({b.heading})"))
                continue
        bare = re.fullmatch(rf"\[?({ID_CORE})\]?[.:]?", text)
        if bare and _looks_like_id(bare.group(1)):
            pending_id = (bare.group(1), b)
            current = None
            continue
        if pending_id and MODAL.search(text):
            text = f"{pending_id[0]} {text}"
        pending_id = None
        m = ID_AT_START.match(text)
        rid = m.group("id") if m else None
        if rid and _looks_like_id(rid) and len(m.group("text").strip()) >= 8:
            body = m.group("text").strip()
            # строка таблицы «REQ-1 | текст | приоритет» — текст это самая длинная ячейка
            if "|" in body:
                cells = [c.strip() for c in body.split("|") if c.strip()]
                body = max(cells, key=len) if cells else body
            uid = rid
            n = 2
            while uid in seen:            # повторный ID — тоже дефект, но не теряем требование
                uid = f"{rid}#{n}"
                n += 1
            seen.add(uid)
            current = Requirement(req_id=uid, text=body, location=b.location, section=b.heading, doc_id=rid)
            reqs.append(current)
            continue

        # продолжение предыдущего требования (подпункты, критерии приёмки)
        if current and b.heading == current.section and (
            current.text.rstrip().endswith(":") or BULLET.match(text) or text[:1].islower()
        ):
            current.text += "\n" + text
            continue
        current = None

    if not reqs:
        reqs = _extract_by_modal_verbs(blocks)
    else:
        reqs += _extract_unnumbered(blocks, {r.text.split(chr(10))[0] for r in reqs}, len(reqs))

    pos = {}
    for i, b in enumerate(blocks):
        pos.setdefault(b.location, i)
    reqs.sort(key=lambda r: pos.get(r.location, 10 ** 6))
    ids = {r.req_id for r in reqs}
    for r in reqs:
        r.references = sorted({x for x in ID_ANYWHERE.findall(r.text)
                               if x != r.req_id and _looks_like_id(x)})
        parent = re.sub(r"\.\d{1,3}$", "", r.req_id)
        if parent != r.req_id and parent in ids:
            r.parent_id = parent
        r.kind = r.kind or _guess_kind(r)
    return reqs


AC_HEAD = re.compile(r"критери\w* при[её]мк|acceptance|сценари\w* приёмк", re.I)


def _table_kind(b: Block) -> str:
    hdr = " ".join(b.header).lower()
    if AC_HEAD.search(b.heading) or re.search(r"ожидаем|expected", hdr):
        return "ac"
    first = (b.header[0] if b.header else "").lower()
    if first in ("parameter", "параметр", "поле", "field", "name", "имя") and re.search(r"format|тип|type|формат", hdr):
        return "api-response" if re.search(r"ответ|response|output", b.heading, re.I) else "api-request"
    return ""


def _pair(b: Block) -> str:
    """Строка таблицы → «Заголовок: значение; …», чтобы требование читалось без таблицы."""
    if not b.header:
        return b.text
    parts = [f"{h}: {v}" if h else v for h, v in zip(b.header, b.cells) if v]
    return "; ".join(parts)


def _extract_by_modal_verbs(blocks: list[Block]) -> list[Requirement]:
    """Документ без ID: требованием считаем предложение с модальным глаголом."""
    reqs = []
    n = 0
    for b in blocks:
        if b.is_heading or b.is_table_header or len(b.text) < 15:
            continue
        sec = b.heading.lower()
        if any(k in sec for k in SECTION_KEYS["glossary"] + SECTION_KEYS["goals"]):
            continue
        if MODAL.search(b.text):
            n += 1
            reqs.append(Requirement(req_id=f"AUTO-{n:03d}", text=BULLET.sub("", b.text).strip(),
                                    location=b.location, section=b.heading, id_generated=True))
    return reqs


REQ_SECTION = re.compile(r"требован|правил|логика|requirement|rule", re.I)
NOT_REQ_SECTION = re.compile(r"тестирован|ревью|согласующ|критери[ий] при[её]мк|общие сведения|параметр", re.I)


def _extract_unnumbered(blocks: list[Block], taken: set[str], start: int) -> list[Requirement]:
    """Документ с ID, но часть требований (НФТ, данные, интеграция, правила API) записана без ID."""
    out, n = [], 0
    for b in blocks:
        t = b.text.strip()
        if b.is_heading or b.table or len(t) < 20 or ID_AT_START.match(t) and _looks_like_id(ID_AT_START.match(t).group("id")):
            continue
        if not REQ_SECTION.search(b.heading) or NOT_REQ_SECTION.search(b.heading):
            continue
        if any(t in x or x in t for x in taken):
            continue
        n += 1
        out.append(Requirement(req_id=f"AUTO-{n:03d}", text=BULLET.sub("", t).strip(), location=b.location,
                               section=b.heading, id_generated=True))
    return out


def _guess_kind(r: Requirement) -> str:
    t = (r.req_id + " " + r.section + " " + r.text).lower()
    if re.search(r"\bн?фт\b|nfr|нефункц|производител|безопасн|доступност|надёжн|надежн|"
                 r"performance|security|availability|время отклика", t):
        return "non-functional"
    if re.search(r"ограничен|constraint", t):
        return "constraint"
    if re.search(r"\bus-|user stor|как .{1,40}, я хочу", t):
        return "user story"
    if re.search(r"\bbr-|бизнес-требован|business req", t):
        return "business"
    return "functional"


def extract_context(blocks: list[Block], extra_context: str = "") -> DocumentContext:
    ctx = DocumentContext(extra_context=extra_context.strip())
    for b in blocks[:15]:
        if not ctx.title and (b.is_heading or len(b.text) < 120):
            ctx.title = b.text.strip()
        m = re.search(r"(верси[яи]|version|ред\.)\s*[:№]?\s*v?([\d][\d.]*)", b.text, re.I)
        if m and not ctx.version:
            ctx.version = m.group(2)

    bucket = None
    for b in blocks:
        if b.is_heading:
            h = b.text.lower()
            bucket = None
            for key, words in SECTION_KEYS.items():   # out_of_scope проверяется раньше scope
                if any(w in h for w in words):
                    bucket = key
                    break
            continue
        if bucket is None or ID_AT_START.match(b.text) and MODAL.search(b.text):
            continue
        t = b.text.strip()
        if bucket == "goals":
            ctx.goals.append(BULLET.sub("", t))
        elif bucket == "scope":
            ctx.scope += t + "\n"
        elif bucket == "out_of_scope":
            ctx.out_of_scope += t + "\n"
        elif bucket == "constraints":
            ctx.constraints.append(BULLET.sub("", t))
        elif bucket == "assumptions":
            ctx.assumptions.append(BULLET.sub("", t))
        elif bucket == "glossary":
            parts = re.split(r"\s*(?:\||—|–|:|\s-\s)\s*", BULLET.sub("", t), maxsplit=1)
            if len(parts) == 2 and len(parts[0]) < 60:
                ctx.glossary[parts[0].strip()] = parts[1].strip()
    return ctx


def context_prompt_block(ctx: DocumentContext, limit: int = 6000) -> str:
    parts = [f"Документ: {ctx.title or '—'}" + (f", версия {ctx.version}" if ctx.version else "")]
    if ctx.goals:
        parts.append("Цели:\n" + "\n".join(f"- {g}" for g in ctx.goals))
    if ctx.scope.strip():
        parts.append("Область системы:\n" + ctx.scope.strip())
    if ctx.out_of_scope.strip():
        parts.append("Не входит в область:\n" + ctx.out_of_scope.strip())
    if ctx.glossary:
        parts.append("Глоссарий:\n" + "\n".join(f"- {k}: {v}" for k, v in ctx.glossary.items()))
    if ctx.constraints:
        parts.append("Ограничения:\n" + "\n".join(f"- {c}" for c in ctx.constraints))
    if ctx.assumptions:
        parts.append("Допущения:\n" + "\n".join(f"- {a}" for a in ctx.assumptions))
    if ctx.extra_context:
        parts.append("Дополнительный контекст от пользователя:\n" + ctx.extra_context)
    text = "\n\n".join(parts)
    return text[:limit]
