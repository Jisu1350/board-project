FROM nginx:1.25-alpine

# 기본 설정을 게시판용 설정으로 교체
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html /usr/share/nginx/html/index.html

EXPOSE 80 8081
