# hwpage: fetches hardware reports over SSH on a schedule and serves the page with nginx.
#   docker run -d -p 8080:80 -v ./config:/config:ro -v hwpage-data:/data ghcr.io/ed1pl1/hwpage
# /config: hosts.yml, id_ed25519 (key for the servers), optional known_hosts
# /data:   collected <host>.json (kept between restarts) and the known_hosts learned on first connect
FROM nginx:stable-alpine

RUN apk add --no-cache python3 openssh-client tini tzdata \
 && rm -f /etc/nginx/conf.d/default.conf

COPY hwpage /opt/hwpage/hwpage
COPY docker/nginx.conf /etc/nginx/conf.d/hwpage.conf
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod 755 /entrypoint.sh /opt/hwpage/hwpage/collector.py \
 && python3 -m compileall -q /opt/hwpage/hwpage

ENV PYTHONPATH=/opt/hwpage \
    HWPAGE_LANG=en \
    HWPAGE_TITLE= \
    HWPAGE_INTERVAL=86400 \
    HWPAGE_AT= \
    HWPAGE_STALE_DAYS=8 \
    HWPAGE_JOBS=8 \
    TZ=UTC

VOLUME ["/data"]
EXPOSE 80
HEALTHCHECK --interval=1m --timeout=5s CMD wget -qO- http://127.0.0.1/healthz >/dev/null || exit 1
ENTRYPOINT ["/sbin/tini", "--", "/entrypoint.sh"]
