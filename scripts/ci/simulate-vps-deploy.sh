#!/usr/bin/env bash
set -Eeuo pipefail

# This is an isolated runtime simulation on the GitHub-hosted runner.
# It does not connect to, configure, or deploy anything to a real VPS.
IMAGE="${YOUPII_CI_IMAGE:-youpii:ci}"
CONTAINER="youpii-vps-simulation-${GITHUB_RUN_ID:-local}"
HOST_PORT="${YOUPII_CI_PORT:-18000}"
DATA_DIR="$(mktemp -d)"
SECRETS_DIR="$(mktemp -d)"
LOG_FILE="$(mktemp)"

cleanup() {
  docker logs "$CONTAINER" >"$LOG_FILE" 2>&1 || true
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
  if [[ "${YOUPII_CI_KEEP_LOGS:-0}" == "1" ]]; then
    cat "$LOG_FILE"
  fi
  # The mounted directories are owned by uid 10001 inside the container.
  # Use sudo so cleanup also works after the container has run as that user.
  sudo rm -rf -- "$DATA_DIR" "$SECRETS_DIR" "$LOG_FILE"
}
trap cleanup EXIT

# The image runs as uid 10001 and must be able to write only to its data volume.
sudo chown 10001:10001 "$DATA_DIR" "$SECRETS_DIR"
sudo chmod 0700 "$DATA_DIR" "$SECRETS_DIR"

docker run --detach \
  --name "$CONTAINER" \
  --user 10001:10001 \
  --read-only \
  --network bridge \
  --publish "127.0.0.1:${HOST_PORT}:8000" \
  --mount "type=bind,src=$DATA_DIR,dst=/donnees" \
  --mount "type=bind,src=$SECRETS_DIR,dst=/run/secrets,readonly" \
  --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --cap-drop ALL \
  --security-opt no-new-privileges:true \
  --pids-limit 128 \
  --memory 1g \
  --cpus 1 \
  --env YOUPII_WEB_HOTE=0.0.0.0 \
  --env YOUPII_WEB_PORT=8000 \
  --env YOUPII_DOMAINE=example.com \
  --env YOUPII_SECRETS_DIR=/run/secrets \
  "$IMAGE" >/dev/null

echo "Waiting for Youpi HTTP endpoint..."
ready=0
for _ in $(seq 1 60); do
  if curl --silent --show-error --fail "http://127.0.0.1:${HOST_PORT}/api/config" >/dev/null; then
    ready=1
    break
  fi
  sleep 2
done

if [[ "$ready" != "1" ]]; then
  echo "Youpi did not become ready. Container logs:"
  docker logs "$CONTAINER" || true
  exit 1
fi

# Validate the real response, not just an open TCP port.
curl --silent --show-error --fail "http://127.0.0.1:${HOST_PORT}/api/config" \
  | python -c 'import json,sys; payload=json.load(sys.stdin); assert isinstance(payload, dict); assert "mise_en_ligne_possible" in payload, payload; print("API config endpoint: OK")'

# Assert the runtime security properties expected from the VPS container.
actual_user="$(docker inspect --format '{{.Config.User}}' "$CONTAINER")"
read_only="$(docker inspect --format '{{.HostConfig.ReadonlyRootfs}}' "$CONTAINER")"
network_mode="$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$CONTAINER")"
cap_drop="$(docker inspect --format '{{json .HostConfig.CapDrop}}' "$CONTAINER")"
no_new_privileges="$(docker inspect --format '{{json .HostConfig.SecurityOpt}}' "$CONTAINER")"

[[ "$actual_user" == "10001:10001" ]] || { echo "Unexpected container user: $actual_user"; exit 1; }
[[ "$read_only" == "true" ]] || { echo "Container root filesystem is not read-only"; exit 1; }
[[ "$network_mode" == "bridge" ]] || { echo "Unexpected network mode: $network_mode"; exit 1; }
[[ "$cap_drop" == *"ALL"* ]] || { echo "Container capabilities were not dropped: $cap_drop"; exit 1; }
[[ "$no_new_privileges" == *"no-new-privileges:true"* ]] || { echo "no-new-privileges is missing"; exit 1; }

# Docker health checks run on their own interval (30s in the image).
# Do not fail merely because the first HTTP request succeeded before the
# first scheduled health-check probe completed.
echo "Waiting for Docker health check..."
health=starting
for _ in $(seq 1 45); do
  health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}missing{{end}}' "$CONTAINER")"
  case "$health" in
    healthy) break ;;
    unhealthy|missing)
      echo "Container health check failed (status: $health)"
      docker inspect --format '{{json .State.Health}}' "$CONTAINER" || true
      docker logs "$CONTAINER" || true
      exit 1
      ;;
  esac
  sleep 2
done

[[ "$health" == "healthy" ]] || {
  echo "Container health check timed out (status: $health)"
  docker inspect --format '{{json .State.Health}}' "$CONTAINER" || true
  docker logs "$CONTAINER" || true
  exit 1
}

echo "VPS simulation passed: HTTP endpoint healthy; non-root; read-only rootfs; bridge network; no capabilities; no-new-privileges."
