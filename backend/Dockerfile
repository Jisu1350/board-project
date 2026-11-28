FROM python:3.11-slim

WORKDIR /app

# 의존성 먼저 설치 (코드만 바뀌면 이 레이어는 캐시 재사용)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

EXPOSE 5000

# 워커 1개 + 스레드 4개: prometheus_client 메트릭이 프로세스 하나에 모이도록
CMD ["gunicorn", "-w", "1", "--threads", "4", "-b", "0.0.0.0:5000", "--access-logfile", "-", "app:app"]
