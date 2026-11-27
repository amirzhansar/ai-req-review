"""LLM-провайдеры: Gemini (облако), Ollama (локальная модель на VRAM/RAM),
любой OpenAI-совместимый сервер (LM Studio, vLLM, OpenAI).

Устойчивость (как в ai-autotest-gen):
  1. Модель перегружена (429 / 5xx / таймаут) → ждём 10, 20, 40 сек с таймером и повторяем.
  2. Не помогло → пробуем другие доступные модели (Gemini: Flash-модели аккаунта,
     Ollama: другие скачанные модели, от меньшей к большей).
  3. Модель снята с поддержки (404) → переключаемся на рекомендованную и запоминаем в .env.
  4. Неверный ключ → спрашиваем новый (в интерактивном режиме).
  5. Всё занято → спрашиваем «Попробовать ещё раз?»; без терминала — эта часть
     анализа выполняется формальными правилами, прогон не падает.
Модель, которая ответила, закрепляется до конца прогона, чтобы не ждать заново на каждом запросе.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time

import requests

DEFAULT_MODELS = {
    "gemini": "gemini-3.5-flash",
    "ollama": "qwen2.5:14b",
    "openai": "gpt-4o-mini",
}

RETRY_WAITS = [10, 20, 40]          # секунды между повторами, если ИИ перегружен


class LLMError(RuntimeError):
    """Окончательная ошибка: анализатор переходит на формальные правила для этой части."""


class Retryable(Exception):
    """Временная проблема: перегрузка, лимит, таймаут — имеет смысл подождать."""


class ModelGone(Exception):
    """Модель недоступна (снята, не скачана, не помещается в память) — нужна другая модель."""
    def __init__(self, msg, suggested: str | None = None):
        super().__init__(msg)
        self.suggested = suggested


class QuotaExhausted(Exception):
    """Дневная квота модели исчерпана — ждать бессмысленно, нужна другая модель (в .env не запоминаем)."""


class BadKey(Exception):
    pass


class AIBusy(Exception):
    pass


def _interactive() -> bool:
    try:
        return bool(sys.stdin and sys.stdin.isatty())
    except (AttributeError, ValueError):
        return False


def _yes(question: str) -> bool:
    try:
        return input(question).strip().lower() in ("", "y", "yes", "д", "да")
    except (EOFError, KeyboardInterrupt):
        return False


def wait_with_timer(seconds: int, reason: str) -> None:
    """Обратный отсчёт в одной строке. Причина печатается один раз отдельной строкой — длинный текст
    не переносится и не ломает таймер."""
    print(f"   ⏳ {reason}")
    for left in range(seconds, 0, -1):
        print(f"\r      повтор через {left:2d} с   ", end="", flush=True)
        time.sleep(1)
    print("\r" + " " * 30 + "\r", end="", flush=True)


class BaseLLM:
    name = "base"

    def __init__(self, model: str, temperature: float = 0.1, timeout: int = 300, retries: int = 3, verbose=False):
        self.model = model
        self.temperature = temperature
        self.timeout = timeout
        self.retries = retries          # повторы при невалидном JSON
        self.verbose = verbose
        self.calls = 0
        self.waits = list(RETRY_WAITS)
        self.exhausted = False          # все модели отказали — дальше в этом прогоне не ждём
        self.used: dict[str, int] = {}  # модель → успешные ответы (для паспорта прогона)
        self.strict = False             # True — без перехода на другие модели (воспроизводимость)
        self.min_interval = 0.0         # минимальная пауза между запросами, с
        self._last_call = 0.0

    # --- переопределяется провайдерами
    def _call(self, model: str, system: str, user: str) -> str:  # pragma: no cover
        raise NotImplementedError

    def _fallback_models(self) -> list[str]:
        return []

    def _on_bad_key(self) -> bool:
        return False

    def _on_model_gone(self, old: str, new: str) -> None:
        pass

    # --- общая устойчивая логика
    def _try_model(self, model: str, system: str, user: str, waits: list[int]) -> str:
        """Один модель: первый вызов + повторы с ожиданием. Пробрасывает Retryable, если все попытки исчерпаны."""
        last: Exception | None = None
        for i, wait in enumerate([0] + waits):
            if wait:
                wait_with_timer(wait, f"{model}: {last}")
            try:
                gap = self.min_interval - (time.time() - self._last_call)
                if gap > 0:
                    time.sleep(gap)
                self._last_call = time.time()
                self.calls += 1
                out = self._call(model, system, user)
                self.used[model] = self.used.get(model, 0) + 1
                return out
            except Retryable as e:
                last = e
        raise Retryable(str(last))

    def _resilient(self, system: str, user: str) -> str:
        tried: set[str] = set()
        # 1. основная модель (если её сняли — переключаемся на рекомендованную)
        while True:
            model = self.model
            tried.add(model)
            try:
                return self._try_model(model, system, user, self.waits)
            except Retryable:
                break
            except QuotaExhausted as e:
                print(f"   {model}: {e} — пробую другие модели.")
                break
            except BadKey:
                if self._on_bad_key():
                    continue
                raise LLMError(f"{self.name}: ключ API не подходит (неверный или отключён)")
            except ModelGone as e:
                if self.strict:
                    raise LLMError(f"{self.name}: модель {model} недоступна ({e}); режим --strict-model")
                new = e.suggested if e.suggested and e.suggested not in tried else \
                    next((m for m in self._fallback_models() if m not in tried), None)
                if not new:
                    break
                print(f"   Модель {model} недоступна ({e}), переключаюсь на {new}...")
                self._on_model_gone(model, new)
                self.model = new
                continue

        # 2. запасные модели: по одной попытке, без долгого ожидания
        for alt in ([] if self.strict else self._fallback_models()):
            if alt in tried:
                continue
            tried.add(alt)
            print(f"   Пробую другую модель: {alt}...")
            try:
                out = self._try_model(alt, system, user, [])
            except (Retryable, ModelGone, QuotaExhausted):
                continue
            print(f"   {alt} ответила — использую её до конца проверки.")
            self.model = alt          # закрепляем, чтобы не ждать заново на каждом запросе
            return out
        raise AIBusy(f"{self.name}: все модели отказали — перегрузка или закончилась бесплатная квота. "
                     f"Подождите 1–2 минуты (лимит в минуту) или до завтра (дневная квота)")

    def _raw(self, system: str, user: str) -> str:
        if self.exhausted:
            raise LLMError(f"{self.name}: модели недоступны в этом прогоне")
        while True:
            try:
                return self._resilient(system, user)
            except AIBusy as e:
                print(f"\n[!] {e}.")
                if _interactive() and _yes("Попробовать ещё раз? Уже готовые результаты сохранены. [Y/n]: "):
                    continue
                self.exhausted = True
                print("   Оставшаяся часть проверки будет выполнена формальными правилами.")
                raise LLMError(str(e))

    def ask_json(self, system: str, user: str) -> dict:
        last_err = None
        for attempt in range(1, self.retries + 1):
            raw = self._raw(system, user)           # LLMError пробрасывается сразу — ждать уже бессмысленно
            try:
                return parse_json(raw)
            except ValueError as e:
                last_err = e
                if self.verbose:
                    print(f"  [llm] невалидный JSON (попытка {attempt}): {e}")
                user = user + "\n\nВерни ТОЛЬКО валидный JSON по схеме, без пояснений и markdown."
        raise LLMError(f"{self.name}: не удалось получить валидный JSON: {last_err}")


def _post(url: str, timeout: int, **kw) -> requests.Response:
    try:
        return requests.post(url, timeout=timeout, **kw)
    except requests.Timeout:
        raise Retryable("нет ответа за отведённое время (таймаут)")
    except requests.ConnectionError:
        raise Retryable("нет соединения с сервером (проверьте интернет)")


# ===================================================================== Gemini
class GeminiLLM(BaseLLM):
    name = "gemini"
    API = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(self, model=None, api_key=None, **kw):
        super().__init__(model or os.getenv("REQ_REVIEW_MODEL") or DEFAULT_MODELS["gemini"], **kw)
        self.api_key = api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not self.api_key:
            raise LLMError("Не найден ключ: задайте GEMINI_API_KEY (или GOOGLE_API_KEY) в окружении или .env")
        self._flash_cache: list[str] | None = None
        # бесплатный тариф ограничивает запросы в минуту: не шлём их чаще, чем раз в N секунд
        self.min_interval = float(os.getenv("REQ_REVIEW_MIN_INTERVAL", "5"))

    def _call(self, model, system, user):
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": self.temperature, "responseMimeType": "application/json"},
        }
        r = _post(f"{self.API}/models/{model}:generateContent", self.timeout,
                  params={"key": self.api_key}, json=body)
        code, text = r.status_code, r.text
        if code == 429:
            if re.search(r"per ?day|PerDay|daily", text, re.I):
                raise QuotaExhausted("дневная квота бесплатного тарифа исчерпана (429)")
            raise Retryable("лимит запросов в минуту бесплатного тарифа (429)")
        if code == 503:
            raise Retryable("сервер Google перегружен (503)")
        if code >= 500:
            raise Retryable(f"ошибка на стороне Google ({code})")
        if code in (401, 403) or (code == 400 and re.search(r"api.?key|API_KEY", text, re.I)):
            try:
                msg = json.loads(text).get("error", {}).get("message", "")
            except (ValueError, AttributeError):
                msg = text[:120]
            raise BadKey(msg or f"HTTP {code}")
        if code == 404:
            m = re.search(r"models/([\w.\-]+)", text.split("use", 1)[-1]) if "use" in text else None
            raise ModelGone("HTTP 404", m.group(1) if m and m.group(1) != model else None)
        if code >= 400:
            raise LLMError(f"HTTP {code}: {text[:300]}")
        data = r.json()
        try:
            return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError):
            # заблокировано фильтром или пустой ответ — пусть попробует другая модель
            raise Retryable(f"пустой ответ ({str(data.get('promptFeedback') or data)[:120]})")

    def _fallback_models(self) -> list[str]:
        """Flash-модели, доступные аккаунту: сначала стабильные полные, потом preview, потом lite."""
        if self._flash_cache is None:
            try:
                r = requests.get(f"{self.API}/models", params={"key": self.api_key, "pageSize": 200}, timeout=20)
                names = [m["name"].removeprefix("models/") for m in r.json().get("models", [])
                         if "generateContent" in m.get("supportedGenerationMethods", ["generateContent"])]
            except Exception:
                names = []
            flash = [n for n in names if "flash" in n
                     and not any(x in n for x in ("image", "tts", "audio", "live", "embedding", "exp", "omni"))]
            self._flash_cache = sorted(flash, key=lambda n: ("lite" in n, "preview" in n, [-ord(c) for c in n]))
        return self._flash_cache

    def _on_bad_key(self) -> bool:
        from .bootstrap import ask_gemini_key
        key = ask_gemini_key("\n[!] Google отклонил ключ Gemini (неверный или отключён).")
        if not key:
            return False
        self.api_key = key
        self._flash_cache = None
        return True

    def _on_model_gone(self, old, new):
        from .bootstrap import save_env
        save_env("REQ_REVIEW_MODEL", new)     # модель сняли — запоминаем замену навсегда


# ===================================================================== Ollama
class OllamaLLM(BaseLLM):
    """Локальная модель через Ollama. Модель грузится в VRAM, а если не влезает —
    Ollama сама переносит часть слоёв в RAM (работает, но медленнее).
    Если модели не хватает памяти — пробуем другие скачанные модели, от меньшей к большей."""
    name = "ollama"

    def __init__(self, model=None, base_url=None, num_ctx: int = 16384, **kw):
        kw.setdefault("timeout", 900)
        super().__init__(model or os.getenv("REQ_REVIEW_MODEL") or DEFAULT_MODELS["ollama"], **kw)
        self.base_url = (base_url or os.getenv("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
        # ВАЖНО: по умолчанию у Ollama маленькое окно контекста, длинный промпт молча обрезается
        self.num_ctx = num_ctx
        self.waits = [5, 15, 30]

    def _call(self, model, system, user):
        body = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "format": "json",
            "stream": False,
            "options": {"temperature": self.temperature, "num_ctx": self.num_ctx},
        }
        r = _post(f"{self.base_url}/api/chat", self.timeout, json=body)
        text = r.text
        if r.status_code == 404:
            raise ModelGone("модель не скачана")
        if re.search(r"memory|out of memory|CUDA error|insufficient|too large", text, re.I) and r.status_code >= 400:
            raise ModelGone("не хватает памяти (VRAM/RAM)")
        if r.status_code in (429, 503) or r.status_code >= 500:
            raise Retryable(f"HTTP {r.status_code}")
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {text[:300]}")
        return r.json().get("message", {}).get("content", "")

    def _fallback_models(self) -> list[str]:
        try:
            models = requests.get(f"{self.base_url}/api/tags", timeout=10).json().get("models", [])
        except Exception:
            return []
        models = [m for m in models if not re.search(r"embed|bge|nomic|minilm", m.get("name", ""), re.I)]
        return [m["name"] for m in sorted(models, key=lambda m: m.get("size", 0))]


# ========================================================== OpenAI-совместимые
class OpenAICompatLLM(BaseLLM):
    """LM Studio (http://localhost:1234/v1), vLLM, OpenAI и любой совместимый сервер."""
    name = "openai"

    def __init__(self, model=None, base_url=None, api_key=None, **kw):
        super().__init__(model or os.getenv("REQ_REVIEW_MODEL") or DEFAULT_MODELS["openai"], **kw)
        self.base_url = (base_url or os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.api_key = api_key or os.getenv("OPENAI_API_KEY") or "not-needed"
        self.json_mode = True
        extra = os.getenv("REQ_REVIEW_FALLBACK_MODELS", "")
        self._fallbacks = [m.strip() for m in extra.split(",") if m.strip()]

    def _call(self, model, system, user):
        body = {
            "model": model,
            "temperature": self.temperature,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        hdr = {"Authorization": f"Bearer {self.api_key}"}
        r = _post(f"{self.base_url}/chat/completions", self.timeout, json=body, headers=hdr)
        if r.status_code == 400 and "response_format" in r.text and self.json_mode:
            self.json_mode = False               # не все локальные серверы поддерживают json-режим
            return self._call(model, system, user)
        if r.status_code == 429 or r.status_code >= 500:
            raise Retryable(f"HTTP {r.status_code}")
        if r.status_code in (401, 403):
            raise BadKey(r.text)
        if r.status_code == 404:
            raise ModelGone("HTTP 404")
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:300]}")
        return r.json()["choices"][0]["message"]["content"]

    def _fallback_models(self) -> list[str]:
        if self._fallbacks:
            return self._fallbacks
        try:      # LM Studio и vLLM отдают список загруженных моделей
            r = requests.get(f"{self.base_url}/models", headers={"Authorization": f"Bearer {self.api_key}"}, timeout=10)
            return [m["id"] for m in r.json().get("data", [])]
        except Exception:
            return []


def make_llm(provider: str | None, model: str | None = None, base_url: str | None = None,
             num_ctx: int = 16384, verbose: bool = False) -> BaseLLM | None:
    provider = (provider or "none").lower()
    if provider in ("none", "rules", "off"):
        return None
    if provider == "gemini":
        return GeminiLLM(model=model, verbose=verbose)
    if provider == "ollama":
        return OllamaLLM(model=model, base_url=base_url, num_ctx=num_ctx, verbose=verbose)
    if provider in ("openai", "lmstudio", "openai-compatible"):
        if provider == "lmstudio" and not base_url:
            base_url = "http://localhost:1234/v1"
        return OpenAICompatLLM(model=model, base_url=base_url, verbose=verbose)
    raise LLMError(f"Неизвестный провайдер: {provider}. Варианты: gemini, ollama, lmstudio, openai, none")


def parse_json(raw: str) -> dict:
    if not raw or not raw.strip():
        raise ValueError("пустой ответ модели")
    s = raw.strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    try:
        data = json.loads(s)
    except json.JSONDecodeError:
        start = min([i for i in (s.find("{"), s.find("[")) if i >= 0], default=-1)
        end = max(s.rfind("}"), s.rfind("]"))
        if start < 0 or end <= start:
            raise ValueError(f"в ответе нет JSON: {s[:200]}")
        frag = s[start:end + 1]
        frag = re.sub(r",\s*([}\]])", r"\1", frag)    # висячие запятые от локальных моделей
        data = json.loads(frag)
    if isinstance(data, list):
        data = {"items": data}
    return data
