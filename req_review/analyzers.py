"""Analyzer 2 (качество требований), Analyzer 3 (связи), Analyzer 4 (системный анализ).

Каждый анализатор работает в двух режимах:
- с LLM — смысловой анализ, формальные находки идут модели как подсказки;
- без LLM (rules-only) — эвристики, честно помеченные как требующие проверки.
"""
from __future__ import annotations

import re
from itertools import combinations

from .criteria import REQUIREMENT_CRITERIA
from .llm import BaseLLM, LLMError
from .models import CriterionScore, DocumentContext, Finding, Requirement, RequirementAssessment
from . import prompts

STOP = {"систем", "должен", "должна", "должно", "должны", "котор", "также", "время", "может", "этого",
        "через", "после", "перед", "более", "менее", "чтобы", "shall", "must", "system", "which", "should"}


STOP5 = {w[:5] for w in STOP}


def _log(verbose, msg):
    if verbose:
        print(msg)


# ============================================================ Analyzer 2
def analyze_quality(reqs: list[Requirement], rule_findings: dict[str, list[Finding]], context: str,
                    llm: BaseLLM | None, batch_size: int = 8, verbose=False) -> list[RequirementAssessment]:
    assessments = {r.req_id: RequirementAssessment(requirement=r) for r in reqs}

    if llm is None:
        for r in reqs:
            a = assessments[r.req_id]
            a.scores = _heuristic_scores(r, rule_findings.get(r.req_id, []))
            a.findings = list(rule_findings.get(r.req_id, []))
        return list(assessments.values())

    for i in range(0, len(reqs), batch_size):
        batch = reqs[i:i + batch_size]
        _log(verbose, f"  Analyzer 2: требования {i + 1}–{i + len(batch)} из {len(reqs)}")
        parts = []
        for r in batch:
            hints = rule_findings.get(r.req_id, [])
            hint_txt = "\n".join(f"    {n}. [{h.defect_type}] {h.explanation} (цитата: «{h.evidence}»)"
                                 for n, h in enumerate(hints, 1)) or "    нет"
            parts.append(f"### {r.req_id} (раздел: {r.section or '—'}, тип: {r.kind})\n{r.text}\n  rule_hints:\n{hint_txt}")
        system, user = prompts.quality_prompt(context, "\n\n".join(parts))
        try:
            data = llm.ask_json(system, user)
        except LLMError as e:
            print(f"  ! Analyzer 2: ошибка LLM ({e}); для этой пачки используются только правила")
            data = {"assessments": []}

        got = {str(x.get("req_id", "")).strip(): x for x in data.get("assessments", []) if isinstance(x, dict)}
        for r in batch:
            a = assessments[r.req_id]
            hints = list(rule_findings.get(r.req_id, []))
            item = got.get(r.req_id)
            if not item:
                a.scores = _heuristic_scores(r, hints)
                a.findings = hints
                continue
            a.scores = _parse_scores(item.get("scores", {}))
            rejected = {}
            for rj in item.get("rejected_hints", []) or []:
                try:
                    rejected[int(rj.get("hint"))] = rj.get("reason", "")
                except (TypeError, ValueError):
                    pass
            for n, h in enumerate(hints, 1):
                if n in rejected:
                    h.status = "rejected"
                    h.reviewer_note = f"Отклонено LLM: {rejected[n]}"
                a.findings.append(h)
            for f in item.get("findings", []) or []:
                fo = _finding_from_dict(f, [r.req_id], "requirement", "quality", r.location)
                if fo:
                    a.findings.append(fo)
    return list(assessments.values())


def _parse_scores(raw: dict) -> list[CriterionScore]:
    out = []
    for key in REQUIREMENT_CRITERIA:
        v = raw.get(key) if isinstance(raw, dict) else None
        if isinstance(v, dict):
            s, why = v.get("score"), v.get("rationale", "")
        else:
            s, why = v, ""
        try:
            s = None if s in (None, "N/A", "n/a", "null", "") else max(0, min(2, int(s)))
        except (TypeError, ValueError):
            s = None
        out.append(CriterionScore(key, s, str(why)))
    return out


def _heuristic_scores(r: Requirement, findings: list[Finding]) -> list[CriterionScore]:
    """Без LLM: 2 по умолчанию для проверяемых правилами критериев, N/A для смысловых."""
    semantic = {"necessity", "internal_consistency", "correctness"}
    scores = []
    for key in REQUIREMENT_CRITERIA:
        if key in semantic:
            scores.append(CriterionScore(key, None, "Не оценивается без LLM (смысловой критерий)."))
            continue
        if key == "traceability":
            if r.id_generated:
                scores.append(CriterionScore(key, 0, "Нет ID в документе."))
            elif r.parent_id or r.references or r.source:
                scores.append(CriterionScore(key, 2, "Есть ID и ссылки/родитель."))
            else:
                scores.append(CriterionScore(key, 1, "Есть ID, связь с целью/источником не указана."))
            continue
        scores.append(CriterionScore(key, 2, "Формальные правила дефектов не нашли."))
    return scores


def _finding_from_dict(f: dict, default_ids: list[str], level: str, analyzer: str, location: str = "") -> Finding | None:
    if not isinstance(f, dict):
        return None
    ids = f.get("req_ids") or default_ids
    if isinstance(ids, str):
        ids = [x.strip() for x in re.split(r"[,;\s]+", ids) if x.strip()]
    try:
        conf = float(f.get("confidence", 0.7))
    except (TypeError, ValueError):
        conf = 0.7
    return Finding(
        req_ids=[str(x) for x in ids],
        criterion=str(f.get("criterion", "")).strip(),
        defect_type=str(f.get("defect_type", "other")).strip(),
        severity=str(f.get("severity", "Minor")).strip().capitalize(),
        evidence=str(f.get("evidence", "")).strip(),
        explanation=str(f.get("explanation", "")).strip(),
        impact=str(f.get("impact", "")).strip(),
        recommendation=str(f.get("recommendation", "")).strip(),
        suggested_wording=str(f.get("suggested_wording", "") or "").strip(),
        question=str(f.get("question", "") or "").strip(),
        confidence=max(0.0, min(1.0, conf)),
        level=level, analyzer=analyzer,
        status="needs_clarification" if f.get("status") == "needs_clarification" else "confirmed",
        location=location,
    )


# ============================================================ Analyzer 3
def _tokens(text: str) -> set[str]:
    words = re.findall(r"[а-яёa-z]{4,}", text.lower())
    return {w[:5] for w in words if w[:5] not in STOP5}


def _numbers(text: str) -> set[str]:
    text = re.sub(r"(?<=\d)[\s\u00a0](?=\d{3}\b)", "", text)      # «1 000» → «1000»
    return set(re.findall(r"\d+(?:[.,]\d+)?", text))


def candidate_pairs(reqs: list[Requirement], max_pairs: int = 40) -> list[tuple[Requirement, Requirement, float, str]]:
    """Похожие пары: кандидаты в дубли (почти одинаковый текст) или противоречия (похоже, но числа разные)."""
    # строки таблиц (критерии приёмки, параметры API) похожи по форме, но это не дубли и не противоречия
    reqs = [r for r in reqs if not r.kind.startswith(("параметр API", "критерий приёмки"))]
    toks = {r.req_id: _tokens(r.text) for r in reqs}
    out = []
    for a, b in combinations(reqs, 2):
        ta, tb = toks[a.req_id], toks[b.req_id]
        if not ta or not tb:
            continue
        j = len(ta & tb) / len(ta | tb)
        na, nb = _numbers(a.text), _numbers(b.text)
        if j >= 0.7:
            out.append((a, b, j, "duplicate"))
        elif j >= 0.33 and na and nb and na != nb:
            out.append((a, b, j, "contradiction"))
    out.sort(key=lambda x: -x[2])
    return out[:max_pairs]


def analyze_relations(reqs: list[Requirement], context: str, llm: BaseLLM | None,
                      chunk_size: int = 60, verbose=False) -> list[Finding]:
    pairs = candidate_pairs(reqs)

    if llm is None:
        out = []
        for a, b, j, kind in pairs:
            if kind == "duplicate":
                out.append(Finding(
                    req_ids=[a.req_id, b.req_id], criterion="no_duplication", defect_type="duplicate",
                    severity="Minor", evidence=f"{a.text[:150]} / {b.text[:150]}",
                    explanation=f"Формулировки почти совпадают (сходство {j:.0%}) — вероятно, одно поведение описано дважды.",
                    recommendation="Объединить требования или явно разграничить их.",
                    confidence=round(0.4 + j / 2, 2), level="set", analyzer="rules",
                    status="needs_clarification", location=a.location))
            else:
                out.append(Finding(
                    req_ids=[a.req_id, b.req_id], criterion="consistency", defect_type="contradiction",
                    severity="Major", evidence=f"{a.text[:150]} / {b.text[:150]}",
                    explanation=f"Требования описывают похожий предмет (сходство {j:.0%}), но задают разные значения "
                                f"({', '.join(sorted(_numbers(a.text)))} vs {', '.join(sorted(_numbers(b.text)))}). "
                                f"Возможное противоречие, если они относятся к одной роли/условию.",
                    impact="Разработчик не сможет однозначно выбрать поведение.",
                    recommendation="Проверить, относятся ли требования к одному случаю; если да — оставить одно значение.",
                    confidence=0.5, level="set", analyzer="rules",
                    status="needs_clarification", location=a.location))
        return out

    chunks = [reqs[i:i + chunk_size] for i in range(0, len(reqs), chunk_size)]
    groups: list[list[Requirement]] = []
    if len(chunks) == 1:
        groups = chunks
    else:
        for i, j in combinations(range(len(chunks)), 2):
            groups.append(chunks[i] + chunks[j])
        groups = groups[:15]

    findings: list[Finding] = []
    for g_i, group in enumerate(groups, 1):
        _log(verbose, f"  Analyzer 3: группа {g_i}/{len(groups)} ({len(group)} требований)")
        ids = {r.req_id for r in group}
        reqs_text = "\n".join(f"- {r.req_id} [{r.section or '—'}]: {r.text}" for r in group)
        cand = "\n".join(f"- {a.req_id} ↔ {b.req_id}: сходство {j:.0%}, возможно {kind}"
                         for a, b, j, kind in pairs if a.req_id in ids and b.req_id in ids)
        system, user = prompts.relations_prompt(context, reqs_text, cand)
        try:
            data = llm.ask_json(system, user)
        except LLMError as e:
            print(f"  ! Analyzer 3: ошибка LLM ({e})")
            continue
        for f in data.get("findings", []) or []:
            fo = _finding_from_dict(f, [], "set", "relations")
            if fo and fo.req_ids:
                loc = next((r.location for r in group if r.req_id == fo.req_ids[0]), "")
                fo.location = loc
                findings.append(fo)
    return findings


# ============================================================ Analyzer 4
ERROR_RE = re.compile(r"ошибк|исключ|недоступ|сбо[йея]|отказ|невалид|некоррект|таймаут|timeout|error|failure|fallback", re.I)


def document_stats(reqs: list[Requirement], ctx: DocumentContext) -> dict:
    kinds: dict[str, int] = {}
    for r in reqs:
        kinds[r.kind] = kinds.get(r.kind, 0) + 1
    return {
        "requirements_total": len(reqs),
        "by_kind": kinds,
        "error_handling_reqs": sum(1 for r in reqs if ERROR_RE.search(r.text)),
        "has_goals": bool(ctx.goals),
        "has_scope": bool(ctx.scope.strip() or ctx.extra_context),
        "has_glossary": bool(ctx.glossary),
        "has_constraints": bool(ctx.constraints),
        "has_assumptions": bool(ctx.assumptions),
        "generated_ids": sum(1 for r in reqs if r.id_generated),
    }


def _known_block(findings: list[Finding], limit: int = 40) -> str:
    rows = [f"- [{f.defect_type}] {f.explanation[:140]}" for f in findings if f.status != "rejected"][:limit]
    return "\n".join(rows)


def normalize_assessment(raw: dict) -> dict:
    """Модель иногда ставит баллы по своей шкале (0–10, 0–100). Приводим к 0–2 и выкидываем мусор."""
    from .criteria import DOCUMENT_CRITERIA
    out = {}
    vals = []
    for k, v in (raw or {}).items():
        v = v if isinstance(v, dict) else {"score": v, "rationale": ""}
        try:
            vals.append(float(v.get("score")))
        except (TypeError, ValueError):
            pass
    top = max(vals) if vals else 2
    scale = 2 if top <= 2 else (5 if top <= 5 else (10 if top <= 10 else 100))
    for k, v in (raw or {}).items():
        if k not in DOCUMENT_CRITERIA:
            continue
        v = v if isinstance(v, dict) else {"score": v, "rationale": ""}
        try:
            sc = int(round(float(v.get("score")) / scale * 2))
            sc = max(0, min(2, sc))
        except (TypeError, ValueError):
            sc = None
        out[k] = {"score": sc, "rationale": str(v.get("rationale", ""))}
    return out


def analyze_system(reqs: list[Requirement], ctx: DocumentContext, context: str, llm: BaseLLM | None,
                   rule_findings_all: list[Finding], verbose=False, blocks=None,
                   known: list[Finding] | None = None) -> tuple[list[Finding], dict, str]:
    stats = document_stats(reqs, ctx)

    if llm is None:
        return _heuristic_system(reqs, stats, rule_findings_all)

    _log(verbose, "  Analyzer 4: документ целиком")
    reqs_text = "\n".join(f"- {r.req_id} ({r.kind}): {r.text[:200]}" for r in reqs)[:25000]
    stats_txt = "\n".join(f"- {k}: {v}" for k, v in stats.items())
    outline = "\n".join(("  " * max(0, b.level - 1)) + b.text for b in (blocks or []) if b.is_heading)
    system, user = prompts.system_prompt(context, reqs_text, stats_txt, outline, _known_block(known or []))
    try:
        data = llm.ask_json(system, user)
    except LLMError as e:
        print(f"  ! Analyzer 4: ошибка LLM ({e}); используется эвристика")
        return _heuristic_system(reqs, stats, rule_findings_all)

    findings = []
    for f in data.get("findings", []) or []:
        fo = _finding_from_dict(f, [], "document", "system")
        if fo:
            fo.criterion = fo.criterion or "document"
            findings.append(fo)
    return findings, normalize_assessment(data.get("document_assessment", {})), str(data.get("summary", "") or "")


def analyze_crosscheck(blocks, reqs: list[Requirement], context: str, llm: BaseLLM | None,
                       known: list[Finding] | None = None, verbose=False) -> list[Finding]:
    """Сверка разделов между собой: критерии приёмки ↔ ФТ, API ↔ ФТ, коды ответов, типы и единицы полей."""
    if llm is None:
        return []
    _log(verbose, "  Analyzer 5: сверка разделов (КП ↔ ФТ ↔ API ↔ данные)")
    doc = "\n".join(f"[{b.location}] {'#' * b.level + ' ' if b.is_heading else ''}{b.text}" for b in blocks)[:60000]
    reqs_text = "\n".join(f"- {r.req_id} [{r.location}]: {r.text[:160]}" for r in reqs)[:15000]
    system, user = prompts.crosscheck_prompt(context, doc, reqs_text, _known_block(known or []))
    try:
        data = llm.ask_json(system, user)
    except LLMError as e:
        print(f"  ! Analyzer 5: ошибка LLM ({e})")
        return []
    out = []
    for f in data.get("findings", []) or []:
        fo = _finding_from_dict(f, [], "set", "crosscheck")
        if fo:
            fo.location = str(f.get("location", "") or "")
            out.append(fo)
    return out


def _heuristic_system(reqs, stats, rule_findings_all) -> tuple[list[Finding], dict, str]:
    out = []

    def add(defect, sev, evidence, expl, rec, conf=0.5, status="needs_clarification"):
        out.append(Finding(req_ids=[], criterion="document", defect_type=defect, severity=sev, evidence=evidence,
                           explanation=expl, recommendation=rec, confidence=conf, level="document",
                           analyzer="rules", status=status))

    if not stats["has_goals"] and not stats["has_scope"]:
        add("scope_issue", "Major", "отсутствует в документе: цели и границы системы",
            "Не найдены разделы с целями и областью системы. Без них нельзя оценить полноту требований.",
            "Добавить раздел «Цели» и «Границы системы (входит / не входит)» или передать их через --context.", 0.7, "confirmed")
    if stats["error_handling_reqs"] == 0 and len(reqs) >= 5:
        add("missing_scenario", "Major", "отсутствует в документе: обработка ошибок",
            "Ни одно требование не описывает поведение при ошибках, отказах или некорректных данных.",
            "Описать реакцию системы на ключевые ошибочные и исключительные ситуации.", 0.6)
    if not stats["by_kind"].get("non-functional"):
        add("missing_nfr", "Observation", "отсутствует в документе: нефункциональные требования",
            "Не найдено нефункциональных требований (производительность, безопасность, доступность). "
            "Это дефект, только если они нужны для данного проекта.",
            "Проверить, нужны ли НФТ для проекта, и при необходимости добавить их.", 0.45)
    if not stats["has_constraints"] and not stats["has_assumptions"]:
        add("missing_constraints", "Observation", "отсутствует в документе: ограничения и допущения",
            "Не найден раздел ограничений и допущений.", "Описать ограничения и допущения проекта.", 0.5)
    design = {f.req_ids[0] for f in rule_findings_all if f.defect_type == "design_decision"}
    if reqs and len(design) / len(reqs) > 0.3:
        add("excessive_detail", "Minor", ", ".join(sorted(design)[:10]),
            f"В {len(design)} из {len(reqs)} требований упомянуты конкретные технологии — документ уходит в реализацию.",
            "Вынести технические решения в архитектурный документ или раздел ограничений.", 0.55)
    summary = ("Оценка выполнена только формальными правилами, без смыслового анализа (LLM). "
               "Полнота и согласованность документа оценены эвристически.")
    return out, {}, summary
