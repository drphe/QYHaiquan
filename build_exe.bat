@echo off
chcp 65001 >nul
echo Dang cai dat thu vien...
pip install -r requirements.txt
echo Dang dong goi QYHaiquan.exe...
pyinstaller --onefile --name QYHaiquan --add-data "templates;templates" --add-data "static;static" run_server.py
echo Hoan tat! File exe nam trong thu muc dist\QYHaiquan.exe
pause
