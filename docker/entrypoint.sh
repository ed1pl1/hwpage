#!/bin/sh
# Starts nginx and refreshes the page at start, then every day at HWPAGE_AT (local time, TZ; e.g. "03:00" or
# "03:00,15:00"), or when HWPAGE_AT is empty every HWPAGE_INTERVAL seconds (0 = only at start).
# Any other command is passed to hwpage, e.g.: docker run ... ghcr.io/ed1pl1/hwpage fetch --only pve1
set -eu

CONFIG=/config
WWW=/usr/share/nginx/html

# ssh is strict about key permissions; a mounted key is often 0644 or owned by another uid
mkdir -p /root/.ssh /data
chmod 700 /root/.ssh
for k in id_ed25519 id_ecdsa id_rsa; do
    if [ -f "$CONFIG/$k" ]; then
        install -m 600 "$CONFIG/$k" "/root/.ssh/$k"
    fi
done
# known_hosts: a mounted one is used as given; otherwise host keys are learned on first connect (/data/known_hosts)
if [ -f "$CONFIG/known_hosts" ]; then
    printf 'Host *\n  UserKnownHostsFile %s/known_hosts\n  StrictHostKeyChecking yes\n' "$CONFIG" > /root/.ssh/config
else
    printf 'Host *\n  UserKnownHostsFile /data/known_hosts\n  StrictHostKeyChecking accept-new\n' > /root/.ssh/config
fi
chmod 600 /root/.ssh/config

refresh() {
    set -- run -c "$CONFIG/hosts.yml" -d /data/reports -o "$WWW" --lang "$HWPAGE_LANG" \
        --stale-days "$HWPAGE_STALE_DAYS" -j "$HWPAGE_JOBS"
    [ -n "$HWPAGE_TITLE" ] && set -- "$@" --title "$HWPAGE_TITLE"
    python3 -m hwpage "$@" || echo "hwpage: some hosts failed (see above); the page shows their last data" >&2
}

# seconds until the next HWPAGE_AT time; fails on a malformed value
until_next() {
    python3 - "$HWPAGE_AT" <<'PY'
import datetime, sys
now = datetime.datetime.now()
times = []
for x in sys.argv[1].replace(" ", "").split(","):
    h, m = x.split(":")
    t = now.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
    times.append(t if t > now else t + datetime.timedelta(days=1))
print(int((min(times) - now).total_seconds()) + 1)
PY
}

if [ $# -gt 0 ]; then
    exec python3 -m hwpage "$@"
fi

if [ ! -f "$CONFIG/hosts.yml" ]; then
    echo "hwpage: $CONFIG/hosts.yml not found – mount a directory with hosts.yml and the SSH key at $CONFIG" >&2
    exit 2
fi

# a page right away (old data from /data, if any), so nginx never serves its default page
python3 -m hwpage build -d /data/reports -o "$WWW" --lang "$HWPAGE_LANG" ${HWPAGE_TITLE:+--title "$HWPAGE_TITLE"} \
    --stale-days "$HWPAGE_STALE_DAYS" >/dev/null

(
    while :; do
        refresh
        if [ -n "${HWPAGE_AT:-}" ] && s=$(until_next 2>/dev/null); then
            echo "hwpage: next refresh in ${s}s (HWPAGE_AT=$HWPAGE_AT)"
            sleep "$s"
            continue
        fi
        [ -n "${HWPAGE_AT:-}" ] && echo "hwpage: bad HWPAGE_AT='$HWPAGE_AT' (want HH:MM[,HH:MM]), using HWPAGE_INTERVAL" >&2
        [ "$HWPAGE_INTERVAL" -gt 0 ] 2>/dev/null || break
        sleep "$HWPAGE_INTERVAL"
    done
) &

exec nginx -g 'daemon off;'
