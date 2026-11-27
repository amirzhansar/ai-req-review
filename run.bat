@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title Агент проверки требований

rem --- 1. Запуск прямо из zip-архива (временная папка без остальных файлов)
if not exist "%~dp0review.py" goto :nozip
echo "%~dp0" | find /i "\AppData\Local\Temp\" >nul && goto :nozip

rem --- 2. Ищем настоящий Python 3.10+ (py-launcher или python, но не заглушку Microsoft Store)
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul && set "PY=python"
if not defined PY goto :nopython

rem --- 3. Файл требований: перетащенный на значок run.bat или выбранный в окне «Открыть»
echo При первом запуске агент установит библиотеки ^(нужен интернет^) и попросит ключ Gemini:
echo вставьте его и нажмите Enter, или просто нажмите Enter, чтобы проверить без ИИ.
echo.
if "%~1"=="" (
  %PY% review.py --also docx --open
) else (
  %PY% review.py "%~1" "reports\%~n1_review.xlsx" --also docx --open
)
if errorlevel 2 (
  echo.
  echo [!] Проверка не выполнена — сообщение об ошибке выше. Пришлите его скриншот.
)
goto :end

:nozip
echo [!] Похоже, run.bat запущен прямо из zip-архива.
echo     Сначала распакуйте архив: правой кнопкой по zip → «Извлечь все…»,
echo     потом запустите run.bat в распакованной папке.
goto :end

:nopython
echo [!] Не найден Python 3.10 или новее.
echo     1. Скачайте Python: https://www.python.org/downloads/
echo     2. При установке отметьте галочку «Add python.exe to PATH».
echo     3. Если Python уже стоит, но открывается Microsoft Store: Параметры → Приложения →
echo        Дополнительные параметры → Псевдонимы выполнения приложений → выключите python.exe и python3.exe.
echo     4. Закройте это окно и запустите run.bat снова.

:end
echo.
pause
