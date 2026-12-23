#!/usr/bin/env bash
# Start the image on a network like Home Assistant's, and check who can reach it.
# Usage: homeassistant-app/test_image.sh IMAGE
set -euo pipefail

image=$1
work=$(mktemp -d)
net=app-test
cleanup() {
    docker rm -f app-test >/dev/null 2>&1 || true
    docker network rm "$net" >/dev/null 2>&1 || true
}
trap cleanup EXIT

mkdir "$work/data" "$work/config"
echo '{"anthropic_api_key": "secret-key", "expert_model": "claude-opus-5-6", "simulated_tests": false, "local_speech": false}' \
    > "$work/data/options.json"
docker network create --subnet 172.30.32.0/23 "$net" >/dev/null
docker run -d --name app-test --network "$net" --ip 172.30.33.10 -e SUPERVISOR_TOKEN=secret-token \
    -v "$work/data:/data" -v "$work/config:/config" "$image" >/dev/null

# Prints the HTTP status, or "refused", for a request sent from another container's address
from() {
    docker run --rm --network "$net" --ip "$1" --entrypoint python "$image" -c '
import sys, urllib.request, urllib.error
forged = {"X-Forwarded-For": "172.30.32.2", "X-Ingress-Path": "/x", "X-Remote-User-Name": "admin"}
try:
    print(urllib.request.urlopen(urllib.request.Request(sys.argv[1], headers=forged), timeout=5).status)
except urllib.error.HTTPError as e:
    print(e.code)
except OSError:
    print("refused")' "http://172.30.33.10:$2"
}
expect() {
    if [ "$2" != "$3" ]; then
        echo "FAILED: $1: expected $2, got $3"
        docker logs app-test
        exit 1
    fi
    echo "ok: $1"
}

for _ in $(seq 30); do
    docker logs app-test 2>&1 | grep -q "Uvicorn running" && break
    sleep 1
done
expect "the sidebar can open the page" 200 "$(from 172.30.32.2 8099/)"
expect "another app on the device can not" 403 "$(from 172.30.33.20 8099/)"
expect "nor can it reach the bridge" refused "$(from 172.30.33.20 8080/health)"
# As the user that runs the simulator, look in the options and in every process's environment.
# `env -i` because docker exec hands the container's environment to the process it starts.
leaks=$(docker exec -u 65534 app-test env -i sh -c \
    'grep -lE "secret-(key|token)" /data/options.json /proc/[0-9]*/environ 2>/dev/null' || true)
expect "the simulator's user can't read the secrets" "" "$leaks"
if docker logs app-test 2>&1 | grep -E "secret-(key|token)"; then
    echo "FAILED: a secret is in the log"
    exit 1
fi
echo "ok: no secrets in the log"
docker stop -t 10 app-test >/dev/null
expect "it stops cleanly" 0 "$(docker inspect -f '{{.State.ExitCode}}' app-test)"
