"""Document Parser: DOCX / PDF / XLSX / TXT / MD → список блоков с местоположением."""
from __future__ import annotations

import re
from pathlib import Path

from .models import Block

HEADING_NUM_RE = re.compile(r"^\s*(\d+(\.\d+){0,4})\.?\s+[А-ЯA-ZЁ]")


SUPPORTED_INPUT = {".pdf": "PDF", ".docx": "Word", ".xlsx": "Excel", ".xlsm": "Excel", ".md": "Markdown",
                   ".markdown": "Markdown", ".txt": "текст"}
SUPPORTED_HINT = "PDF, DOCX (Word), XLSX (Excel), MD (Markdown), TXT"
CONVERT_HINT = {
    ".doc": "Это старый формат Word. Откройте файл в Word → «Файл → Сохранить как» → «Документ Word (*.docx)».",
    ".xls": "Это старый формат Excel. Откройте файл в Excel → «Файл → Сохранить как» → «Книга Excel (*.xlsx)».",
    ".rtf": "Откройте файл в Word и сохраните как «Документ Word (*.docx)».",
    ".odt": "Откройте файл в LibreOffice/Word и сохраните как DOCX.",
    ".ods": "Откройте файл в LibreOffice/Excel и сохраните как XLSX.",
    ".pages": "Экспортируйте документ из Pages в Word (DOCX) или PDF.",
    ".html": "Сохраните страницу как PDF (Печать → «Сохранить как PDF») или скопируйте текст в TXT.",
    ".htm": "Сохраните страницу как PDF (Печать → «Сохранить как PDF») или скопируйте текст в TXT.",
}


class InputError(Exception):
    """Понятная пользователю ошибка входного файла (без трассировки Python)."""


def validate_input(path: str | Path) -> Path:
    """Проверяет файл до разбора: существует, не пустой, формат поддерживается, содержимое соответствует расширению."""
    path = Path(path)
    if not path.exists():
        raise InputError(f"Файл не найден: {path}\nПроверьте путь: файл могли переместить или переименовать.")
    if path.is_dir():
        raise InputError(f"Указана папка, а не файл: {path}\nВыберите сам документ с требованиями.")
    ext = path.suffix.lower()
    if ext not in SUPPORTED_INPUT:
        hint = CONVERT_HINT.get(ext, "")
        raise InputError(f"Формат «{ext or 'без расширения'}» не поддерживается.\n"
                         f"Поддерживаются: {SUPPORTED_HINT}." + (f"\n{hint}" if hint else ""))
    size = path.stat().st_size
    if size == 0:
        raise InputError(
            f"Файл пустой (0 байт): {path.name}\n"
            "Так бывает, если документ создан через «Создать → Документ Word/Excel» и ни разу не сохранён "
            "с содержимым. Откройте файл, вставьте текст требований, сохраните и запустите проверку снова.")
    try:
        with open(path, "rb") as fh:
            head = fh.read(8)
    except PermissionError:
        raise InputError(f"Нет доступа к файлу: {path.name}\nВозможно, он открыт в другой программе — закройте её.")

    is_zip, is_ole, is_pdf = head.startswith(b"PK\x03\x04"), head.startswith(b"\xd0\xcf\x11\xe0"), head.startswith(b"%PDF")
    if ext in (".docx", ".xlsx", ".xlsm"):
        kind = "Word" if ext == ".docx" else "Excel"
        if is_ole:
            raise InputError(
                f"Файл «{path.name}» на самом деле в старом формате {'.doc' if kind == 'Word' else '.xls'} "
                f"(или защищён паролем), хотя расширение {ext}.\n"
                f"Откройте его в {kind} → «Файл → Сохранить как» → {'«Документ Word (*.docx)»' if kind == 'Word' else '«Книга Excel (*.xlsx)»'}. "
                "Если файл защищён паролем — снимите защиту.")
        if is_pdf:
            raise InputError(f"Файл «{path.name}» на самом деле PDF. Переименуйте его в «{path.stem}.pdf».")
        if not is_zip:
            raise InputError(
                f"Файл «{path.name}» повреждён или это не документ {kind}, хотя расширение {ext}.\n"
                f"Откройте его в {kind} и сохраните заново как {ext}.")
        import zipfile
        try:
            names = set(zipfile.ZipFile(path).namelist())
        except zipfile.BadZipFile:
            raise InputError(f"Файл «{path.name}» повреждён. Откройте его в {kind} и сохраните заново.")
        if ext == ".docx" and "word/document.xml" not in names:
            other = " Похоже, это книга Excel — переименуйте в .xlsx." if "xl/workbook.xml" in names else ""
            raise InputError(f"Файл «{path.name}» — не документ Word.{other}")
        if ext in (".xlsx", ".xlsm") and "xl/workbook.xml" not in names:
            other = " Похоже, это документ Word — переименуйте в .docx." if "word/document.xml" in names else ""
            raise InputError(f"Файл «{path.name}» — не книга Excel.{other}")
    elif ext == ".pdf":
        if not is_pdf:
            what = " Похоже, это документ Word/Excel — проверьте расширение." if (is_zip or is_ole) else ""
            raise InputError(f"Файл «{path.name}» — не PDF, хотя расширение .pdf.{what}")
    else:
        if is_zip or is_ole or is_pdf or b"\x00" in head:
            raise InputError(f"Файл «{path.name}» — двоичный (Word/Excel/PDF), а не текст, хотя расширение {ext}.\n"
                             "Укажите правильное расширение файла.")
    return path


def looks_like_pip_requirements(text: str) -> bool:
    lines = [l.strip() for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]
    pkg = re.compile(r"^[A-Za-z0-9_.\-\[\]]+\s*(==|>=|<=|~=|>|<|!=)?\s*[\w.*]*\s*(;.*)?$")
    return bool(lines) and sum(1 for l in lines if pkg.match(l)) / len(lines) >= 0.8


def parse_document(path: str | Path) -> list[Block]:
    path = validate_input(path)
    ext = path.suffix.lower()
    try:
        if ext == ".docx":
            blocks = _parse_docx(path)
        elif ext == ".pdf":
            blocks = _parse_pdf(path)
        elif ext in (".xlsx", ".xlsm"):
            blocks = _parse_xlsx(path)
        else:
            raw = path.read_bytes()
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1251", errors="replace")      # текст из старого Блокнота Windows
            blocks = _parse_text(text)
    except InputError:
        raise
    except Exception as e:  # noqa: BLE001
        msg = str(e).lower()
        if "encrypt" in msg or "password" in msg:
            raise InputError(f"Файл «{path.name}» защищён паролем. Снимите защиту и сохраните файл заново.")
        raise InputError(f"Не удалось прочитать «{path.name}»: {type(e).__name__}: {e}\n"
                         "Откройте файл в исходной программе и сохраните заново; если не поможет — сохраните как PDF.")

    text_len = sum(len(b.text) for b in blocks)
    if text_len < 20:
        if ext == ".pdf":
            raise InputError(f"В PDF «{path.name}» нет текста — похоже, это скан или картинки.\n"
                             "Нужен PDF с текстовым слоем: сохраните исходный документ в PDF заново или "
                             "распознайте скан (OCR), например в Adobe Acrobat или Word.")
        raise InputError(f"В файле «{path.name}» нет текста. Проверьте, что это нужный документ с требованиями.")
    return blocks


# --------------------------------------------------------------------- DOCX
def _parse_docx(path: Path) -> list[Block]:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(str(path))
    blocks: list[Block] = []
    heading = ""
    p_no = 0
    t_no = 0

    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, d)
            text = p.text.strip()
            if not text:
                continue
            p_no += 1
            style = (p.style.name or "").lower() if p.style is not None else ""
            level = 0
            if style.startswith("heading") or style.startswith("заголовок") or style == "title":
                m = re.search(r"(\d+)", style)
                level = int(m.group(1)) if m else 1
            if level:
                heading = text
                blocks.append(Block(text, f"абз. {p_no}", heading, True, level))
            else:
                blocks.append(Block(text, f"абз. {p_no}", heading))
        elif tag == "tbl":
            t_no += 1
            table = Table(child, d)
            rows = [[c.text.strip() for c in row.cells] for row in table.rows]
            _add_table(blocks, rows, t_no, heading, lambda r_i: f"табл. {t_no}, строка {r_i}")
    return blocks


# ---------------------------------------------------------------------- PDF
def _parse_pdf(path: Path) -> list[Block]:
    try:
        import pdfplumber
    except ImportError:
        return _parse_pdf_pypdf(path)
    blocks: list[Block] = []
    heading = ""
    with pdfplumber.open(str(path)) as pdf:
        for pg_i, page in enumerate(pdf.pages, 1):
            tables = page.find_tables()
            bboxes = [t.bbox for t in tables]

            def outside(obj, bboxes=bboxes):
                x0, top, x1, bottom = obj["x0"], obj["top"], obj["x1"], obj["bottom"]
                return not any(b[0] <= x0 and x1 <= b[2] and b[1] <= top and bottom <= b[3] for b in bboxes)

            # строки текста вне таблиц + таблицы, упорядоченные по вертикали
            src = page.filter(outside) if bboxes else page
            events = [(ln["top"], "line", ln["text"]) for ln in src.extract_text_lines()]
            events += [(t.bbox[1], "table", t_i) for t_i, t in enumerate(tables, 1)]
            events.sort(key=lambda e: e[0])

            items = []
            buf_lines: list[str] = []

            def flush():
                for para in _split_paragraphs("\n".join(buf_lines)):
                    items.append(("text", para))
                buf_lines.clear()

            for _, kind, payload in events:
                if kind == "line":
                    buf_lines.append(payload)
                    continue
                flush()
                t = tables[payload - 1]
                rows = [[re.sub(r"\s+", " ", c or "").strip() for c in row] for row in t.extract()]
                items.append(("table", (rows, payload)))
            flush()
            for kind, payload in items:
                if kind == "text":
                    is_h = _looks_like_heading(payload)
                    if is_h:
                        heading = payload
                    blocks.append(Block(payload, f"стр. {pg_i}", heading, is_h, 1 if is_h else 0))
                else:
                    rows, t_i = payload
                    t_global = sum(1 for b in blocks if b.is_table_header) + 1
                    _add_table(blocks, rows, t_global, heading,
                               lambda r_i, pg=pg_i, ti=t_i: f"стр. {pg}, табл. {ti}, строка {r_i}")
    return blocks


def _parse_pdf_pypdf(path: Path) -> list[Block]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    blocks: list[Block] = []
    heading = ""
    for pg_i, page in enumerate(reader.pages, 1):
        text = page.extract_text() or ""
        for para in _split_paragraphs(text):
            is_h = _looks_like_heading(para)
            if is_h:
                heading = para
            blocks.append(Block(para, f"стр. {pg_i}", heading, is_h, 1 if is_h else 0))
    return blocks


# --------------------------------------------------------------------- XLSX
def _parse_xlsx(path: Path) -> list[Block]:
    import openpyxl

    wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    blocks: list[Block] = []
    for t_i, ws in enumerate(wb.worksheets, 1):
        rows, nums = [], []
        for r_i, row in enumerate(ws.iter_rows(values_only=True), 1):
            vals = [str(v).strip() if v is not None else "" for v in row]
            if any(vals):
                rows.append(vals)
                nums.append(r_i)
        blocks.append(Block(ws.title, f"лист {ws.title}", ws.title, True, 1))
        _add_table(blocks, rows, t_i, ws.title, lambda i, n=nums, w=ws.title: f"{w}!строка {n[i - 1]}")
    return blocks


# ---------------------------------------------------------------------- TXT
def _parse_text(text: str) -> list[Block]:
    blocks: list[Block] = []
    heading = ""
    t_no = 0
    header: list[str] = []
    in_table = False
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        loc = f"строка {line_no}"
        if line.startswith("```"):
            in_table = False
            continue
        # markdown-таблица
        if line.startswith("|"):
            cells = [re.sub(r"\*\*|__|`", "", c).strip() for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c) and any(cells):
                # разделитель: предыдущая строка была заголовком таблицы
                if blocks and blocks[-1].table and not in_table:
                    blocks[-1].is_table_header = True
                    header = blocks[-1].cells
                    in_table = True
                continue
            if not in_table:
                t_no += 1
                header = []
            if not any(cells):
                continue                        # пустая строка таблицы («| | | |»)
            blocks.append(Block(" | ".join(c for c in cells if c), loc, heading, table=t_no,
                                cells=cells, header=header if in_table else []))
            continue
        in_table = False
        line = re.sub(r"^>\s?", "", line)
        line = re.sub(r"^[*+-]\s+", "", line)
        line = re.sub(r"\*\*|__|`", "", line).strip()
        if not line or re.fullmatch(r"-{3,}", line):
            continue
        md = re.match(r"^(#{1,6})\s+(.*)", line)
        if md:
            heading = md.group(2).strip()
            blocks.append(Block(heading, loc, heading, True, len(md.group(1))))
            continue
        if _looks_like_heading(line):
            heading = line
            blocks.append(Block(line, loc, heading, True, 1))
            continue
        blocks.append(Block(line, loc, heading))
    return blocks


def _add_table(blocks: list[Block], rows: list[list[str]], t_no: int, heading: str, loc) -> None:
    """Первая строка — заголовок, остальные — строки с привязкой к заголовку."""
    rows = [r for r in rows if r]
    if not rows:
        return
    header = rows[0]
    blocks.append(Block(" | ".join(c for c in header if c), loc(1), heading, table=t_no, cells=header,
                        is_table_header=True))
    for r_i, cells in enumerate(rows[1:], 2):
        if not any(cells):
            continue
        dedup = []
        for c in cells:          # объединённые ячейки DOCX дублируются
            dedup.append("" if dedup and c and c == dedup[-1] else c)
        blocks.append(Block(" | ".join(c for c in dedup if c), loc(r_i), heading, table=t_no,
                            cells=cells, header=header))


def _split_paragraphs(text: str) -> list[str]:
    """PDF рвёт строки; склеиваем строки в абзацы, но не трогаем строки с ID требований."""
    out: list[str] = []
    buf = ""
    for line in text.splitlines():
        s = line.strip()
        if not s:
            if buf:
                out.append(buf)
                buf = ""
            continue
        starts_new = bool(re.match(r"^([A-ZА-ЯЁ]{2,8}[-_ ]?\d|\d+(\.\d+)*[.)]\s|\d+\.\d+(\.\d+)*\s+[А-ЯЁA-Z]|[•\-–*\uf0b7\u25aa\u25cf]\s?)", s))
        if buf and (starts_new or buf.endswith((".", ":", ";")) or _looks_like_heading(buf)):
            out.append(buf)
            buf = re.sub(r"^[\uf0b7\u25aa\u25cf•]\s*", "", s)
        else:
            buf = f"{buf} {s}".strip()
    if buf:
        out.append(buf)
    return out


def _looks_like_heading(line: str) -> bool:
    if len(line) > 90 or line.endswith((".", ";", ",")):
        return False
    if re.search(r"\bдолж(ен|на|но|ны)\b|\bshall\b|\bmust\b", line, re.I):
        return False
    return bool(HEADING_NUM_RE.match(line))


def full_text(blocks: list[Block]) -> str:
    return "\n".join(b.text for b in blocks)
