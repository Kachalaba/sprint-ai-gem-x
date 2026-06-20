#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

mkdir -p "$TMP_DIR/bin" "$TMP_DIR/project"
touch "$TMP_DIR/project/docker-compose.yml"

cat > "$TMP_DIR/bin/docker" <<'EOF'
#!/usr/bin/env bash
if [ "${1:-}" = "info" ]; then
  exit 0
fi
if [ "${1:-}" = "compose" ] && [ "${2:-}" = "up" ]; then
  sleep 0.1
  echo 'simulated container-name conflict' >&2
  exit 1
fi
if [ "${1:-}" = "compose" ] && [ "${2:-}" = "down" ]; then
  exit 0
fi
exit 0
EOF

cat > "$TMP_DIR/bin/curl" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF

cat > "$TMP_DIR/bin/open" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF

chmod +x "$TMP_DIR/bin/docker" "$TMP_DIR/bin/curl" "$TMP_DIR/bin/open"

set +e
OUTPUT="$({
  PATH="$TMP_DIR/bin:/usr/bin:/bin" \
    SPRINT_AI_HOME="$TMP_DIR/project" \
    bash "$REPO_ROOT/scripts/sprint-ai-run.sh"
} 2>&1)"
STATUS=$?
set -e

if [ "$STATUS" -eq 0 ]; then
  echo "Expected launcher to fail when docker compose up fails" >&2
  exit 1
fi

if [[ "$OUTPUT" == *"App is ready"* ]]; then
  echo "Launcher falsely reported readiness after docker compose failure" >&2
  echo "$OUTPUT" >&2
  exit 1
fi

echo "PASS: compose failure is not reported as app readiness"
