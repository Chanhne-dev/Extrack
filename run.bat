@echo off
chcp 65001 >nul
cd /d "%~dp0"

title ApkToolGui - Launcher

if not exist "bin\ApkToolGui" (
    mkdir "bin\ApkToolGui"
)

echo ==========================================
echo          KHOI DONG APKTOOL GUI
echo ==========================================
echo.

if not exist "bin\ApkToolGui\ApkToolGui.java" (
    echo [LỖI] Không tìm thấy file ApkToolGui.java!
    echo [ĐƯỜNG DẪN] bin\ApkToolGui\ApkToolGui.java
    pause
    exit /b 1
)

if not exist "bin\ApkToolGui\apktool_3.0.3.jar" (
    echo [LỖI] Không tìm thấy file apktool_3.0.3.jar!
    echo [ĐƯỜNG DẪN] bin\ApkToolGui\apktool_3.0.3.jar
    pause
    exit /b 1
)

echo [INFO] Đang biên dịch ApkToolGui.java...

javac -encoding UTF-8 -d "bin\ApkToolGui" "bin\ApkToolGui\ApkToolGui.java"

if errorlevel 1 (
    echo.
    echo [LỖI] Biên dịch ApkToolGui.java thất bại!
    echo [INFO] Vui lòng kiểm tra mã nguồn và các lỗi phía trên.
    pause
    exit /b 1
)

echo [THÀNH CÔNG] Biên dịch hoàn tất!
echo [INFO] Đang khởi động ApkToolGui...

start "" javaw -cp "bin\ApkToolGui;bin\ApkToolGui\apktool_3.0.3.jar" ApkToolGui

if errorlevel 1 (
    echo [LỖI] Không thể khởi động ApkToolGui!
    pause
    exit /b 1
)

exit /b 0