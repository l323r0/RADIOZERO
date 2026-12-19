FROM alpine:3.19

RUN apk add --no-cache ffmpeg wget ca-certificates

WORKDIR /app

COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

CMD ["/app/entrypoint.sh"]

