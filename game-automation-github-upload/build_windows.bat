@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo [1/5] 升级 pip...
python -m pip install --upgrade pip

echo [2/5] 安装依赖（PaddleOCR 较大，请耐心等待）...
pip install -r requirements.txt
if errorlevel 1 goto :fail

echo [3/5] PyInstaller 打包...
pyinstaller --noconfirm --onedir --name game-automation --collect-all paddleocr --collect-all paddlepaddle --collect-all pyautogui --collect-all mss main.py
if errorlevel 1 goto :fail

echo [4/5] 拷贝配置文件...
copy /Y config.yaml dist\game-automation\
copy /Y README.md dist\game-automation\
if not exist dist\game-automation\templates mkdir dist\game-automation\templates
xcopy /E /I /Y templates dist\game-automation\templates

echo [5/5] 压缩交付包...
powershell -NoProfile -Command "Compress-Archive -Path 'dist\game-automation\*' -DestinationPath 'game-automation-windows.zip' -Force"

echo.
echo 完成：game-automation-windows.zip
echo 解压后双击 game-automation.exe 即可运行（config.yaml 必须与 exe 在同一目录）。
echo.
pause
exit /b 0

:fail
echo.
echo 打包失败，请检查上面的报错信息。
pause
exit /b 1
