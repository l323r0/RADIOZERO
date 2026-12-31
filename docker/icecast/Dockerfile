FROM alpine:3.19

RUN apk add --no-cache icecast mailcap gettext \
    && mkdir -p /var/log/icecast \
    && chown -R icecast:icecast /var/log/icecast

USER icecast

EXPOSE 8000

CMD ["icecast", "-c", "/etc/icecast2/icecast.xml"]

