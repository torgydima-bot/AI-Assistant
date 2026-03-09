@echo off
title AI Ассистент
cd /d "%~dp0"

echo ================================
echo   AI Ассистент запускается...
echo ================================

:: Проверяем pip и устанавливаем зависимости
pip install flask requests -q

:: Запускаем сервер
start /B python app.py

:: Ждём пока сервер запустится
timeout /t 2 /nobreak >nul

:: Открываем браузер
start "" "http://localhost:3000"

echo Открыт в браузере: http://localhost:3000
echo Закрой это окно чтобы остановить ассистента
echo.
pause
