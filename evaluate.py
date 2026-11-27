#!/usr/bin/env python3
"""Оценка качества агента: сравнивает JSON-отчёт с экспертной разметкой дефектов.

  python review.py samples/hackathon_requirements.md reports/h.json
  python evaluate.py reports/h.json samples/hackathon_requirements.expected.json

Считает:
  • recall — долю размеченных дефектов, которые агент нашёл;
  • ложные срабатывания на заведомо чистых требованиях (если они размечены);
  • сколько замечаний агента не соответствуют ни одному эталонному (кандидаты в шум или в новые находки —
    их стоит просмотреть вручную).

Формат эталона: {"defects": [{"name", "types": [...], "req_ids": [...], "keywords": [...]}], "clean": [...]}
Совпадение: тип из types (или из той же группы) И (пересечение req_ids ИЛИ все keywords есть в
цитате/объяснении/месте замечания). Поддерживается и старый формат с полем defect_type.
"""
import json
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

FAMILIES = [
    {"ambiguity", "undefined_term", "subjectivity", "unverifiable", "no_quantity"},
    {"incomplete_condition", "no_subject", "open_ended"},
    {"negative", "unverifiable"},
    {"scope_issue", "redundancy", "coverage_gap"},
    {"missing_dependency", "coverage_gap"},
    {"contradiction", "internal_contradiction"},
    {"duplicate", "redundancy"}, {"compound"}, {"design_decision", "excessive_detail"}, {"infeasible"},
]


def same_family(a, b):
    return a == b or any(a in f and b in f for f in FAMILIES)


def matches(f, e):
    types = e.get("types") or [e["defect_type"]]
    if not any(same_family(f["defect_type"], t) for t in types):
        return False
    ids = set(e.get("req_ids", []))
    if ids:
        hit = ids <= set(f["req_ids"]) if e.get("need_all_ids") else bool(ids & set(f["req_ids"]))
        if hit:
            return True
    kws = [k.lower() for k in e.get("keywords", [])]
    if kws:
        if e.get("keywords_in") == "explanation":
            hay = f["explanation"].lower()
        else:
            hay = " ".join([f["evidence"], f["explanation"], f.get("location", ""), " ".join(f["req_ids"])]).lower()
        return all(k in hay for k in kws)
    return False


def main(report_path, expected_path, include_clarify=True):
    rep = json.load(open(report_path, encoding="utf-8"))
    exp = json.load(open(expected_path, encoding="utf-8"))
    ok_status = {"confirmed", "needs_clarification"} if include_clarify else {"confirmed"}
    found = [f for f in rep["findings"] if f["status"] in ok_status]

    print(f"Отчёт: {rep['meta']['document']} · модель: {rep['meta'].get('model', rep['meta'].get('mode'))}\n")
    hits, used = 0, set()
    for e in exp["defects"]:
        m = [f for f in found if matches(f, e)]
        hits += bool(m)
        used |= {f["finding_id"] for f in m}
        label = e.get("name") or f"{', '.join(e.get('req_ids', []))} · {e.get('defect_type')}"
        how = f"{m[0]['finding_id']} ({m[0]['status']}, {m[0]['analyzer']})" if m else ""
        print(f"{'да ' if m else 'НЕТ'}  {label[:80]:80}  {how}")

    total = len(exp["defects"])
    fp = [f for f in found if set(f["req_ids"]) & set(exp.get("clean", [])) and f["severity"] != "Observation"]
    extra = [f for f in found if f["finding_id"] not in used]
    print(f"\nНайдено эталонных дефектов (recall): {hits}/{total} = {hits / total:.0%}")
    if exp.get("clean"):
        print(f"Ложные срабатывания на чистых требованиях: {len(fp)}")
    print(f"Замечаний агента вне эталона (просмотреть вручную): {len(extra)} из {len(found)}")
    for f in extra:
        print(f"  {f['finding_id']} [{f['severity']}] {', '.join(f['req_ids']) or 'документ'} · "
              f"{f['defect_type']}: {f['explanation'][:90]}")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    main(sys.argv[1], sys.argv[2], include_clarify="--confirmed-only" not in sys.argv)
