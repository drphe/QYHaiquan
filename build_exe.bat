@echo off
chcp 65001 >nul
echo Dang cai dat thu vien...
pip install -r requirements.txt
echo Dang dong goi QYHaiquan.exe...
pyinstaller --onefile --noconsole --name QYHaiquan ^
  --add-data "templates;templates" ^
  --add-data "static;static" ^
  --hidden-import uvicorn.logging ^
  --hidden-import uvicorn.loops ^
  --hidden-import uvicorn.loops.auto ^
  --hidden-import uvicorn.protocols ^
  --hidden-import uvicorn.protocols.http ^
  --hidden-import uvicorn.protocols.http.auto ^
  --hidden-import uvicorn.lifespan ^
  --hidden-import uvicorn.lifespan.on ^
  --hidden-import pystray ^
  --hidden-import PIL ^
  --hidden-import PIL.Image ^
  --hidden-import PIL.ImageDraw ^
  run_server.py
echo Hoan tat! File exe nam trong thu muc dist\QYHaiquan.exe
pause