#!/bin/sh
# Starts nginx and refreshes the page every HWPAGE_INTERVAL seconds (0 = only at start).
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
        [ "$HWPAGE_INTERVAL" -gt 0 ] 2>/dev/null || break
        sleep "$HWPAGE_INTERVAL"
    done
) &

exec nginx -g 'daemon off;'
