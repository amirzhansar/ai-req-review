"""Автоподготовка окружения: зависимости, ключ API, модель Ollama.

Модуль намеренно использует только стандартную библиотеку — он запускается
до того, как установлены requests, python-docx и остальное.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# модуль для import → пакет для pip
PACKAGES = {
    "docx": "python-docx>=1.1",
    "openpyxl": "openpyxl>=3.1",
    "pypdf": "pypdf>=4.0",
    "pdfplumber": "pdfplumber>=0.11",
    "reportlab": "reportlab>=4.0",
    "requests": "requests>=2.31",
}


def ensure_packages(quiet: bool = False) -> None:
    missing = [pkg for mod, pkg in PACKAGES.items() if importlib.util.find_spec(mod) is None]
    if not missing:
        return
    print(f"Устанавливаю недостающие библиотеки: {', '.join(missing)}")
    base = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check"]
    if quiet:
        base.append("-q")
    attempts = [base + missing, base + ["--user"] + missing, base + ["--break-system-packages"] + missing]
    for cmd in attempts:
        if subprocess.call(cmd) == 0:
            importlib.invalidate_caches()
            still = [pkg for mod, pkg in PACKAGES.items() if importlib.util.find_spec(mod) is None]
            if not still:
                print("Библиотеки установлены.\n")
                return
            # --user ставит в каталог, которого может не быть в sys.path текущего процесса
            import site
            try:
                user_site = site.getusersitepackages()
                if user_site not in sys.path:
                    sys.path.append(user_site)
                    importlib.invalidate_caches()
                if all(importlib.util.find_spec(m) for m in PACKAGES):
                    print("Библиотеки установлены.\n")
                    return
            except Exception:
                pass
    print("\nНе удалось установить библиотеки автоматически. Выполните вручную:\n"
          f"  {sys.executable} -m pip install -r requirements.txt")
    sys.exit(3)


def save_env(key: str, value: str) -> None:
    env = ROOT / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    lines = [ln for ln in lines if not ln.strip().startswith(f"{key}=")]
    lines.append(f"{key}={value}")
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")


def mask(key: str) -> str:
    return f"{key[:4]}…{key[-4:]}" if len(key) > 10 else "…"


def check_gemini_key(key: str) -> tuple[bool | None, str]:
    """Проверяет ключ коротким запросом к Google (список моделей, без расхода квоты на генерацию).
    True — ключ рабочий; False — Google отклонил ключ; None — проверить не удалось (нет сети)."""
    if not key or len(key) < 20 or " " in key:
        return False, "это не похоже на ключ API (слишком короткий или с пробелами)"
    url = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1&key=" + urllib.parse.quote(key)
    try:
        with urllib.request.urlopen(url, timeout=15):
            return True, ""
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8", "replace"))
            msg = body.get("error", {}).get("message", "")
        except Exception:
            msg = ""
        if e.code in (400, 401, 403):
            hint = ""
            if not key.startswith("AIza"):
                hint = " Ключ Gemini из Google AI Studio обычно начинается с «AIza»."
            return False, f"Google отклонил ключ (HTTP {e.code}: {msg or 'ключ неверный или отключён'}).{hint}"
        if e.code == 429:
            return True, ""            # ключ рабочий, просто лимит
        return None, f"HTTP {e.code}"
    except (urllib.error.URLError, OSError) as e:
        return None, f"нет связи с Google ({e})"


def _read_key(prompt: str) -> str:
    """Ввод ключа без показа на экране. После ввода показываем, сколько символов получено,
    чтобы было видно, что вставка сработала."""
    try:
        import getpass
        raw = getpass.getpass(prompt)
    except (EOFError, KeyboardInterrupt):
        return ""
    except Exception:
        try:
            raw = input(prompt)
        except (EOFError, KeyboardInterrupt):
            return ""
    if "\x16" in raw:          # старая консоль Windows: Ctrl+V пришёл как символ, а не как вставка
        print("  ! Похоже, Ctrl+V в этом окне не вставляет текст. Вставьте ключ ПРАВОЙ кнопкой мыши и нажмите Enter.")
        return _read_key(prompt)
    key = "".join(ch for ch in raw if ch.isprintable()).strip().strip('"').strip("'")
    if key:
        print(f"  Получено {len(key)} символов: {mask(key)}")
    return key


def ask_gemini_key(reason: str = "") -> str:
    """Спрашивает ключ, проверяет его у Google и сохраняет в .env только рабочий. '' — пользователь отказался."""
    if not sys.stdin or not sys.stdin.isatty():
        return ""
    if reason:
        print(reason)
    print("Получить ключ бесплатно: https://aistudio.google.com/apikey  (кнопка «Create API key»)")
    for attempt in range(3):
        print("Вставьте ключ (правой кнопкой мыши или Ctrl+V) и нажмите Enter.")
        print("Символы НЕ отображаются при вводе — так задумано, ключ вводится. Enter без ключа — проверка без ИИ.")
        key = _read_key("Ключ: ")
        if not key:
            return ""
        ok, msg = check_gemini_key(key)
        if ok is False:
            print(f"  ✗ Ключ {mask(key)} не подошёл: {msg}")
            if attempt < 2:
                print("  Попробуйте ещё раз — скопируйте ключ целиком из AI Studio.")
            continue
        if ok is None:
            print(f"  ! Не удалось проверить ключ ({msg}) — сохраняю как есть.")
        else:
            print(f"  ✓ Ключ {mask(key)} работает.")
        os.environ["GEMINI_API_KEY"] = key
        save_env("GEMINI_API_KEY", key)
        print(f"  Ключ сохранён в {ROOT / '.env'} — в следующий раз вводить не нужно.\n")
        return key
    print("  Ключ так и не подошёл — продолжаю без ИИ.")
    return ""


def ensure_gemini_key() -> bool:
    """Ключ есть и рабочий → True. Нет или не работает → спрашиваем новый. False — работаем без ИИ."""
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if key:
        ok, msg = check_gemini_key(key)
        if ok is not False:
            if ok is None:
                print(f"! Не удалось проверить ключ Gemini ({msg}). Пробую работать с ним.")
            return True
        return bool(ask_gemini_key(f"[!] Сохранённый ключ Gemini {mask(key)} не работает: {msg}"))
    return bool(ask_gemini_key("Не найден ключ Gemini API."))


def ensure_ollama_model(model: str, base_url: str) -> bool:
    """Проверяет, что Ollama запущена и модель скачана; если модели нет — скачивает (ollama pull)."""
    base_url = base_url.rstrip("/")
    try:
        with urllib.request.urlopen(f"{base_url}/api/tags", timeout=5) as r:
            tags = json.load(r)
    except (urllib.error.URLError, OSError):
        exe = shutil.which("ollama")
        if not exe:
            print("Ollama не установлена. Скачайте: https://ollama.com/download , установите и запустите снова.")
            return False
        print("Запускаю Ollama…")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
        import time
        for _ in range(20):
            time.sleep(1)
            try:
                with urllib.request.urlopen(f"{base_url}/api/tags", timeout=3) as r:
                    tags = json.load(r)
                break
            except (urllib.error.URLError, OSError):
                continue
        else:
            print(f"Ollama не отвечает на {base_url}. Запустите приложение Ollama вручную.")
            return False

    names = {m.get("name", "") for m in tags.get("models", [])}
    want = model if ":" in model else f"{model}:latest"
    if model in names or want in names:
        return True

    print(f"Модель {model} не скачана — скачиваю (это один раз, несколько ГБ)…")
    exe = shutil.which("ollama")
    if exe:
        return subprocess.call([exe, "pull", model]) == 0
    # без CLI — через API
    req = urllib.request.Request(f"{base_url}/api/pull", data=json.dumps({"name": model}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=None) as r:
            last = ""
            for line in r:
                st = json.loads(line).get("status", "")
                if st != last:
                    print(f"  {st}")
                    last = st
        return True
    except (urllib.error.URLError, OSError) as e:
        print(f"Не удалось скачать модель: {e}")
        return False
