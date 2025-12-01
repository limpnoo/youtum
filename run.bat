@echo off
REM ==== YouTube Shorts Finder 실행기 ====
cd /d "%~dp0"

REM 1) 가상환경 없으면 생성
if not exist "venv" (
  echo [setup] 가상환경 생성 중...
  py -m venv venv
)

REM 2) 가상환경 활성화
call "venv\Scripts\activate.bat"

REM 3) 라이브러리 설치/업데이트
python -m pip install --upgrade pip >nul
pip install -r requirements.txt

REM 4) (선택) API 키를 환경변수로 넣고 싶으면 아래 줄 주석 해제 후 API키 입력
REM set "YOUTUBE_API_KEY=여기에_API_키"

REM 5) Streamlit 앱 실행
python -m streamlit run app.py

REM 6) 창 닫히지 않게 대기
echo.
pause
