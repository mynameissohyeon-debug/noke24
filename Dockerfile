# ==============================================================================
# 파일  Dockerfile — 서버를 컨테이너로 묶는 방법 (Render 가 이 파일로 서버를 만들 때 사용)
# 역할  파이썬 설치 → 라이브러리 설치(requirements.txt) → app/ 과 data/ 만 복사 → 일반 사용자 권한으로 실행
#
# 자주 고치는 곳
#   · 파이썬 버전 → 첫 줄 FROM python:3.12-slim   (render.yaml 의 PYTHON_VERSION 과 같은 계열로)
#   · 실행 명령/포트 → 맨 아래 CMD  (Render 는 PORT 환경변수를 줌)
# 주의
#   · app/ 과 data/ 만 복사합니다. tools/·tests/·synth/·원본 CSV 는 서버에 들어가지 않습니다(보안·용량).
#   · 서버는 root 가 아닌 일반 사용자(app)로 실행합니다. 이 줄(USER app)을 지우지 마세요.
# ==============================================================================
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY data ./data
RUN useradd -m app && chown -R app /srv
USER app
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
