"""Quality & Consistency Reviewer — контроль выводов предыдущих анализаторов.

Детерминированно:
  • нормализует поля (критичность, тип дефекта, критерий);
  • отклоняет замечания со ссылкой на несуществующие требования;
  • проверяет, что цитата (evidence) действительно есть в документе;
  • убирает придуманные числа из предложенных формулировок (их нельзя выдумывать);
  • объединяет дубли (правила + LLM нашли одно и то же);
  • сомнительное переводит в статус «Требует уточнения».
Опционально — второй проход LLM, который проверяет каждое замечание по тексту.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .criteria import DEFECT_TYPES, REQUIREMENT_CRITERIA, SET_CRITERIA, SEVERITY_ORDER, finding_standard
from .llm import BaseLLM, LLMError
from .models import Finding, Requirement
from . import prompts

SEV_ALIASES = {"critical": "Critical", "критический": "Critical", "major": "Major", "существенный": "Major",
               "minor": "Minor", "незначительный": "Minor", "observation": "Observation",
               "наблюдение": "Observation", "info": "Observation", "рекомендация": "Observation"}


def _norm(s: str) -> str:
    s = s.lower().replace("ё", "е")
    s = re.sub(r"[«»\"'“”„…]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


CRITICAL_ALLOWED = {"contradiction", "internal_contradiction", "infeasible"}


def _evidence_parts(evidence: str) -> list[str]:
    ev = re.sub(r"\([^)]{0,80}\)", " ", evidence)                 # пометки модели «(AUTO-002)», «(всего 14 строк)»
    ev = re.sub(r"\b(AUTO|API)-[\wа-я-]+\s*:?", " ", ev, flags=re.I)
    parts = re.split(r"\s/\s|…|\.\.\.|\s+vs\.?\s+|\s+против\s+|;\s", ev)
    return [p.strip(" «»\"'.,") for p in parts if len(_norm(p)) >= 4]


def evidence_found(evidence: str, haystack: str) -> bool:
    """Цитата считается найденной, если каждая её часть (через ' / ', '…', ' vs ') есть в тексте
    дословно или почти дословно (опечатки, другие кавычки, служебные пометки модели)."""
    if not evidence or evidence.lower().startswith(("отсутствует", "нет в документе", "absent", "missing")):
        return True
    hay = _norm(haystack)
    parts = _evidence_parts(evidence)
    if not parts:
        return True
    for p in parts:
        np_ = _norm(p)
        if np_ in hay:
            continue
        m = SequenceMatcher(None, hay, np_, autojunk=False).find_longest_match(0, len(hay), 0, len(np_))
        if m.size >= max(12, int(len(np_) * 0.75)):
            continue
        words = [w for w in re.findall(r"\w{4,}", np_)]
        if words and sum(1 for w in words if w in hay) / len(words) >= 0.85:
            continue
        return False
    return True


def locate(evidence: str, blocks) -> str:
    """Место в документе по цитате: первая часть цитаты, найденная в блоке."""
    if not blocks:
        return ""
    locs = []
    for part in _evidence_parts(evidence)[:3]:
        np_ = _norm(part)
        if len(np_) < 6:
            continue
        hit = next((b for b in blocks if np_ in _norm(b.text)), None)
        if hit is None:
            words = [w for w in re.findall(r"\w{5,}", np_)]
            if words:
                best = max(blocks, key=lambda b: sum(1 for w in words if w in _norm(b.text)))
                if sum(1 for w in words if w in _norm(best.text)) / len(words) >= 0.7:
                    hit = best
        if hit is not None and hit.location not in locs:
            locs.append(hit.location)
    if not locs:
        return ""
    head = next((b.heading for b in blocks if b.location == locs[0]), "")
    return ", ".join(locs) + (f" (раздел «{head}»)" if head else "")


def strip_invented_numbers(suggestion: str, source: str) -> tuple[str, bool]:
    if not suggestion:
        return suggestion, False
    src_nums = set(re.findall(r"\d+(?:[.,]\d+)?", source))
    changed = False

    def repl(m):
        nonlocal changed
        if m.group(0) in src_nums:
            return m.group(0)
        changed = True
        return "X"
    new = re.sub(r"(?<![A-Za-zА-Яа-я\-])\d+(?:[.,]\d+)?", repl, suggestion)
    if changed and "согласов" not in new:
        new += " (значения X согласовать с заказчиком)"
    return new, changed


def review(findings: list[Finding], reqs: list[Requirement], doc_text: str,
           llm: BaseLLM | None = None, verify: bool = True, verbose=False, blocks=None,
           context: str = "") -> list[Finding]:
    by_id = {r.req_id: r for r in reqs}
    kept: list[Finding] = []

    for f in findings:
        # --- нормализация
        f.severity = SEV_ALIASES.get(f.severity.lower(), f.severity)
        if f.severity not in SEVERITY_ORDER:
            f.severity = "Minor"
        if f.defect_type not in DEFECT_TYPES:
            f.reviewer_note = _append(f.reviewer_note, f"Неизвестный тип дефекта «{f.defect_type}» → «other».")
            f.defect_type = "other"
        if f.level == "requirement" and f.criterion not in REQUIREMENT_CRITERIA:
            f.criterion = DEFECT_TYPES[f.defect_type][2] or f.criterion
        if f.level == "set" and f.criterion not in SET_CRITERIA:
            f.criterion = {"contradiction": "consistency", "duplicate": "no_duplication", "terminology": "terminology",
                           "missing_dependency": "coverage", "missing_scenario": "no_gaps",
                           "decomposition_gap": "decomposition", "redundancy": "no_redundancy"}.get(f.defect_type, "consistency")
        if f.status == "rejected":
            kept.append(f)
            continue

        # --- ссылки на существующие требования
        unknown = [i for i in f.req_ids if i not in by_id]
        if unknown and f.level == "requirement":
            f.status = "rejected"
            f.reviewer_note = _append(f.reviewer_note, f"Требования {', '.join(unknown)} нет в документе.")
            kept.append(f)
            continue
        if unknown:                       # уровень набора/документа: выкидываем лишние ID, замечание оставляем
            known_ids = [i for i in f.req_ids if i in by_id]
            ev_ok = len(_norm(f.evidence)) >= 10 and evidence_found(f.evidence, doc_text)
            if known_ids or ev_ok or f.level == "document":
                f.reviewer_note = _append(f.reviewer_note, f"Убраны ссылки на несуществующие ID: {', '.join(unknown)}.")
                f.req_ids = known_ids
            else:
                f.status = "rejected"
                f.reviewer_note = _append(f.reviewer_note, f"Требования {', '.join(unknown)} нет в документе.")
                kept.append(f)
                continue

        # --- «нет ID» у отдельного требования — уже учтено одним замечанием по документу
        if f.defect_type == "no_traceability" and f.level == "requirement":
            f.status = "rejected"
            f.reviewer_note = _append(f.reviewer_note, "Учтено в общем замечании об отсутствии идентификаторов.")
            kept.append(f)
            continue

        # --- цитата должна быть в документе
        scope_text = "\n".join(by_id[i].text for i in f.req_ids if i in by_id) or doc_text
        if not evidence_found(f.evidence, scope_text) and not evidence_found(f.evidence, doc_text):
            f.status = "needs_clarification"
            f.confidence = round(f.confidence * 0.5, 2)
            f.reviewer_note = _append(f.reviewer_note, "Цитата не найдена в документе дословно.")

        # --- придуманные значения в рекомендации
        f.suggested_wording, changed = strip_invented_numbers(f.suggested_wording, scope_text)
        if changed:
            f.reviewer_note = _append(f.reviewer_note, "Числа в предложенной формулировке заменены на X — их нельзя придумывать.")

        # --- уверенность и критичность
        if f.confidence < 0.5 and f.status == "confirmed":
            f.status = "needs_clarification"
        if f.severity == "Critical" and f.confidence < 0.6:
            f.severity = "Major"
            f.reviewer_note = _append(f.reviewer_note, "Critical понижен до Major из-за низкой уверенности.")
        if f.severity == "Critical" and f.defect_type not in CRITICAL_ALLOWED:
            f.severity = "Major"
            f.reviewer_note = _append(f.reviewer_note, "Critical понижен до Major: это не противоречие и не "
                                                       "невыполнимость (калибровка критичности).")

        # --- место в документе: по цитате точнее, чем по требованию
        loc = locate(f.evidence, blocks)
        if loc and (not f.location or f.analyzer not in ("rules",)):
            f.location = loc
        elif not f.location and f.req_ids and f.req_ids[0] in by_id:
            f.location = by_id[f.req_ids[0]].location
        f.standard = finding_standard(f.level, f.criterion, f.defect_type)
        kept.append(f)

    kept = _dedupe(kept)

    if llm is not None and verify:
        _llm_verify([f for f in kept if f.status != "rejected"], by_id, llm, verbose, blocks or [], context)
        for f in kept:          # контролёр мог поднять критичность — потолок действует и после него
            if f.severity == "Critical" and f.defect_type not in CRITICAL_ALLOWED:
                f.severity = "Major"

    # нумерация: по критичности, затем по порядку требований
    order = {r.req_id: i for i, r in enumerate(reqs)}
    active = [f for f in kept if f.status != "rejected"]
    rejected = [f for f in kept if f.status == "rejected"]
    active.sort(key=lambda f: (SEVERITY_ORDER.index(f.severity),
                               min([order.get(i, 10 ** 6) for i in f.req_ids] or [10 ** 6])))
    for n, f in enumerate(active + rejected, 1):
        f.finding_id = f"FND-{n:03d}"
    return active + rejected


def _append(note: str, add: str) -> str:
    return f"{note} {add}".strip() if note else add


def _dedupe(findings: list[Finding]) -> list[Finding]:
    out: list[Finding] = []
    for f in findings:
        dup = None
        for g in out:
            if g.status == "rejected" or f.status == "rejected":
                continue
            if set(g.req_ids) != set(f.req_ids):
                continue
            if not f.req_ids and (g.defect_type != f.defect_type or (
                    g.location != f.location and
                    SequenceMatcher(None, _norm(g.evidence), _norm(f.evidence)).ratio() < 0.6)):
                continue      # разные пробелы документа не сливаем, даже если тип один
            # разные уровни сливаем только если речь об одних и тех же требованиях и одном типе дефекта
            if g.level != f.level and not (f.req_ids and g.defect_type == f.defect_type):
                continue
            same_kind = g.defect_type == f.defect_type or (
                g.criterion == f.criterion and _norm(g.evidence)[:40] and
                SequenceMatcher(None, _norm(g.evidence), _norm(f.evidence)).ratio() > 0.5)
            if same_kind:
                dup = g
                break
        if dup is None:
            out.append(f)
            continue
        # объединяем: оставляем более полное, повышаем уверенность при совпадении правил и LLM
        winner, loser = (dup, f) if len(dup.explanation) >= len(f.explanation) else (f, dup)
        if SEVERITY_ORDER.index(loser.severity) < SEVERITY_ORDER.index(winner.severity):
            winner.severity = loser.severity
        winner.suggested_wording = winner.suggested_wording or loser.suggested_wording
        winner.recommendation = winner.recommendation or loser.recommendation
        winner.impact = winner.impact or loser.impact
        if winner.analyzer != loser.analyzer:
            winner.analyzer = "+".join(sorted({*winner.analyzer.split("+"), *loser.analyzer.split("+")}))
            winner.confidence = round(min(0.95, max(winner.confidence, loser.confidence) + 0.1), 2)
        if "confirmed" in (winner.status, loser.status):
            winner.status = "confirmed" if min(winner.confidence, 1) >= 0.5 else winner.status
        if winner is f:
            out[out.index(dup)] = f
    return out


def _mentions(f: Finding, blocks, limit: int = 3) -> str:
    """Другие места документа, где встречается ключевое слово замечания — чтобы контролёр не
    объявил «неопределённым» термин, который описан в соседнем разделе."""
    words = sorted(set(re.findall(r"[а-яёa-z]{6,}", _norm(f.evidence))), key=len, reverse=True)[:2]
    if not words or not blocks:
        return ""
    out = []
    for w in words:
        stem = w[:6]
        for b in blocks:
            if stem in _norm(b.text) and b.text not in out:
                out.append(f"    [{b.location}] {b.text[:160]}")
            if len(out) >= limit:
                break
    return "\n".join(out)


def _llm_verify(findings: list[Finding], by_id: dict[str, Requirement], llm: BaseLLM, verbose,
                blocks=None, context: str = "", batch=15):
    for i in range(0, len(findings), batch):
        chunk = findings[i:i + batch]
        if verbose:
            print(f"  Reviewer: проверка замечаний {i + 1}–{i + len(chunk)} из {len(findings)}")
        items = []
        for n, f in enumerate(chunk, 1):
            texts = "\n".join(f"    {rid}: {by_id[rid].text}" for rid in f.req_ids if rid in by_id) or "    (уровень документа)"
            ment = _mentions(f, blocks)
            items.append(f"[{n}] {f.severity} · {f.defect_type} · {f.criterion}\n  Требования:\n{texts}\n"
                         f"  Цитата: «{f.evidence}»\n  Обоснование: {f.explanation}"
                         + (f"\n  Упоминания в документе:\n{ment}" if ment else ""))
        system, user = prompts.verify_prompt("\n\n".join(items), context)
        try:
            data = llm.ask_json(system, user)
        except LLMError as e:
            print(f"  ! Reviewer: ошибка LLM ({e}); проверка пропущена для этой пачки")
            continue
        for v in data.get("verdicts", []) or []:
            try:
                f = chunk[int(v.get("n")) - 1]
            except (TypeError, ValueError, IndexError):
                continue
            verdict = str(v.get("verdict", "keep")).lower()
            reason = str(v.get("reason", ""))
            if verdict == "reject":
                f.status = "rejected"
                f.reviewer_note = _append(f.reviewer_note, f"Контролёр: {reason}")
            elif verdict == "clarify":
                f.status = "needs_clarification"
                f.reviewer_note = _append(f.reviewer_note, f"Контролёр: {reason}")
            sev = SEV_ALIASES.get(str(v.get("severity", "")).lower())
            if sev and sev != f.severity:
                f.reviewer_note = _append(f.reviewer_note, f"Критичность {f.severity} → {sev}.")
                f.severity = sev
