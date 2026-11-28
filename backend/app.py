"""게시판 백엔드 (Flask + PostgreSQL + Prometheus 메트릭)

REST API
  GET    /api/posts          게시글 목록
  GET    /api/posts/<id>     게시글 1개
  POST   /api/posts          작성  {"title", "content", "author"}
  PUT    /api/posts/<id>     수정  {"title", "content"}
  DELETE /api/posts/<id>     삭제
  GET    /api/health         liveness (DB 확인 안 함)
  GET    /api/ready          readiness (DB 연결 확인)
  GET    /metrics            Prometheus 수집용 (Ingress로는 노출하지 않음)
"""
import os
import time

import psycopg2
import psycopg2.extras
from flask import Flask, Response, g, jsonify, request
from prometheus_client import (CONTENT_TYPE_LATEST, Counter, Gauge, Histogram,
                               generate_latest)

app = Flask(__name__)
app.json.ensure_ascii = False  # 한글을 그대로 JSON으로 응답

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "postgres"),
    "port": int(os.getenv("DB_PORT", "5432")),
    "dbname": os.getenv("DB_NAME", "board"),
    "user": os.getenv("DB_USER", "board"),
    "password": os.getenv("DB_PASSWORD", "board"),
}

# ---------------- Prometheus 메트릭 정의 ----------------
HTTP_REQUESTS = Counter(
    "board_http_requests_total", "HTTP 요청 수",
    ["method", "endpoint", "status"])
HTTP_LATENCY = Histogram(
    "board_http_request_duration_seconds", "HTTP 응답 시간(초)",
    ["method", "endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5))
POST_OPERATIONS = Counter(
    "board_post_operations_total", "게시글 CRUD 작업 수", ["operation"])
POSTS_CURRENT = Gauge("board_posts", "현재 저장된 게시글 수")
DB_UP = Gauge("board_db_up", "DB 연결 상태 (1=정상, 0=실패)")


def get_conn():
    return psycopg2.connect(**DB_CONFIG, connect_timeout=3)


_table_ready = False


def ensure_table():
    """처음 요청이 왔을 때 테이블을 만든다 (DB가 늦게 떠도 괜찮도록)."""
    global _table_ready
    if _table_ready:
        return
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS posts (
                id          SERIAL PRIMARY KEY,
                title       VARCHAR(200) NOT NULL,
                content     TEXT         NOT NULL,
                author      VARCHAR(50)  NOT NULL DEFAULT '익명',
                created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
                updated_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
            )""")
    _table_ready = True


def query(sql, params=(), one=False, fetch=True):
    ensure_table()
    with get_conn() as conn, conn.cursor(
            cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, params)
        if not fetch:
            return cur.rowcount
        rows = cur.fetchall()
    for r in rows:
        for k in ("created_at", "updated_at"):
            if r.get(k):
                r[k] = r[k].isoformat()
    return (rows[0] if rows else None) if one else rows


# ---------------- 요청별 메트릭 기록 ----------------
@app.before_request
def _start_timer():
    g.start = time.perf_counter()


@app.after_request
def _record_metrics(response):
    if request.path != "/metrics":  # 수집 요청 자체는 세지 않음
        endpoint = request.url_rule.rule if request.url_rule else "unmatched"
        HTTP_REQUESTS.labels(request.method, endpoint,
                             str(response.status_code)).inc()
        HTTP_LATENCY.labels(request.method, endpoint).observe(
            time.perf_counter() - g.get("start", time.perf_counter()))
    return response


@app.errorhandler(psycopg2.Error)
def _db_error(e):
    app.logger.error("DB error: %s", e)
    return jsonify(error="database error"), 503


# ---------------- 게시판 API ----------------
@app.get("/api/posts")
def list_posts():
    rows = query("SELECT id, title, author, created_at, updated_at "
                 "FROM posts ORDER BY id DESC")
    POST_OPERATIONS.labels("list").inc()
    return jsonify(rows)


@app.get("/api/posts/<int:post_id>")
def get_post(post_id):
    row = query("SELECT * FROM posts WHERE id = %s", (post_id,), one=True)
    if row is None:
        return jsonify(error="not found"), 404
    POST_OPERATIONS.labels("read").inc()
    return jsonify(row)


@app.post("/api/posts")
def create_post():
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    content = (data.get("content") or "").strip()
    author = (data.get("author") or "").strip() or "익명"
    if not title or not content:
        return jsonify(error="title과 content는 필수입니다"), 400
    row = query("INSERT INTO posts (title, content, author) VALUES (%s, %s, %s) "
                "RETURNING *", (title, content, author), one=True)
    POST_OPERATIONS.labels("create").inc()
    return jsonify(row), 201


@app.put("/api/posts/<int:post_id>")
def update_post(post_id):
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    content = (data.get("content") or "").strip()
    if not title or not content:
        return jsonify(error="title과 content는 필수입니다"), 400
    row = query("UPDATE posts SET title = %s, content = %s, updated_at = NOW() "
                "WHERE id = %s RETURNING *", (title, content, post_id), one=True)
    if row is None:
        return jsonify(error="not found"), 404
    POST_OPERATIONS.labels("update").inc()
    return jsonify(row)


@app.delete("/api/posts/<int:post_id>")
def delete_post(post_id):
    count = query("DELETE FROM posts WHERE id = %s", (post_id,), fetch=False)
    if count == 0:
        return jsonify(error="not found"), 404
    POST_OPERATIONS.labels("delete").inc()
    return "", 204


# ---------------- 헬스체크 / 메트릭 ----------------
@app.get("/api/health")
def health():
    return jsonify(status="ok", pod=os.getenv("HOSTNAME", "local"))


@app.get("/api/ready")
def ready():
    try:
        query("SELECT 1")
        return jsonify(status="ready")
    except psycopg2.Error:
        return jsonify(status="db unavailable"), 503


@app.get("/metrics")
def metrics():
    # 수집될 때마다 게시글 수와 DB 상태를 갱신
    try:
        POSTS_CURRENT.set(query("SELECT COUNT(*) AS c FROM posts", one=True)["c"])
        DB_UP.set(1)
    except psycopg2.Error:
        DB_UP.set(0)
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
