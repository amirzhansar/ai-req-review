#!/usr/bin/env python3
"""Requirements Quality Review Agent — статический аудит качества требований.

Запуск одной командой: путь к файлу требований и путь к файлу отчёта.
  python review.py docs/requirements.md reports/report.pdf      # Gemini (ключ GEMINI_API_KEY в .env)
  python review.py docs/requirements.pdf reports/report.docx --also xlsx,json
  python review.py docs/requirements.md reports/report.md --provider ollama --model qwen2.5:14b
  python review.py docs/requirements.md reports/report.md --provider none   # только правила, без ИИ
Формат отчёта определяется расширением: .md, .docx, .pdf, .xlsx, .json
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

if sys.version_info < (3, 10):
    print(f"Нужен Python 3.10 или новее, сейчас {sys.version.split()[0]}. Скачайте: https://www.python.org/downloads/")
    sys.exit(2)

# Windows-консоль: кириллица без кракозябр
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def load_dotenv(path: Path = Path(".env")):
    """Минимальный загрузчик .env без внешних зависимостей."""
    for p in (path, Path(__file__).parent / ".env"):
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
            break


def pick_file() -> str:
    """Стандартное окно выбора файла (перетаскивание в консоль Windows часто не работает)."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        start = next((p for p in (Path.home() / "Downloads", Path.home() / "Загрузки", Path.home() / "Documents",
                                  Path.home()) if p.is_dir()), Path.home())
        path = filedialog.askopenfilename(
            title="Выберите файл с требованиями",
            initialdir=str(start),
            filetypes=[("Документы с требованиями (PDF, Word, Excel, Markdown, текст)",
                        "*.pdf *.docx *.xlsx *.xlsm *.md *.markdown *.txt")])
        root.destroy()
        return path or ""
    except Exception:          # нет графики (сервер, SSH) или tkinter не установлен
        return ""


def clean_path(raw: str) -> str:
    """Путь, вставленный вручную: убираем кавычки и «& '...'» (так вставляет PowerShell)."""
    s = raw.strip()
    if s.startswith("& "):
        s = s[2:].strip()
    return s.strip('"').strip("'").strip()


def open_file(path: Path) -> None:
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))            # noqa: S606
        elif sys.platform == "darwin":
            import subprocess
            subprocess.Popen(["open", str(path)])
        else:
            import subprocess
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


class _Tee:
    """Дублирует вывод консоли в файл журнала — если окно закроют, лог останется."""
    def __init__(self, stream, fh):
        self.stream, self.fh = stream, fh

    def write(self, data):
        try:
            self.stream.write(data)
        except Exception:
            pass
        self.fh.write(data.replace("\r", "\n") if "\r" in data and "повтор через" not in data else
                      ("" if "повтор через" in data else data))
        self.fh.flush()
        return len(data)

    def flush(self):
        for s_ in (self.stream, self.fh):
            try:
                s_.flush()
            except Exception:
                pass

    def isatty(self):
        return getattr(self.stream, "isatty", lambda: False)()

    def __getattr__(self, name):
        return getattr(self.stream, name)


def start_log() -> Path | None:
    from datetime import datetime
    try:
        log_dir = Path(__file__).resolve().parent / "reports" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        path = log_dir / f"run_{datetime.now():%Y-%m-%d_%H-%M-%S}.log"
        fh = open(path, "w", encoding="utf-8")
        sys.stdout = _Tee(sys.stdout, fh)
        sys.stderr = _Tee(sys.stderr, fh)
        return path
    except OSError:
        return None


def main_safe(argv=None) -> int:
    log = start_log()
    try:
        code = main(argv)
    except KeyboardInterrupt:
        print("\n[!] Остановлено пользователем.")
        code = 130
    except Exception:  # noqa: BLE001
        import traceback
        print("\n[!] Непредвиденная ошибка агента. Подробности ниже и в журнале.")
        traceback.print_exc()
        code = 3
    if log:
        print(f"\nЖурнал прогона: {log}")
    return code


def main(argv=None) -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(description="ИИ-агент статического аудита качества требований (ТЗ, SRS, BRD, user stories).")
    ap.add_argument("document", nargs="?",
                    help="Файл с требованиями: .pdf (с текстом, не скан), .docx, .xlsx, .md, .txt. "
                         "Старые .doc/.xls пересохраните в .docx/.xlsx")
    ap.add_argument("report", nargs="?", default=None,
                    help="Файл отчёта: .md, .docx, .pdf, .xlsx или .json (по умолчанию reports/<имя>_review.pdf)")
    ap.add_argument("--also", default="", help="Дополнительные форматы рядом с отчётом, например: xlsx,docx,json")
    ap.add_argument("--provider", default=os.getenv("REQ_REVIEW_PROVIDER", "gemini"),
                    help="gemini | ollama | lmstudio | openai | none (только правила). По умолчанию gemini")
    ap.add_argument("--model", default=None, help="Имя модели (по умолчанию зависит от провайдера)")
    ap.add_argument("--base-url", default=None, help="Адрес сервера для ollama/lmstudio/openai-совместимых")
    ap.add_argument("--num-ctx", type=int, default=16384, help="Окно контекста для Ollama (по умолчанию 16384)")
    ap.add_argument("--context", default=None,
                    help="Файл с целями/границами системы, если их нет в документе (нужен для оценки полноты)")
    ap.add_argument("--strict-model", action="store_true",
                    help="Не переключаться на другие модели при перегрузке (для воспроизводимого прогона)")
    ap.add_argument("--batch-size", type=int, default=8, help="Сколько требований в одном запросе к LLM")
    ap.add_argument("--no-verify", action="store_true", help="Отключить второй проход контролёра через LLM")
    ap.add_argument("-q", "--quiet", action="store_true", help="Меньше вывода")
    ap.add_argument("--open", action="store_true", help="Открыть отчёт после проверки")
    ap.add_argument("--no-setup", action="store_true", help="Не устанавливать зависимости и модели автоматически")
    args = ap.parse_args(argv)

    from req_review import bootstrap
    if not args.no_setup:
        bootstrap.ensure_packages(quiet=args.quiet)

    if not args.document:                 # запуск двойным кликом / без аргументов
        print("Выберите файл с требованиями в открывшемся окне…")
        args.document = pick_file()
        if not args.document:
            try:
                args.document = clean_path(input("Окно выбора не открылось. Вставьте путь к файлу (Ctrl+V) и нажмите Enter: "))
            except (EOFError, KeyboardInterrupt):
                return 2
        if not args.document:
            print("Файл не выбран.")
            return 2
        print(f"Файл: {args.document}")

    from req_review.parser import InputError, validate_input
    doc = Path(clean_path(args.document))
    try:
        validate_input(doc)
        from req_review.pipeline import precheck
        n = precheck(doc)
        print(f"Требований в документе: {n}")
    except InputError as e:
        print(f"\n[!] {e}")
        return 2

    prov = (args.provider or "").lower()
    if prov == "gemini" and not bootstrap.ensure_gemini_key():
        print("Ключа Gemini нет — запускаю проверку только формальными правилами (--provider none).\n")
        args.provider = "none"
    elif prov == "ollama" and not args.no_setup:
        from req_review.llm import DEFAULT_MODELS
        model = args.model or os.getenv("REQ_REVIEW_MODEL") or DEFAULT_MODELS["ollama"]
        url = args.base_url or os.getenv("OLLAMA_HOST") or "http://localhost:11434"
        if not bootstrap.ensure_ollama_model(model, url):
            print("Локальная модель недоступна — запускаю проверку только формальными правилами.\n")
            args.provider = "none"

    from req_review.llm import LLMError, make_llm
    from req_review.pipeline import run_review
    from req_review.report import SUPPORTED, write_report

    extra = Path(args.context).read_text(encoding="utf-8") if args.context else ""
    report = Path(args.report) if args.report else Path("reports") / f"{doc.stem}_review.pdf"
    if report.suffix.lower() not in SUPPORTED:
        print(f"Формат отчёта {report.suffix or '(без расширения)'} не поддерживается: {', '.join(sorted(SUPPORTED))}")
        return 2

    try:
        llm = make_llm(args.provider, args.model, args.base_url, args.num_ctx, verbose=not args.quiet)
    except LLMError as e:
        print(f"Ошибка настройки LLM: {e}")
        print("Подсказка: --provider none запустит проверку только формальными правилами.")
        return 2
    if llm is not None and args.strict_model:
        llm.strict = True

    try:
        result = run_review(doc, llm, extra, batch_size=args.batch_size, verify=not args.no_verify,
                            verbose=not args.quiet)
    except InputError as e:
        print(f"\n[!] {e}")
        return 2
    if not result["assessments"]:
        print("\n[!] В документе не найдено ни одного требования (нет пунктов с номерами вроде «ФТ-1»/«REQ-001» "
              "и предложений со словами «должен», «должна», «необходимо»). Проверьте, что выбран нужный файл.")
    files = [write_report(result, report)]
    for ext in [x.strip().lstrip(".").lower() for x in args.also.split(",") if x.strip()]:
        if f".{ext}" != report.suffix.lower():
            files.append(write_report(result, report.with_suffix(f".{ext}")))

    v = result["verdict"]
    s = v["by_severity"]
    print("\n" + "=" * 70)
    rd = result["readiness"]
    print(f"Модель: {result['meta']['model']}")
    print(f"Требований: {v['requirements_total']}   Индекс качества документа: {v['quality_index']} "
          f"(требования {v['requirements_index']}, набор {v['set_index']})")
    print(f"Замечаний: {v['findings_total']}  (критических {s['Critical']} · существенных {s['Major']} · "
          f"незначительных {s['Minor']} · наблюдений {s['Observation']});  отклонено контролёром: {v['findings_rejected']}")
    print(f"Начинать разработку: {rd['development']['answer']}.  Начинать тестирование: {rd['testing']['answer']}.")
    print(f"Заключение: {v['verdict']}")
    print("Отчёт:")
    for f in files:
        print(f"  {f}")
    if args.open:
        open_file(files[0])
    return 0 if v["verdict_level"] != "fail" else 1


if __name__ == "__main__":
    sys.exit(main_safe())
