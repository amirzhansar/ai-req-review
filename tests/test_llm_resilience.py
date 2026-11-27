"""Проверка устойчивости LLM-клиента без сети: подменяем HTTP-ответы Google/Ollama.

  python tests/test_llm_resilience.py
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402
from req_review import llm as L  # noqa: E402
from req_review import bootstrap  # noqa: E402

OK_BODY = {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}
MODELS_LIST = {"models": [{"name": f"models/{n}", "supportedGenerationMethods": ["generateContent"]} for n in
                          ("gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash-tts",
                           "gemini-3.7-flash-preview", "text-embedding-004")]}


class Resp:
    def __init__(self, code, body):
        self.status_code = code
        self._body = body
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return self._body if not isinstance(self._body, str) else json.loads(self._body)


def run(scenario, model="gemini-3.5-flash"):
    """scenario(model_name) -> Resp; возвращает (результат или исключение, лог вызовов)."""
    calls = []

    def fake_post(url, timeout=None, **kw):
        m = url.split("/models/")[1].split(":")[0]
        calls.append(m)
        return scenario(m, len(calls))

    def fake_get(url, **kw):
        return Resp(200, MODELS_LIST)

    requests.post, requests.get = fake_post, fake_get
    L.wait_with_timer = lambda s, r: None         # не ждём реально
    os.environ["GEMINI_API_KEY"] = "test"
    os.environ["REQ_REVIEW_MIN_INTERVAL"] = "0"
    c = L.GeminiLLM(model=model)
    try:
        return c.ask_json("s", "u"), calls, c
    except Exception as e:  # noqa: BLE001
        return e, calls, c


def main():
    saved = []
    bootstrap.save_env = lambda k, v: saved.append((k, v))
    sys.stdin = open(os.devnull)                    # неинтерактивно

    # 1. перегрузка 2 раза, потом ответ — та же модель
    res, calls, _ = run(lambda m, n: Resp(503, "overloaded") if n <= 2 else Resp(200, OK_BODY))
    assert res == {"ok": True} and calls == ["gemini-3.5-flash"] * 3, calls
    print("1. перегрузка → подождал и повторил:", calls)

    # 2. основная модель всё время 429 → 1+3 попытки, затем другая Flash-модель, и она закрепляется
    res, calls, c = run(lambda m, n: Resp(429, "quota") if m == "gemini-3.5-flash" else Resp(200, OK_BODY))
    assert res == {"ok": True} and calls[:4] == ["gemini-3.5-flash"] * 4 and calls[4] == "gemini-3.6-flash", calls
    assert c.model == "gemini-3.6-flash"
    assert "gemini-2.5-flash-tts" not in calls
    print("2. квота → 4 попытки, затем другая модель:", calls[-1], "(закреплена)")

    # 3. модель снята (404 с рекомендацией) → переключение и запись в .env
    res, calls, c = run(lambda m, n: Resp(404, "models/gemini-3.5-flash is not found. Please use models/gemini-3.6-flash instead")
                        if m == "gemini-3.5-flash" else Resp(200, OK_BODY))
    assert res == {"ok": True} and c.model == "gemini-3.6-flash" and ("REQ_REVIEW_MODEL", "gemini-3.6-flash") in saved
    print("3. модель снята → перешёл на рекомендованную и сохранил в .env:", calls)

    # 4. неверный ключ без терминала → понятная ошибка (анализатор уйдёт на правила)
    res, calls, _ = run(lambda m, n: Resp(400, "API key not valid. Please pass a valid API key."))
    assert isinstance(res, L.LLMError) and "ключ" in str(res), res
    print("4. неверный ключ →", res)

    # 5. всё перегружено → AIBusy → LLMError (без терминала не спрашивает «ещё раз?»)
    res, calls, _ = run(lambda m, n: Resp(503, "overloaded"))
    assert isinstance(res, L.LLMError) and "отказали" in str(res), res
    assert set(calls) == {"gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.7-flash-preview"}
    print(f"5. всё занято → перепробовал {len(set(calls))} модели и сдался:", res)

    # 6. таймаут сети считается перегрузкой
    def timeout_then_ok(m, n):
        if n == 1:
            raise requests.Timeout()
        return Resp(200, OK_BODY)
    res, calls, _ = run(timeout_then_ok)
    assert res == {"ok": True} and len(calls) == 2
    print("6. таймаут → повтор:", calls)
    # 7. дневная квота основной модели → без ожидания сразу другая модель
    res, calls, c = run(lambda m, n: Resp(429, "Quota exceeded: GenerateRequestsPerDayPerProjectPerModel-FreeTier")
                        if m == "gemini-3.5-flash" else Resp(200, OK_BODY))
    assert res == {"ok": True} and calls == ["gemini-3.5-flash", "gemini-3.6-flash"], calls
    print("7. дневная квота → сразу другая модель, без ожидания:", calls)
    print("\nВсе сценарии прошли.")


if __name__ == "__main__":
    main()
