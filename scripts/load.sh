#!/bin/bash
# 그라파나 그래프를 움직이기 위한 부하 생성기 (VM에서 실행)
# 사용: ./scripts/load.sh [반복횟수] [주소]
N=${1:-100}
URL=${2:-http://127.0.0.1:8080}
H="Content-Type: application/json"

echo "$URL 로 $N 회 CRUD 요청을 보냅니다 (Ctrl+C로 중단)"
for i in $(seq 1 $N); do
  # 작성
  ID=$(curl -s -X POST "$URL/api/posts" -H "$H" \
        -d "{\"title\":\"부하 테스트 $i\",\"content\":\"자동 생성 글 $i\",\"author\":\"load\"}" \
        | sed -n 's/.*"id": *\([0-9]*\).*/\1/p')
  # 목록, 상세 조회
  curl -s -o /dev/null "$URL/api/posts"
  curl -s -o /dev/null "$URL/api/posts/$ID"
  # 수정
  curl -s -o /dev/null -X PUT "$URL/api/posts/$ID" -H "$H" \
        -d "{\"title\":\"수정됨 $i\",\"content\":\"수정된 내용 $i\"}"
  # 절반은 삭제 (게시글 수 그래프가 오르내리도록)
  if [ $((i % 2)) -eq 0 ]; then
    curl -s -o /dev/null -X DELETE "$URL/api/posts/$ID"
  fi
  # 가끔 없는 글 조회 → 404 (상태코드별 그래프용)
  if [ $((i % 5)) -eq 0 ]; then
    curl -s -o /dev/null "$URL/api/posts/999999"
  fi
  printf "\r%d/%d" $i $N
  sleep 0.2
done
echo; echo "완료"
