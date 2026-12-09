@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist data mkdir data
javac -encoding UTF-8 -d data ApkToolGui.java
if errorlevel 1 (
  echo lỗi biên dịch ApkToolGui.java.
  pause
  exit /b 1
)
if not exist bin\ApkToolGui\ApkToolGui.java echo [!] Hãy copy apktool_3.0.3.jar vào thư mục bin\ApkToolGui
start "" javaw -cp data ApkToolGui
