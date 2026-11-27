"""Смоук-тест LLM-ветки без сети: фейковая модель отдаёт заготовленный JSON,
включая заведомо плохие замечания — контролёр должен их поймать.

  python -m pytest tests -q      или     python tests/test_pipeline.py
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from req_review.llm import BaseLLM  # noqa: E402
from req_review.pipeline import run_review  # noqa: E402
from req_review.report import write_reports  # noqa: E402

SAMPLE = ROOT / "samples" / "sample_srs.docx"


class FakeLLM(BaseLLM):
    name = "fake"

    def __init__(self):
        super().__init__("fake-model")

    def _raw(self, system, user):
        if "assessments" in user and "rule_hints" in user:
            ids = re.findall(r"^### (\S+)", user, re.M)
            out = []
            for rid in ids:
                scores = {k: {"score": 2, "rationale": "ok"} for k in (
                    "unambiguity", "completeness", "verifiability", "atomicity", "internal_consistency",
                    "necessity", "feasibility", "clarity", "traceability", "abstraction")}
                item = {"req_id": rid, "scores": scores, "findings": [], "rejected_hints": []}
                if rid == "REQ-002":
                    scores["verifiability"] = {"score": 0, "rationale": "нет измеримого показателя"}
                    item["findings"].append({
                        "criterion": "verifiability", "defect_type": "unverifiable", "severity": "Major",
                        "evidence": "быстро отображать результаты поиска врачей",
                        "explanation": "Не задано время отображения.", "impact": "Разные трактовки.",
                        "recommendation": "Задать время.",
                        "suggested_wording": "Система должна отображать результаты поиска не более чем за 3 секунды.",
                        "confidence": 0.9, "status": "confirmed"})
                if rid == "REQ-001":   # галлюцинация: цитаты нет в документе
                    item["findings"].append({
                        "criterion": "completeness", "defect_type": "incomplete_condition", "severity": "Critical",
                        "evidence": "с подтверждением по SMS в течение суток",
                        "explanation": "Не указан канал SMS.", "confidence": 0.8, "status": "confirmed"})
                if rid == "НФТ-01":    # LLM отклоняет подсказку правил
                    item["rejected_hints"].append({"hint": 1, "reason": "проверка отклонения подсказки"})
                out.append(item)
            return json.dumps({"assessments": out}, ensure_ascii=False)
        if "дефекты СВЯЗЕЙ" in user:
            return json.dumps({"findings": [
                {"req_ids": ["REQ-009", "REQ-010"], "criterion": "consistency", "defect_type": "contradiction",
                 "severity": "Critical", "evidence": "через 15 минут бездействия / в течение 30 минут бездействия",
                 "explanation": "Разное время жизни сессии.", "confidence": 0.9, "status": "confirmed"},
                {"req_ids": ["REQ-099"], "criterion": "consistency", "defect_type": "duplicate",
                 "severity": "Major", "evidence": "x", "explanation": "несуществующий ID", "confidence": 0.9},
            ]}, ensure_ascii=False)
        if "document_assessment" in user:
            return ("Вот ответ:\n```json\n" + json.dumps({
                "document_assessment": {"completeness": {"score": 1, "rationale": "нет обработки ошибок"}},
                "summary": "Документ требует доработки.",
                "findings": [{"req_ids": ["REQ-013"], "criterion": "document", "defect_type": "scope_issue",
                              "severity": "Major", "evidence": "оплату приёма банковской картой",
                              "explanation": "Оплата вне границ.", "confidence": 0.85}],
            }, ensure_ascii=False) + "\n```")
        if "сверка разделов" in user:
            return json.dumps({"findings": [{
                "req_ids": ["КП-2", "Ф-2"], "location": "строка 64", "criterion": "consistency",
                "defect_type": "contradiction", "severity": "Critical",
                "evidence": "Февральский счётчик вырос на 4 000 ₸ (КП-2) / Месяц определяется по дате совершения покупки",
                "explanation": "По Ф-2 покупка 31 января относится к январю, а КП-2 ожидает рост февральского счётчика.",
                "confidence": 0.9, "status": "confirmed"}]}, ensure_ascii=False)
        if "verdicts" in user:
            n = len(re.findall(r"^\[\d+\]", user, re.M))
            return json.dumps({"verdicts": [{"n": i, "verdict": "keep"} for i in range(1, n + 1)]})
        return "{}"


def test_llm_branch(tmp_path=None):
    if not SAMPLE.exists():
        import runpy
        runpy.run_path(str(ROOT / "samples" / "make_sample.py"))
    res = run_review(SAMPLE, FakeLLM(), verbose=False)
    fs = {f["finding_id"]: f for f in res["findings"]}

    hall = [f for f in fs.values() if "SMS" in f["evidence"]]
    assert hall and hall[0]["status"] == "needs_clarification", "галлюцинация должна уйти в «требует уточнения»"
    assert hall[0]["severity"] == "Major", "Critical с непроверенной цитатой должен понизиться"

    ghost = [f for f in fs.values() if "REQ-099" in f["req_ids"]]
    assert ghost and ghost[0]["status"] == "rejected", "замечание к несуществующему требованию отклоняется"

    unv = [f for f in fs.values() if f["req_ids"] == ["REQ-002"] and f["suggested_wording"]]
    assert unv and "3" not in unv[0]["suggested_wording"] and "X" in unv[0]["suggested_wording"], \
        "придуманное число в формулировке заменяется на X"

    contra = [f for f in fs.values() if f["defect_type"] == "contradiction" and f["status"] == "confirmed"]
    assert contra and contra[0]["severity"] == "Critical"
    st = {a["req_id"]: a["status"] for a in res["assessments"]}
    assert st["REQ-009"] == "Не соответствует", "Critical → «Не соответствует» независимо от балла"

    rej_hint = [f for f in fs.values() if f["req_ids"] == ["НФТ-01"] and f["analyzer"] == "rules"]
    assert rej_hint and rej_hint[0]["status"] == "rejected"

    assert res["summary"] == "Документ требует доработки."     # JSON вытащен из ```json``` с текстом
    out = Path(tmp_path or "/tmp/req_review_test")
    files = write_reports(res, out, ["xlsx", "docx", "pdf", "json"])
    assert all(p.exists() and p.stat().st_size > 0 for p in files)
    return res, files


def test_crosscheck_hackathon():
    doc = ROOT / "samples" / "hackathon_requirements.md"
    res = run_review(doc, FakeLLM(), verbose=False)
    ac = [f for f in res["findings"] if f["req_ids"] == ["КП-2", "Ф-2"]]
    assert ac and ac[0]["status"] == "confirmed" and ac[0]["severity"] == "Critical", ac
    assert "строка 64" in ac[0]["location"]
    assert res["readiness"]["testing"]["answer"] == "Нет"
    assert any(p["finding_id"] == ac[0]["finding_id"] for p in res["priorities"][:3])
    return res


if __name__ == "__main__":
    test_crosscheck_hackathon()
    print("OK: сверка разделов (КП-2 ↔ Ф-2) принята контролёром, место найдено")
    res, files = test_llm_branch()
    print("OK:", res["verdict"]["verdict"], "| замечаний:", res["verdict"]["findings_total"],
          "| отклонено:", res["verdict"]["findings_rejected"])
    for f in files:
        print(" ", f)
