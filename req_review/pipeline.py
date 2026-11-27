"""Оркестрация: Parser → Extractor → Analyzer 1–4 → Reviewer → Scoring → результат для отчёта."""
from __future__ import annotations

import hashlib
import subprocess
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from . import __version__

from . import analyzers, rules, rules_doc
from .criteria import REQUIREMENT_CRITERIA
from .extractor import context_prompt_block, extract_context, extract_requirements
from .llm import BaseLLM
from .parser import full_text, parse_document
from .reviewer import review
from .scoring import document_verdict, finalize, priorities, readiness

ROOT = Path(__file__).resolve().parent.parent


def agent_version() -> str:
    """Версия агента + коммит git (если папка — git-репозиторий)."""
    v = f"v{__version__}"
    try:
        commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True,
                                text=True, timeout=5).stdout.strip()
        if commit:
            dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=no"],
                                   capture_output=True, text=True, timeout=5).stdout.strip()
            tag = subprocess.run(["git", "-C", str(ROOT), "describe", "--tags", "--exact-match"],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
            v += f", коммит {commit}" + (f", тег {tag}" if tag else "") + (" (+ незакоммиченные изменения)" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        pass
    return v


def precheck(path: str | Path) -> int:
    """Быстрая проверка до запросов к ИИ: файл читается и в нём есть требования. Возвращает их число."""
    from .parser import InputError, looks_like_pip_requirements
    path = Path(path)
    blocks = parse_document(path)
    reqs = extract_requirements(blocks)
    if not reqs:
        text = full_text(blocks)
        if looks_like_pip_requirements(text):
            raise InputError(f"«{path.name}» — это файл зависимостей Python (список библиотек для pip), "
                             "а не документ с требованиями.\nВыберите документ с требованиями к системе (ТЗ, SRS, BRD).")
        raise InputError(f"В «{path.name}» не найдено ни одного требования: нет пунктов с номерами "
                         "(«ФТ-1», «REQ-001») и предложений со словами «должен», «должна», «необходимо», «shall».\n"
                         "Проверьте, что выбран нужный документ.")
    return len(reqs)


def run_review(path: str | Path, llm: BaseLLM | None = None, extra_context: str = "",
               batch_size: int = 8, verify: bool = True, verbose: bool = True) -> dict:
    path = Path(path)
    log = print if verbose else (lambda *a, **k: None)
    t0 = time.time()
    started = datetime.now()

    log(f"[1/6] Разбор документа: {path.name}")
    blocks = parse_document(path)
    doc_text = full_text(blocks)

    log("[2/6] Извлечение требований и контекста")
    reqs = extract_requirements(blocks)
    ctx = extract_context(blocks, extra_context)
    if not ctx.title:
        ctx.title = path.stem
    context = context_prompt_block(ctx)
    log(f"      требований: {len(reqs)}; цели: {len(ctx.goals)}; глоссарий: {len(ctx.glossary)} терминов")
    if not reqs:
        from .parser import InputError, looks_like_pip_requirements
        if looks_like_pip_requirements(doc_text):
            raise InputError(f"«{path.name}» — это файл зависимостей Python (список библиотек для pip), "
                             "а не документ с требованиями.\nВыберите документ с требованиями к системе (ТЗ, SRS, BRD).")
        raise InputError(f"В «{path.name}» не найдено ни одного требования: нет пунктов с номерами "
                         "(«ФТ-1», «REQ-001») и предложений со словами «должен», «должна», «необходимо», «shall».\n"
                         "Проверьте, что выбран нужный документ. Проверка остановлена, запросы к ИИ не отправлялись.")

    log("[3/6] Analyzer 1: лингвистические правила")
    rule_by_req = {r.req_id: rules.analyze_requirement(r, ctx) for r in reqs}
    for f in rules.analyze_scope(reqs, ctx):
        rule_by_req[f.req_ids[0]].append(f)
    rule_all = [f for fs in rule_by_req.values() for f in fs]
    id_findings = rules.analyze_ids(reqs) + rules_doc.analyze_document(blocks, reqs, ctx)
    log(f"      кандидатов в дефекты: {len(rule_all) + len(id_findings)}")

    requested_model = llm.model if llm else ""
    mode = f"LLM: {llm.name} / {llm.model}" if llm else "только формальные правила (без LLM)"
    log(f"[4/6] Analyzer 2–5 ({mode})")
    assessments = analyzers.analyze_quality(reqs, rule_by_req, context, llm, batch_size, verbose)
    rel_findings = analyzers.analyze_relations(reqs, context, llm, verbose=verbose)
    known = id_findings + rule_all
    cross_findings = analyzers.analyze_crosscheck(blocks, reqs, context, llm, known, verbose)
    sys_findings, doc_assessment, summary = analyzers.analyze_system(
        reqs, ctx, context, llm, rule_all, verbose, blocks, known + cross_findings)

    all_findings = [f for a in assessments for f in a.findings] + id_findings + rel_findings + \
        cross_findings + sys_findings

    log("[5/6] Quality & Consistency Reviewer")
    reviewed = review(all_findings, reqs, doc_text, llm, verify=verify, verbose=verbose,
                      blocks=blocks, context=context)

    log("[6/6] Оценки и заключение")
    finalize(assessments, reviewed)
    verdict = document_verdict(assessments, reviewed, doc_assessment)

    if llm and llm.used:
        used = ", ".join(f"{m} ({n} отв.)" for m, n in sorted(llm.used.items(), key=lambda x: -x[1]))
        model_line = used + ("" if set(llm.used) == {requested_model} else f"; запрошена {requested_model}")
    elif llm:
        model_line = f"{requested_model} (модель не ответила — анализ выполнен правилами)"
    else:
        model_line = "не использовалась (режим «только правила»)"

    findings = [f.to_dict() for f in reviewed]
    questions, seen_q = [], set()
    for f in findings:
        if f["status"] == "rejected" or f["severity"] == "Observation":
            continue
        q = f.get("question") or (f["recommendation"] if f["status"] == "needs_clarification" else "")
        key = q.lower()[:80]
        if q and key not in seen_q:
            seen_q.add(key)
            questions.append({"question": q, "finding_id": f["finding_id"], "req_ids": f["req_ids"],
                              "location": f["location"], "severity": f["severity"]})
    by_id = {a.requirement.req_id: a for a in assessments}
    return {
        "meta": {
            "document": path.name,
            "title": ctx.title,
            "version": ctx.version,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "reviewed_at": started.strftime("%Y-%m-%d %H:%M"),
            "duration_sec": round(time.time() - t0),
            "provider": llm.name if llm else "none",
            "model": model_line,
            "mode": "формальные правила + LLM" if llm else "только формальные правила",
            "agent_version": agent_version(),
            "llm_calls": llm.calls if llm else 0,
        },
        "context": asdict(ctx),
        "verdict": verdict,
        "readiness": readiness(verdict, findings),
        "priorities": priorities(findings, by_id),
        "questions": questions,
        "summary": summary,
        "document_assessment": doc_assessment,
        "criteria": {k: v["name"] for k, v in REQUIREMENT_CRITERIA.items()},
        "assessments": [
            {
                "req_id": a.requirement.req_id,
                "doc_id": a.requirement.doc_id,
                "id_generated": a.requirement.id_generated,
                "text": a.requirement.text,
                "section": a.requirement.section,
                "kind": a.requirement.kind,
                "location": a.requirement.location,
                "quality": a.quality,
                "status": a.status,
                "defects": sum(1 for f in a.findings if f.status == "confirmed" and f.severity != "Observation"),
                "scores": [asdict(s) for s in a.scores],
                "finding_ids": [f.finding_id for f in a.findings],
            }
            for a in assessments
        ],
        "findings": findings,
    }
