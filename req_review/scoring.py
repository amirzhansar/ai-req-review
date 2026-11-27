"""Оценки: Q = Σsᵢ / (2·n) × 100, статусы требований и итоговое заключение по документу.

Балл вспомогательный: подтверждённый Critical делает требование «Не соответствует»
даже при высоком балле по остальным критериям.
"""
from __future__ import annotations

from .criteria import REQUIREMENT_CRITERIA
from .models import Finding, RequirementAssessment

STATUS_OK = "Соответствует"
STATUS_PARTIAL = "Частично соответствует"
STATUS_REWORK = "Требует доработки"
STATUS_FAIL = "Не соответствует"


def quality_index(scores) -> float | None:
    vals = [s.score for s in scores if s.score is not None]
    if not vals:
        return None
    return round(sum(vals) / (2 * len(vals)) * 100, 1)


def apply_findings_to_scores(a: RequirementAssessment, findings: list[Finding]):
    """Подтверждённый дефект по критерию ограничивает оценку этого критерия
    (чтобы оценка и реестр замечаний не противоречили друг другу)."""
    for f in findings:
        if f.status != "confirmed":
            continue
        if f.level != "requirement":
            # противоречие между разделами делает затронутое требование некорректным (ISO 29148 §5.2.5 h)
            if f.defect_type in ("contradiction", "terminology") and f.severity in ("Critical", "Major"):
                for s in a.scores:
                    if s.criterion == "correctness" and (s.score is None or s.score > 0):
                        s.score = 0
                        s.rationale = (s.rationale + " " if s.rationale else "") + f"[противоречие {f.finding_id}]"
            continue
        if f.criterion not in REQUIREMENT_CRITERIA:
            continue
        cap = {"Critical": 0, "Major": 0, "Minor": 1}.get(f.severity)
        if cap is None:
            continue
        for s in a.scores:
            if s.criterion == f.criterion:
                if s.score is None or s.score > cap:
                    s.score = cap
                    s.rationale = (s.rationale + " " if s.rationale else "") + f"[скорректировано по {f.finding_id}]"


def requirement_status(quality: float | None, findings: list[Finding]) -> str:
    active = [f for f in findings if f.status == "confirmed"]
    sev = {f.severity for f in active}
    if "Critical" in sev:
        return STATUS_FAIL
    q = quality if quality is not None else 100.0
    if q < 50:
        return STATUS_FAIL
    if "Major" in sev or q < 70:
        return STATUS_REWORK
    if "Minor" in sev or q < 85 or any(f.status == "needs_clarification" and f.severity != "Observation" for f in findings):
        return STATUS_PARTIAL
    return STATUS_OK


def finalize(assessments: list[RequirementAssessment], all_findings: list[Finding]):
    by_req: dict[str, list[Finding]] = {}
    for f in all_findings:
        if f.status == "rejected":
            continue
        for rid in f.req_ids:
            by_req.setdefault(rid, []).append(f)
    for a in assessments:
        fs = by_req.get(a.requirement.req_id, [])
        a.findings = fs
        apply_findings_to_scores(a, fs)
        a.quality = quality_index(a.scores)
        a.status = requirement_status(a.quality, fs)


def set_index(findings: list[Finding], doc_assessment: dict | None) -> float:
    """Качество набора 0–100: по оценкам ISO 29148 §5.2.6 от LLM, иначе — по замечаниям к набору."""
    vals = [v.get("score") for v in (doc_assessment or {}).values() if isinstance(v, dict) and v.get("score") is not None]
    if vals:
        return round(sum(vals) / (2 * len(vals)) * 100, 1)
    pen = {"Critical": 15, "Major": 6, "Minor": 2, "Observation": 0}
    conf = [f for f in findings if f.status == "confirmed" and f.level in ("set", "document")]
    return float(max(0, 100 - sum(pen.get(f.severity, 0) for f in conf)))


def document_verdict(assessments: list[RequirementAssessment], findings: list[Finding],
                     doc_assessment: dict | None = None) -> dict:
    qs = [a.quality for a in assessments if a.quality is not None]
    req_index = round(sum(qs) / len(qs), 1) if qs else None
    s_index = set_index(findings, doc_assessment)
    # документ хорош, только если хороши и отдельные требования, и набор в целом
    index = round((req_index + s_index) / 2, 1) if req_index is not None else s_index
    active = [f for f in findings if f.status != "rejected"]
    confirmed = [f for f in active if f.status == "confirmed"]
    by_sev = {s: sum(1 for f in active if f.severity == s) for s in ("Critical", "Major", "Minor", "Observation")}
    conf_sev = {s: sum(1 for f in confirmed if f.severity == s) for s in ("Critical", "Major")}
    statuses: dict[str, int] = {}
    for a in assessments:
        statuses[a.status] = statuses.get(a.status, 0) + 1

    # Решение по документу — формулировки как в отчёте об инспекции (K. Wiegers, NASA SWEHB 5.3.3)
    if not assessments:
        verdict, level = "Ревью не выполнено: требования не извлечены — проверьте формат документа", "fail"
    elif conf_sev["Critical"] or conf_sev["Major"] >= 5 or (index is not None and index < 60):
        verdict, level = "Не принят: доработать и провести повторное ревью", "fail"
    elif conf_sev["Major"] or (index is not None and index < 85):
        verdict, level = "Принят условно: после исправления существенных замечаний и проверки исправлений", "warn"
    else:
        verdict, level = "Принят: можно передавать в разработку", "ok"

    return {
        "quality_index": index,
        "requirements_index": req_index,
        "set_index": s_index,
        "requirements_total": len(assessments),
        "findings_total": len(active),
        "findings_confirmed": len(confirmed),
        "findings_need_clarification": sum(1 for f in active if f.status == "needs_clarification"),
        "findings_rejected": sum(1 for f in findings if f.status == "rejected"),
        "by_severity": by_sev,
        "by_status": statuses,
        "verdict": verdict,
        "verdict_level": level,
    }


CATEGORY_PRIORITY = {"Противоречивые": 0, "Неполные": 1, "Непроверяемые": 2, "Прочие": 3}


def plural(n: int, one: str, few: str, many: str) -> str:
    n10, n100 = n % 10, n % 100
    w = one if n10 == 1 and n100 != 11 else few if 2 <= n10 <= 4 and not 12 <= n100 <= 14 else many
    return f"{n} {w}"


def priorities(findings: list[dict], by_id: dict, limit: int = 10) -> list[dict]:
    """Что исправить в первую очередь: подтверждённые Critical → Major, внутри — противоречия,
    затем пропуски, затем непроверяемость; при равенстве — то, что затрагивает больше требований."""
    from .criteria import SEVERITY_ORDER, summary_category
    active = [f for f in findings if f["status"] == "confirmed" and f["severity"] in ("Critical", "Major")]
    active.sort(key=lambda f: (SEVERITY_ORDER.index(f["severity"]),
                               CATEGORY_PRIORITY[summary_category(f["defect_type"])],
                               -len(f["req_ids"]), -f["confidence"]))
    out = []
    for f in active[:limit]:
        out.append({"finding_id": f["finding_id"], "severity": f["severity"],
                    "category": summary_category(f["defect_type"]), "req_ids": f["req_ids"],
                    "location": f["location"], "problem": f["explanation"],
                    "action": f["recommendation"] or "Уточнить формулировку с заказчиком."})
    return out


def readiness(verdict: dict, findings: list[dict]) -> dict:
    """Можно ли начинать разработку и тестирование (§6 ТЗ «Итог»)."""
    from .criteria import summary_category
    conf = [f for f in findings if f["status"] == "confirmed"]
    crit = [f for f in conf if f["severity"] == "Critical"]
    major = [f for f in conf if f["severity"] == "Major"]
    contra = [f for f in conf if f["severity"] in ("Critical", "Major") and summary_category(f["defect_type"]) == "Противоречивые"]
    unver = [f for f in conf if f["severity"] in ("Critical", "Major") and summary_category(f["defect_type"]) == "Непроверяемые"]
    ac_broken = [f for f in contra if any(str(i).startswith("КП-") for i in f["req_ids"])]

    if crit:
        dev = ("Нет", f"{plural(len(crit), 'критический дефект', 'критических дефекта', 'критических дефектов')}: "
                      f"реализация по документу приведёт к неоднозначному или ошибочному поведению.")
    elif major:
        dev = ("Условно", f"Можно начинать только части без замечаний; "
                          f"{plural(len(major), 'существенное замечание', 'существенных замечания', 'существенных замечаний')} "
                          f"нужно закрыть до реализации затронутых функций.")
    else:
        dev = ("Да", "Блокирующих дефектов не найдено.")

    if ac_broken or len(contra) + len(unver) >= 3 or crit:
        test = ("Нет", "Ожидаемые результаты нельзя вывести однозначно: "
                + (f"критерии приёмки противоречат требованиям ({', '.join(f['finding_id'] for f in ac_broken)}); " if ac_broken else "")
                + f"противоречивых — {len(contra)}, непроверяемых — {len(unver)}.")
    elif contra or unver:
        test = ("Условно", f"Проектировать тесты можно для требований без замечаний; противоречивых — {len(contra)}, непроверяемых — {len(unver)}.")
    else:
        test = ("Да", "Требования проверяемы, противоречий не найдено.")
    return {"development": {"answer": dev[0], "reason": dev[1]}, "testing": {"answer": test[0], "reason": test[1]}}
