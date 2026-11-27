"""Report Generator: один отчёт по §6 ТЗ, выводится в MD, DOCX, PDF; XLSX — табличная версия; JSON — сырые данные.

Состав: паспорт прогона → сводка (с критичными дефектами по категориям) → итог (можно ли начинать
разработку и тестирование, что исправить в первую очередь) → как агент нарезал требования →
проверка каждого требования → проверка набора → реестр замечаний → методика.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .criteria import (DOCUMENT_CRITERIA, FINDING_STATUSES, REQUIREMENT_CRITERIA, SEVERITIES, criterion_name,
                       defect_class, defect_name, owner_role, summary_category)

SEV_RU = {"Critical": "Критический", "Major": "Существенный", "Minor": "Незначительный", "Observation": "Наблюдение"}
SEV_COLORS = {"Critical": "C00000", "Major": "E46C0A", "Minor": "BF9000", "Observation": "2F75B5"}
STATUS_COLORS = {"Соответствует": "C6EFCE", "Частично соответствует": "FFF2CC",
                 "Требует доработки": "FCE4D6", "Не соответствует": "F8CBAD"}
ANSWER_COLORS = {"Да": "C6EFCE", "Условно": "FFF2CC", "Нет": "F8CBAD"}
VERDICT_COLORS = {"ok": "C6EFCE", "warn": "FFF2CC", "fail": "F8CBAD"}
LEVEL_RU = {"requirement": "Требование", "set": "Набор требований", "document": "Документ"}
KIND_RU = {"functional": "функциональное", "non-functional": "нефункциональное", "constraint": "ограничение",
           "user story": "пользовательская история", "business": "бизнес-требование"}
ANALYZER_RU = {"rules": "формальные правила", "quality": "ИИ: качество требования", "relations": "ИИ: связи",
               "crosscheck": "ИИ: сверка разделов", "system": "ИИ: документ целиком"}
SUPPORTED = {".md", ".docx", ".pdf", ".xlsx", ".json"}


def sev(s):
    return SEV_RU.get(s, s)


def kind_ru(k):
    return KIND_RU.get(k, k)


def analyzer_ru(a):
    return " + ".join(ANALYZER_RU.get(x, x) for x in a.split("+"))


def write_report(result: dict, out_path: str | Path) -> Path:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ext = p.suffix.lower()
    if ext not in SUPPORTED:
        raise ValueError(f"Формат отчёта {ext or '(нет расширения)'} не поддерживается. Используйте: {', '.join(sorted(SUPPORTED))}")
    if ext == ".json":
        p.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    elif ext == ".xlsx":
        write_xlsx(result, p)
    else:
        doc = build_document(result)
        {".md": render_md, ".docx": render_docx, ".pdf": render_pdf}[ext](doc, result, p)
    return p


def write_reports(result: dict, out_dir: str | Path, formats: list[str]) -> list[Path]:
    """Совместимость: несколько форматов в папку."""
    stem = Path(result["meta"]["document"]).stem + "_review"
    return [write_report(result, Path(out_dir) / f"{stem}.{f.strip().lower()}") for f in formats if f.strip()]


# ============================================================ модель отчёта
def _active(result):
    return [f for f in result["findings"] if f["status"] != "rejected"]


def _q(q):
    return "—" if q is None else f"{q:.0f}"


def _short(t, n=170):
    t = " ".join(str(t).split())
    return t if len(t) <= n else t[:n - 1] + "…"


def _where(f):
    return f["location"] or (", ".join(f["req_ids"]) if f["req_ids"] else "документ в целом")


CLASSES = ["Пропущено", "Ошибочно", "Лишнее", "Неясно"]
LOG_STATUS = {"confirmed": "Открыто", "needs_clarification": "Вопрос к автору", "rejected": "Отклонено"}


def _owner(f):
    return owner_role(f["defect_type"], f["evidence"], f["explanation"])


def _sorted_findings(r):
    order = {"Critical": 0, "Major": 1, "Minor": 2, "Observation": 3}
    return sorted(_active(r), key=lambda f: (order[f["severity"]], CLASSES.index(defect_class(f["defect_type"])),
                                             f["finding_id"]))


def _identification(r) -> list[tuple[str, str]]:
    m = r["meta"]
    return [
        ("Объект ревью", m["title"] or m["document"]),
        ("Файл / SHA-256", f"{m['document']} / {m['sha256'][:16]}…"),
        ("Версия документа", m["version"] or "не указана в документе"),
        ("Вид ревью", "Статическое ревью требований (инспекция по ISO/IEC/IEEE 29148 §5.2.5–5.2.6, IEEE 830 §4.3)"),
        ("Дата ревью", m["reviewed_at"]),
        ("Проверяющий", f"ИИ-агент проверки требований {m['agent_version']}"),
        ("Модель", m["model"]),
        ("Режим", m["mode"]),
        ("Объём", f"{r['verdict']['requirements_total']} требований"),
        ("Трудозатраты", f"{m['duration_sec']} с, {m['llm_calls']} запросов к модели"),
    ]


def _matrix(r):
    act = _active(r)
    rows = []
    for sv in ("Critical", "Major", "Minor", "Observation"):
        cnt = [sum(1 for f in act if f["severity"] == sv and defect_class(f["defect_type"]) == c) for c in CLASSES]
        rows.append([sev(sv)] + cnt + [sum(cnt)])
    tot = [sum(row[i] for row in rows) for i in range(1, 6)]
    rows.append(["Всего"] + tot)
    return rows


def build_document(r: dict) -> list[tuple]:
    v, rd = r["verdict"], r["readiness"]
    active = _sorted_findings(r)
    D: list[tuple] = [("title", "Отчёт о ревью требований"),
                      ("p", f"{r['meta']['title']} · {r['meta']['reviewed_at']}")]

    D.append(("h1", "1. Идентификация ревью (паспорт прогона)"))
    D.append(("kv", _identification(r), None))

    D.append(("h1", "2. Решение по документу"))
    D.append(("verdict", v["verdict"], v["verdict_level"]))
    D.append(("answers", [("Можно начинать разработку?", rd["development"]["answer"], rd["development"]["reason"]),
                          ("Можно начинать тестирование?", rd["testing"]["answer"], rd["testing"]["reason"])]))
    D.append(("kv", [
        ("Индекс качества документа", f"{_q(v['quality_index'])} из 100: требования {_q(v['requirements_index'])}, "
                                      f"набор {_q(v['set_index'])}"),
        ("Проверка исправлений", "Автор закрывает замечания из раздела 4 и отвечает на вопросы раздела 5, затем — "
                                 "повторный прогон агента на той же версии и модели."),
    ] + ([("Резюме", r["summary"])] if r.get("summary") else []), None))

    D.append(("h1", "3. Итоги по дефектам"))
    D.append(("p", f"Требований: {v['requirements_total']}. Замечаний: {v['findings_total']} "
                   f"(подтверждено {v['findings_confirmed']}, требуют ответа автора {v['findings_need_clarification']}); "
                   f"отклонено контролёром: {v['findings_rejected']}."))
    D.append(("table", ["Критичность"] + CLASSES + ["Всего"], _matrix(r), [3.4, 2.4, 2.4, 2.4, 2.4, 2.0], {}))
    D.append(("h2", "Критичные дефекты по группам"))
    crit = [f for f in active if f["severity"] in ("Critical", "Major")]
    for cat in ("Противоречивые", "Неполные", "Непроверяемые", "Прочие"):
        items = [f for f in crit if summary_category(f["defect_type"]) == cat]
        if items:
            D.append(("p_bold", f"{cat} ({len(items)})"))
            D.append(("bullets", [f"{f['finding_id']} [{sev(f['severity'])}] {_where(f)}: {_short(f['explanation'], 190)}"
                                  for f in items]))
    if not crit:
        D.append(("p", "Критических и существенных дефектов нет."))

    D.append(("h1", "4. Условия принятия: что исправить в первую очередь"))
    if r["priorities"]:
        D.append(("table", ["№", "Замечание", "Где", "Что не так", "Что сделать", "Ответственный"],
                  [[str(i), f"{p['finding_id']}\n{sev(p['severity'])}", f"{', '.join(p['req_ids']) or 'документ'}\n{p['location']}",
                    _short(p["problem"], 220), _short(p["action"], 200),
                    owner_role("", p["problem"], p["action"])] for i, p in enumerate(r["priorities"], 1)],
                  [0.7, 2.2, 3.0, 5.2, 4.4, 2.6], {}))
    else:
        D.append(("p", "Блокирующих замечаний нет."))

    D.append(("h1", "5. Вопросы к автору документа"))
    if r.get("questions"):
        D.append(("numbered", [f"{q['question']} ({q['finding_id']}, {q['location'] or ', '.join(q['req_ids']) or 'документ'})"
                               for q in r["questions"]]))
    else:
        D.append(("p", "Открытых вопросов нет."))

    D.append(("h1", "6. Оценка набора требований"))
    da = r.get("document_assessment") or {}
    D.append(("table", ["Критерий", "Стандарт", "Оценка", "Обоснование"],
              [[n, std, "—" if not da.get(k) or da[k].get("score") is None else f"{da[k]['score']}/2",
                _short((da.get(k) or {}).get("rationale", "") or ("—" if da else "оценивается LLM"), 260)]
               for k, (n, std, _) in DOCUMENT_CRITERIA.items()], [3.4, 4.2, 1.4, 8.0], {}))

    D.append(("h1", "7. Как агент нарезал требования"))
    D.append(("table", ["№", "ID в отчёте", "ID в документе", "Место", "Формулировка (цитата)"],
              [[str(i), a["req_id"], a["doc_id"] or "— (присвоен агентом)", a["location"], _short(a["text"], 170)]
               for i, a in enumerate(r["assessments"], 1)], [0.7, 2.8, 3.0, 1.8, 9.0], {}))

    D.append(("h1", "8. Проверка каждого требования"))
    D.append(("p", "11 критериев ISO/IEC/IEEE 29148 §5.2.5 и IEEE 830 §4.3: 2 — соответствует, 1 — частично, "
                   "0 — не соответствует. Q = Σsᵢ / (2·n) × 100. Ниже — только требования с нарушениями."))
    rows, colors = [], {}
    for i, a in enumerate(r["assessments"], 1):
        bad = [f"{r['criteria'][s_['criterion']]} ({s_['score']})" for s_ in a["scores"]
               if s_["score"] is not None and s_["score"] < 2]
        rows.append([a["req_id"], _q(a["quality"]), a["status"], ", ".join(bad) or "—",
                     ", ".join(x for x in a["finding_ids"] if x) or "—"])
        colors[(i, 2)] = STATUS_COLORS.get(a["status"], "FFFFFF")
    D.append(("table", ["ID", "Q", "Статус", "Нарушенные критерии (оценка)", "Замечания"], rows,
              [2.8, 1.0, 3.2, 6.4, 3.8], colors))
    fmap = {f["finding_id"]: f for f in active}
    for a in r["assessments"]:
        bad = [s_ for s_ in a["scores"] if s_["score"] is not None and s_["score"] < 2]
        fs = [fmap[x] for x in a["finding_ids"] if x in fmap]
        if not bad and not fs:
            continue
        D.append(("h3", f"{a['req_id']} — Q {_q(a['quality'])}, {a['status']}"))
        D.append(("quote", f"{_short(a['text'], 400)} ({a['location']})"))
        D.append(("bullets", [f"{r['criteria'][s_['criterion']]} — {s_['score']}: {_short(s_['rationale'], 200) or 'см. замечания'}"
                              for s_ in bad] +
                  [f"{f['finding_id']} [{sev(f['severity'])}, {defect_class(f['defect_type']).lower()}]: "
                   f"{_short(f['explanation'], 180)}" for f in fs]))

    D.append(("h1", f"9. Журнал замечаний ({len(active)})"))
    D.append(("p", "Замечания отсортированы по критичности. Класс: пропущено / ошибочно / лишнее / неясно. "
                   "Статус «Открыто» — дефект подтверждён; «Вопрос к автору» — нужен ответ автора документа."))
    for f in active:
        D.append(("finding", f))
    if not active:
        D.append(("p", "Замечаний нет."))

    D.append(("h1", "Приложение. Методика"))
    D.append(("p", "Статическое ревью текста документа без запуска программы. Конвейер: разбор документа → нарезка "
                   "требований → формальные правила → LLM (каждое требование, связи, сверка разделов, документ целиком) → "
                   "контролёр выводов (цитата есть в документе, ID существуют, числа не выдуманы, критичность "
                   "откалибрована) → оценки и решение по документу."))
    D.append(("table", ["Критерий", "Стандарт"], [[c["name"], c["std"]] for c in REQUIREMENT_CRITERIA.values()],
              [5.0, 12.0], {}))
    D.append(("bullets", [f"{sev(k)} — {d}" for k, d in SEVERITIES.items()]))
    rej = [f for f in r["findings"] if f["status"] == "rejected"]
    if rej:
        D.append(("h2", f"Отклонено контролёром ({len(rej)})"))
        D.append(("bullets", [f"{_where(f)} · {defect_name(f['defect_type'])}: {_short(f['explanation'], 120)} — "
                              f"{_short(f['reviewer_note'], 160)}" for f in rej]))
    return D


def _finding_rows(f) -> list[tuple[str, str]]:
    rows = [("Требование / место", f"{', '.join(f['req_ids']) or 'документ'} · {f['location'] or 'документ в целом'}"),
            ("Цитата", f"«{f['evidence']}»" if f["evidence"] else "—"), ("Описание", f["explanation"])]
    for label, key in (("Последствия", "impact"), ("Рекомендация", "recommendation"),
                       ("Вариант формулировки", "suggested_wording"), ("Вопрос к автору", "question")):
        if f.get(key):
            rows.append((label, f[key]))
    rows.append(("Ответственный", _owner(f)))
    rows.append(("Критерий / стандарт", f"{criterion_name(f['criterion'])} · {f.get('standard') or '—'}"))
    rows.append(("Статус", f"{LOG_STATUS.get(f['status'], f['status'])} (уверенность {f['confidence']:.2f}, "
                           f"{analyzer_ru(f['analyzer'])})" + (f". Контролёр: {f['reviewer_note']}" if f.get("reviewer_note") else "")))
    return rows


def _finding_title(f) -> str:
    return (f"{f['finding_id']} · {sev(f['severity'])} · {defect_class(f['defect_type'])} · "
            f"{defect_name(f['defect_type'])}")


# ================================================================ Markdown
def render_md(D, r, path: Path):
    def esc(t):
        return str(t).replace("|", "\\|").replace("\n", " ")
    out = []
    for el in D:
        k = el[0]
        if k == "title":
            out.append(f"# {el[1]}\n")
        elif k == "h1":
            out.append(f"\n## {el[1]}\n")
        elif k == "h2":
            out.append(f"\n### {el[1]}\n")
        elif k == "h3":
            out.append(f"\n#### {el[1]}\n")
        elif k == "p":
            out.append(f"{el[1]}\n")
        elif k == "p_bold":
            out.append(f"\n**{el[1]}**\n")
        elif k == "quote":
            out.append(f"> {el[1]}\n")
        elif k == "kv":
            out.append("| Поле | Значение |\n| :--- | :--- |")
            out += [f"| **{esc(a)}** | {esc(b)} |" for a, b in el[1]]
            out.append("")
        elif k == "table":
            hdr, rows = el[1], el[2]
            out.append("| " + " | ".join(hdr) + " |")
            out.append("| " + " | ".join(":---" for _ in hdr) + " |")
            out += ["| " + " | ".join(esc(c) for c in row) + " |" for row in rows]
            out.append("")
        elif k == "bullets":
            out += [f"- {esc(x)}" for x in el[1]]
            out.append("")
        elif k == "numbered":
            out += [f"{i}. {esc(x)}" for i, x in enumerate(el[1], 1)]
            out.append("")
        elif k == "answers":
            for q, a, why in el[1]:
                out.append(f"- **{q}** **{a}.** {why}")
            out.append("")
        elif k == "verdict":
            out.append(f"**Заключение: {el[1]}**\n")
        elif k == "finding":
            f = el[1]
            out.append(f"\n**{_finding_title(f)}**\n")
            out.append("| | |\n| :--- | :--- |")
            out += [f"| {a} | {esc(b)} |" for a, b in _finding_rows(f)]
            out.append("")
    path.write_text("\n".join(out), encoding="utf-8")


# ==================================================================== DOCX
def render_docx(D, r, path: Path):
    import docx
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    d = docx.Document()
    for s in d.sections:
        s.left_margin = s.right_margin = Cm(1.8)
    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(10.5)

    def shade(cell, hex_color):
        tcPr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), hex_color)
        tcPr.append(shd)

    def widths(t, ws):
        t.autofit = False
        grid = t._tbl.tblGrid
        for i, gc in enumerate(grid.findall(qn("w:gridCol"))):
            if i < len(ws):
                gc.set(qn("w:w"), str(int(Cm(ws[i]).twips)))
        for row in t.rows:
            for i, w in enumerate(ws):
                if i < len(row.cells):
                    row.cells[i].width = Cm(w)

    def small(cell, size=9):
        for p in cell.paragraphs:
            for run in p.runs:
                run.font.size = Pt(size)

    def kv(rows, highlight=None):
        t = d.add_table(rows=0, cols=2)
        t.style = "Table Grid"
        for a, b in rows:
            c = t.add_row().cells
            c[0].text, c[1].text = a, str(b)
            c[0].paragraphs[0].runs[0].bold = True
            if highlight and a in highlight:
                shade(c[1], highlight[a])
        widths(t, [4.6, 12.8])
        d.add_paragraph()

    for el in D:
        k = el[0]
        if k == "title":
            d.add_heading(el[1], 0)
        elif k == "h1":
            d.add_heading(el[1], 1)
        elif k == "h2":
            d.add_heading(el[1], 2)
        elif k == "h3":
            d.add_heading(el[1], 3)
        elif k == "p":
            d.add_paragraph(el[1])
        elif k == "p_bold":
            d.add_paragraph().add_run(el[1]).bold = True
        elif k == "quote":
            p = d.add_paragraph()
            p.add_run(el[1]).italic = True
        elif k == "kv":
            kv(el[1])
        elif k == "table":
            hdr, rows, ws, colors = el[1], el[2], el[3], el[4]
            t = d.add_table(rows=1, cols=len(hdr))
            t.style = "Table Grid"
            for i, h in enumerate(hdr):
                c = t.rows[0].cells[i]
                c.text = h
                c.paragraphs[0].runs[0].bold = True
                shade(c, "D9E2F3")
                small(c)
            for r_i, row in enumerate(rows, 1):
                cells = t.add_row().cells
                for i, val in enumerate(row):
                    cells[i].text = str(val)
                    small(cells[i])
                    if (r_i, i) in colors:
                        shade(cells[i], colors[(r_i, i)])
            widths(t, ws)
            d.add_paragraph()
        elif k == "bullets":
            for x in el[1]:
                d.add_paragraph(x, style="List Bullet")
        elif k == "numbered":
            for x in el[1]:
                d.add_paragraph(x, style="List Number")
        elif k == "answers":
            t = d.add_table(rows=0, cols=3)
            t.style = "Table Grid"
            for q, a, why in el[1]:
                c = t.add_row().cells
                c[0].text, c[1].text, c[2].text = q, a, why
                c[0].paragraphs[0].runs[0].bold = True
                c[1].paragraphs[0].runs[0].bold = True
                shade(c[1], ANSWER_COLORS.get(a, "FFFFFF"))
            widths(t, [5.0, 2.0, 10.4])
            d.add_paragraph()
        elif k == "verdict":
            p = d.add_paragraph()
            run = p.add_run(f"Заключение: {el[1]}")
            run.bold = True
            run.font.color.rgb = RGBColor.from_string({"ok": "2E7D32", "warn": "B7791F", "fail": "C00000"}[el[2]])
        elif k == "finding":
            f = el[1]
            p = d.add_paragraph()
            run = p.add_run(_finding_title(f))
            run.bold = True
            run.font.color.rgb = RGBColor.from_string(SEV_COLORS.get(f["severity"], "000000"))
            kv(_finding_rows(f))
    d.save(str(path))


# ===================================================================== PDF
def _find_font() -> tuple[str, str | None]:
    candidates = [
        ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
        ("C:/Windows/Fonts/calibri.ttf", "C:/Windows/Fonts/calibrib.ttf"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
        ("/Library/Fonts/Arial Unicode.ttf", None),
    ]
    for reg, bold in candidates:
        if os.path.exists(reg):
            return reg, bold if bold and os.path.exists(bold) else None
    raise RuntimeError("Не найден TTF-шрифт с кириллицей для PDF (нужен Arial или DejaVu Sans).")


def render_pdf(D, r, path: Path):
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (KeepTogether, ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer,
                                    Table, TableStyle)

    reg, bold = _find_font()
    pdfmetrics.registerFont(TTFont("RRFont", reg))
    pdfmetrics.registerFont(TTFont("RRFont-Bold", bold or reg))
    pdfmetrics.registerFontFamily("RRFont", normal="RRFont", bold="RRFont-Bold", italic="RRFont", boldItalic="RRFont-Bold")

    base = ParagraphStyle("b", fontName="RRFont", fontSize=9, leading=12)
    small = ParagraphStyle("s", parent=base, fontSize=8, leading=10)
    sb = ParagraphStyle("sb", parent=small, fontName="RRFont-Bold")
    styles = {
        "title": ParagraphStyle("t", parent=base, fontName="RRFont-Bold", fontSize=16, leading=20, spaceAfter=8),
        "h1": ParagraphStyle("h1", parent=base, fontName="RRFont-Bold", fontSize=13, leading=16, spaceBefore=12, spaceAfter=6),
        "h2": ParagraphStyle("h2", parent=base, fontName="RRFont-Bold", fontSize=10.5, leading=14, spaceBefore=8, spaceAfter=4),
        "h3": ParagraphStyle("h3", parent=base, fontName="RRFont-Bold", fontSize=9.5, leading=12, spaceBefore=6, spaceAfter=2),
    }
    W = 17.4

    def P(t, st=base):
        return Paragraph(escape("" if t is None else str(t)).replace("\n", "<br/>"), st)

    grid = [("FONTNAME", (0, 0), (-1, -1), "RRFont"), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#BFBFBF")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]

    def kv_table(rows):
        t = Table([[P(a, sb), P(b, small)] for a, b in rows], colWidths=[4.4 * cm, (W - 4.4) * cm])
        t.setStyle(TableStyle(grid + [("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F2F2F2"))]))
        return t

    story = []
    for el in D:
        k = el[0]
        if k in styles:
            story.append(P(el[1], styles[k]))
        elif k == "p":
            story.append(P(el[1]))
        elif k == "p_bold":
            story.append(P(el[1], ParagraphStyle("pb", parent=base, fontName="RRFont-Bold", spaceBefore=4)))
        elif k == "quote":
            story.append(P(el[1], ParagraphStyle("q", parent=small, leftIndent=10, textColor=colors.HexColor("#444444"))))
        elif k == "kv":
            story += [kv_table(el[1]), Spacer(1, 6)]
        elif k == "table":
            hdr, rows, ws, cmap = el[1], el[2], el[3], el[4]
            scale = W / sum(ws)
            t = Table([[P(h, sb) for h in hdr]] + [[P(c, small) for c in row] for row in rows],
                      colWidths=[w * scale * cm for w in ws], repeatRows=1)
            stl = grid + [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#D9E2F3"))]
            stl += [("BACKGROUND", (c, rr), (c, rr), colors.HexColor("#" + col)) for (rr, c), col in cmap.items()]
            t.setStyle(TableStyle(stl))
            story += [t, Spacer(1, 6)]
        elif k in ("bullets", "numbered"):
            story.append(ListFlowable([ListItem(P(x, small), leftIndent=12) for x in el[1]],
                                      bulletType="bullet" if k == "bullets" else "1", start="•" if k == "bullets" else 1,
                                      leftIndent=12, bulletFontName="RRFont", bulletFontSize=8))
            story.append(Spacer(1, 4))
        elif k == "answers":
            t = Table([[P(q, sb), P(a, sb), P(why, small)] for q, a, why in el[1]],
                      colWidths=[5 * cm, 2 * cm, (W - 7) * cm])
            t.setStyle(TableStyle(grid + [("BACKGROUND", (1, i), (1, i), colors.HexColor("#" + ANSWER_COLORS.get(a, "FFFFFF")))
                                          for i, (_, a, _) in enumerate(el[1])]))
            story += [t, Spacer(1, 6)]
        elif k == "verdict":
            col = {"ok": "#2E7D32", "warn": "#B7791F", "fail": "#C00000"}[el[2]]
            story.append(Paragraph(f"<font color='{col}'><b>Заключение: {escape(el[1])}</b></font>", base))
            story.append(Spacer(1, 4))
        elif k == "finding":
            f = el[1]
            head = Paragraph(f"<font color='#{SEV_COLORS.get(f['severity'], '000000')}'><b>{escape(_finding_title(f))}</b></font>", base)
            story.append(KeepTogether([head, Spacer(1, 2), kv_table(_finding_rows(f)), Spacer(1, 8)]))

    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.6 * cm,
                      bottomMargin=1.6 * cm, title="Отчёт о проверке качества требований").build(story)


# ==================================================================== XLSX
SCORE_MARK = {2: "✓", 1: "≈", 0: "✗", None: "—"}
SCORE_FILL = {2: "C6EFCE", 1: "FFF2CC", 0: "F8CBAD", None: "F2F2F2"}
INPUT_FILL = "FFFBEA"          # поля, которые заполняет автор документа


def write_xlsx(r: dict, path: Path):
    """Excel в виде пакета ревью: Заключение · Журнал замечаний · Вопросы к автору · Требования · Методика."""
    import math
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.worksheet.hyperlink import Hyperlink

    wb = Workbook()
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    HDR = PatternFill("solid", fgColor="1F3864")
    wrap = Alignment(wrap_text=True, vertical="top")
    center = Alignment(horizontal="center", vertical="top", wrap_text=True)
    left = Alignment(horizontal="left", vertical="top", wrap_text=True)
    fill = lambda c: PatternFill("solid", fgColor=c)  # noqa: E731
    m, v, rd = r["meta"], r["verdict"], r["readiness"]
    findings = _sorted_findings(r)
    rejected = [f for f in r["findings"] if f["status"] == "rejected"]
    S_SUM, S_LOG, S_Q, S_REQ, S_MET = "Заключение ревью", "Журнал замечаний", "Вопросы к автору", "Требования", "Методика"
    row_of = {f["finding_id"]: i for i, f in enumerate(findings, 3)}

    def sheet(name, first=False):
        ws = wb.active if first else wb.create_sheet(name)
        ws.title = name
        ws.sheet_view.showGridLines = False
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        return ws

    def widths(ws, ws_):
        for i, w in enumerate(ws_, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

    def h(ws, row, text, size=12):
        ws.cell(row=row, column=1, value=text).font = Font(bold=True, size=size, color="1F3864")
        return row + 1

    def header(ws, row, names, height=30):
        for c, name in enumerate(names, 1):
            cell = ws.cell(row=row, column=c, value=name)
            cell.fill, cell.font, cell.border = HDR, Font(bold=True, color="FFFFFF"), border
            cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        ws.row_dimensions[row].height = height

    def put(ws, row, values, align=None):
        for c, val in enumerate(values, 1):
            cell = ws.cell(row=row, column=c, value=val)
            cell.border, cell.alignment = border, (align or {}).get(c, wrap)
        return row + 1

    def fit(ws, rows, col_widths, base=15, cap=260):
        for r_ in rows:
            lines = 1
            for c, w in enumerate(col_widths, 1):
                val = ws.cell(row=r_, column=c).value
                if val is None or w <= 3:
                    continue
                per = max(1, int(w * 1.15))
                lines = max(lines, sum(math.ceil(max(1, len(part)) / per) for part in str(val).split("\n")))
            ws.row_dimensions[r_].height = min(cap, lines * base)

    def link(cell, fid):
        if fid in row_of:
            cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{S_LOG}'!A{row_of[fid]}")
            cell.font = Font(color="0563C1", underline="single")

    def kv(ws, row, pairs, last_col):
        for k, val in pairs:
            a = ws.cell(row=row, column=1, value=k)
            a.font, a.fill, a.border, a.alignment = Font(bold=True), fill("F2F2F2"), border, wrap
            ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=last_col)
            b = ws.cell(row=row, column=2, value=val)
            b.alignment = left
            for c in range(2, last_col + 1):
                ws.cell(row=row, column=c).border = border
            ws.row_dimensions[row].height = 15 * max(1, math.ceil(len(str(val)) / 140))
            row += 1
        return row

    # ======================================================= 1. Заключение ревью
    ws = sheet(S_SUM, first=True)
    W = [30, 14, 22, 50, 44, 26]
    widths(ws, W)
    ws.cell(row=1, column=1, value="Отчёт о ревью требований").font = Font(bold=True, size=16, color="1F3864")
    ws.cell(row=2, column=1, value=f"{m['title']} · {m['reviewed_at']}").font = Font(italic=True, color="595959")
    row = 4
    ws.cell(row=row, column=1, value="Решение по документу").font = Font(bold=True, size=12)
    ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=6)
    c = ws.cell(row=row, column=2, value=v["verdict"])
    c.font, c.fill, c.alignment = Font(bold=True, size=13), fill(VERDICT_COLORS[v["verdict_level"]]), left
    ws.row_dimensions[row].height = 26
    row += 1
    for q, key in (("Можно начинать разработку?", "development"), ("Можно начинать тестирование?", "testing")):
        a = rd[key]
        lab = ws.cell(row=row, column=1, value=q)
        lab.font, lab.alignment = Font(bold=True), Alignment(wrap_text=True, vertical="center")
        cc = ws.cell(row=row, column=2, value=a["answer"])
        cc.font, cc.fill, cc.alignment = Font(bold=True, size=12), fill(ANSWER_COLORS.get(a["answer"], "FFFFFF")), center
        ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=6)
        ws.cell(row=row, column=3, value=a["reason"]).alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[row].height = 34
        row += 1
    extra = [("Индекс качества документа", f"{_q(v['quality_index'])} из 100 (требования {_q(v['requirements_index'])}, "
                                           f"набор {_q(v['set_index'])})"),
             ("Проверка исправлений", "Автор закрывает замечания журнала (колонка «Статус») и отвечает на вопросы, "
                                      "затем — повторный прогон агента на той же версии и модели.")]
    if r.get("summary"):
        extra.append(("Резюме", r["summary"]))
    row = kv(ws, row, extra, 6)

    row = h(ws, row + 1, "Идентификация ревью")
    row = kv(ws, row, _identification(r), 6)

    row = h(ws, row + 1, "Итоги по дефектам")
    header(ws, row, ["Критичность"] + CLASSES + ["Всего"], 22)
    row += 1
    for mrow in _matrix(r):
        put(ws, row, mrow, {i: center for i in range(2, 7)})
        if mrow[0] == "Всего":
            for cc in range(1, 7):
                ws.cell(row=row, column=cc).font = Font(bold=True)
        elif mrow[-1]:
            key = {v_: k for k, v_ in SEV_RU.items()}.get(mrow[0])
            ws.cell(row=row, column=1).font = Font(bold=True, color=SEV_COLORS.get(key, "000000"))
        row += 1
    crit = [f for f in findings if f["severity"] in ("Critical", "Major")]
    row += 1
    ws.cell(row=row, column=1, value="Критичные дефекты по группам").font = Font(bold=True)
    row += 1
    for cat in ("Противоречивые", "Неполные", "Непроверяемые", "Прочие"):
        ids = [f["finding_id"] for f in crit if summary_category(f["defect_type"]) == cat]
        ws.cell(row=row, column=1, value=cat).border = border
        cc = ws.cell(row=row, column=2, value=len(ids))
        cc.alignment, cc.border = center, border
        ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=6)
        ws.cell(row=row, column=3, value=", ".join(ids) or "—").alignment = wrap
        row += 1

    row = h(ws, row + 1, "Условия принятия: что исправить в первую очередь")
    header(ws, row, ["Где", "Замечание", "Критичность", "Что не так", "Что сделать", "Ответственный"])
    row += 1
    first = row
    for p in r["priorities"]:
        put(ws, row, [f"{', '.join(p['req_ids']) or 'документ'} · {p['location']}", p["finding_id"], sev(p["severity"]),
                      p["problem"], p["action"], owner_role("", p["problem"], p["action"])], {2: center, 3: center})
        ws.cell(row=row, column=3).font = Font(bold=True, color=SEV_COLORS[p["severity"]])
        link(ws.cell(row=row, column=2), p["finding_id"])
        row += 1
    if not r["priorities"]:
        ws.cell(row=row, column=1, value="Блокирующих замечаний нет.")
        row += 1
    fit(ws, range(first, row), W)

    row = h(ws, row + 1, "Оценка набора требований (ISO/IEC/IEEE 29148 §5.2.6, IEEE 830 §4.3)")
    header(ws, row, ["Критерий", "Оценка", "Стандарт", "Обоснование", "", ""], 22)
    ws.merge_cells(start_row=row, start_column=4, end_row=row, end_column=6)
    row += 1
    da = r.get("document_assessment") or {}
    first = row
    for k, (name, std, desc) in DOCUMENT_CRITERIA.items():
        val = da.get(k) or {}
        score = val.get("score")
        put(ws, row, [name, SCORE_MARK[score], std, val.get("rationale") or ("—" if da else "оценивается LLM")],
            {2: center})
        ws.merge_cells(start_row=row, start_column=4, end_row=row, end_column=6)
        ws.cell(row=row, column=2).fill = fill(SCORE_FILL[score])
        ws.cell(row=row, column=2).font = Font(bold=True)
        ws.row_dimensions[row].height = 15 * max(1, math.ceil(len(str(val.get("rationale", ""))) / 120), 
                                                 math.ceil(len(std) / 24))
        row += 1

    row += 1
    ws.cell(row=row, column=1, value="Листы отчёта").font = Font(bold=True)
    for i, (name, hint) in enumerate([(S_LOG, "все замечания — рабочая таблица со статусом и ответом автора"),
                                      (S_Q, "что нужно уточнить у автора документа"),
                                      (S_REQ, "как агент нарезал документ и оценка каждого требования"),
                                      (S_MET, "критерии, стандарты, отклонённые контролёром замечания")], 1):
        cc = ws.cell(row=row + i, column=1, value=name)
        cc.hyperlink = Hyperlink(ref=cc.coordinate, location=f"'{name}'!A1")
        cc.font = Font(color="0563C1", underline="single")
        ws.merge_cells(start_row=row + i, start_column=2, end_row=row + i, end_column=6)
        ws.cell(row=row + i, column=2, value=hint).font = Font(color="595959")

    # ======================================================= 2. Журнал замечаний
    ws = sheet(S_LOG)
    cols = ["ID", "Критичность", "Класс", "Группа", "Требование", "Место", "Описание", "Цитата из документа",
            "Рекомендация", "Вариант формулировки", "Ответственный", "Статус", "Комментарий автора",
            "Критерий", "Тип дефекта", "Стандарт", "Последствия", "Уверенность", "Источник", "Примечание контролёра"]
    W = [9, 18, 12, 15, 16, 20, 50, 38, 42, 36, 22, 16, 30, 20, 22, 30, 34, 10, 20, 34]
    widths(ws, W)
    ws.cell(row=1, column=1, value=(f"Журнал замечаний ({len(findings)}). Статус и комментарий заполняет автор документа. "
                                    f"Колонки N–T (подробности) свёрнуты — раскройте «+» над столбцами.")
            ).font = Font(italic=True, color="595959")
    header(ws, 2, cols)
    for i, f in enumerate(findings, 3):
        put(ws, i, [f["finding_id"], sev(f["severity"]), defect_class(f["defect_type"]), summary_category(f["defect_type"]),
                    ", ".join(f["req_ids"]) or "документ", f["location"] or "документ в целом", f["explanation"],
                    f["evidence"], f["recommendation"], f["suggested_wording"], _owner(f),
                    LOG_STATUS.get(f["status"], f["status"]), "", criterion_name(f["criterion"]),
                    defect_name(f["defect_type"]), f.get("standard", ""), f["impact"], round(f["confidence"], 2),
                    analyzer_ru(f["analyzer"]), f["reviewer_note"]], {1: center, 2: center, 3: center, 12: center, 18: center})
        ws.cell(row=i, column=2).font = Font(bold=True, color=SEV_COLORS[f["severity"]])
        ws.cell(row=i, column=12).fill = fill("FFF2CC" if f["status"] == "needs_clarification" else "FCE4D6")
        ws.cell(row=i, column=13).fill = fill(INPUT_FILL)
    fit(ws, range(3, 3 + len(findings)), W[:13])
    if findings:
        dv = DataValidation(type="list", formula1='"Открыто,Вопрос к автору,Исправлено,Отклонено,Отложено"',
                            allow_blank=False)
        ws.add_data_validation(dv)
        dv.add(f"L3:L{2 + len(findings)}")
        ws.auto_filter.ref = f"A2:T{2 + len(findings)}"
    ws.column_dimensions.group("N", "T", hidden=True, outline_level=1)
    ws.freeze_panes = "C3"

    # ======================================================= 3. Вопросы к автору
    ws = sheet(S_Q)
    W = [5, 70, 12, 30, 50]
    widths(ws, W)
    ws.cell(row=1, column=1, value="Вопросы к автору документа: без ответов эти замечания нельзя закрыть."
            ).font = Font(italic=True, color="595959")
    header(ws, 2, ["№", "Вопрос", "Замечание", "Где", "Ответ автора"])
    qs = r.get("questions") or []
    for i, q in enumerate(qs, 3):
        put(ws, i, [i - 2, q["question"], q["finding_id"], q["location"] or ", ".join(q["req_ids"]) or "документ", ""],
            {1: center, 3: center})
        link(ws.cell(row=i, column=3), q["finding_id"])
        ws.cell(row=i, column=5).fill = fill(INPUT_FILL)
    if not qs:
        ws.cell(row=3, column=2, value="Открытых вопросов нет.")
    fit(ws, range(3, 3 + len(qs)), W[:4])
    ws.freeze_panes = "B3"

    # ======================================================= 4. Требования
    ws = sheet(S_REQ)
    keys = list(r["criteria"].keys())
    cols = ["№", "ID в отчёте", "ID в документе", "Место", "Формулировка (цитата)", "Q", "Статус", "Замечания"] + \
           [r["criteria"][k] for k in keys]
    W = [5, 16, 16, 11, 60, 7, 16, 14] + [9] * len(keys)
    widths(ws, W)
    ws.cell(row=1, column=1, value="Как агент нарезал требования и как оценил каждое: ✓ соответствует · ≈ частично · "
                                   "✗ не соответствует · — неприменимо. Обоснование — при наведении на ≈ или ✗."
            ).font = Font(italic=True, color="595959")
    header(ws, 2, cols)
    for c_ in range(9, 9 + len(keys)):
        ws.cell(row=2, column=c_).alignment = Alignment(text_rotation=90, horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[2].height = 120
    for i, a in enumerate(r["assessments"], 3):
        ids = [x for x in a["finding_ids"] if x]
        put(ws, i, [i - 2, a["req_id"], a["doc_id"] or "— (присвоен агентом)", a["location"], a["text"],
                    a["quality"], a["status"], ", ".join(ids) or "—"], {1: center, 6: center})
        ws.cell(row=i, column=7).fill = fill(STATUS_COLORS.get(a["status"], "FFFFFF"))
        if a["id_generated"]:
            ws.cell(row=i, column=3).font = Font(italic=True, color="7F7F7F")
        if len(ids) == 1:
            link(ws.cell(row=i, column=8), ids[0])
        sc = {s_["criterion"]: s_ for s_ in a["scores"]}
        for j, k in enumerate(keys, 9):
            s_ = sc.get(k, {"score": None, "rationale": ""})
            cell = ws.cell(row=i, column=j, value=SCORE_MARK[s_["score"]])
            cell.alignment, cell.border, cell.fill = center, border, fill(SCORE_FILL[s_["score"]])
            cell.font = Font(bold=True, color="595959" if s_["score"] is None else "000000")
            if s_["score"] in (0, 1) and s_.get("rationale"):
                cell.comment = Comment(f"{r['criteria'][k]}: {s_['rationale']}"[:900], "Агент", width=320, height=140)
    fit(ws, range(3, 3 + len(r["assessments"])), W[:8])
    ws.freeze_panes = "C3"
    ws.auto_filter.ref = f"A2:{get_column_letter(len(cols))}{2 + len(r['assessments'])}"

    # ======================================================= 5. Методика
    ws = sheet(S_MET)
    W = [34, 42, 70]
    widths(ws, W)
    row = h(ws, 1, "Методика", 13)
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=3)
    ws.cell(row=row, column=1, value=(
        "Статическое ревью текста документа без запуска программы. Конвейер: разбор документа → нарезка требований → "
        "формальные правила → LLM (каждое требование, связи, сверка разделов, документ целиком) → контролёр выводов "
        "(цитата есть в документе, ID существуют, числа не выдуманы, критичность откалибрована) → оценки и решение. "
        "Решение: «Не принят» — есть критический дефект или ≥5 существенных; «Принят условно» — есть существенные; "
        "иначе «Принят». Q требования = Σsᵢ / (2·n) × 100; индекс документа = среднее из Q требований и оценки набора."
    )).alignment = wrap
    ws.row_dimensions[row].height = 90
    row += 2
    header(ws, row, ["Критерий", "Стандарт", "Что проверяется"])
    row += 1
    first = row
    for c_ in REQUIREMENT_CRITERIA.values():
        row = put(ws, row, [c_["name"], c_["std"], c_["question"]])
    for name, std, desc in DOCUMENT_CRITERIA.values():
        row = put(ws, row, [f"{name} (набор)", std, desc])
    fit(ws, range(first, row), W)
    row += 1
    header(ws, row, ["Шкала", "Значение", "Пояснение"])
    row += 1
    first = row
    for k, d in SEVERITIES.items():
        row = put(ws, row, [sev(k), "Критичность", d])
    for cls, d in (("Пропущено", "Нет нужной информации: значения, условия, сценария, раздела."),
                   ("Ошибочно", "Противоречие, неверный тип или единица, несогласованность разделов."),
                   ("Лишнее", "Дубль, проектное решение без обоснования, требование вне границ системы."),
                   ("Неясно", "Размытая, субъективная или непроверяемая формулировка.")):
        row = put(ws, row, [cls, "Класс дефекта", d])
    fit(ws, range(first, row), W)
    row = h(ws, row + 1, f"Отклонено контролёром ({len(rejected)}) — в журнал не вошли", 12)
    if rejected:
        header(ws, row, ["Где", "Что предлагалось", "Почему отклонено"])
        row += 1
        first = row
        for f in rejected:
            row = put(ws, row, [f"{', '.join(f['req_ids']) or 'документ'} · {f['location']}",
                                f"{defect_name(f['defect_type'])}: {f['explanation']}", f["reviewer_note"]])
        fit(ws, range(first, row), W)
    wb.save(str(path))
