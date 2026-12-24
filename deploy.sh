#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ID="user:vayumitra"
REMOTE_ROOT="/home/arduino/ArduinoApps/vayumitra"
SERIAL="${1:-}"

if ! command -v adb >/dev/null 2>&1; then
  echo "Error: adb is missing. Install android-tools-adb / platform-tools." >&2
  exit 1
fi

mapfile -t DEVICES < <(adb devices | awk 'NR>1 && $2=="device" {print $1}')
if [[ -z "$SERIAL" ]]; then
  if [[ ${#DEVICES[@]} -ne 1 ]]; then
    echo "Error: Connect exactly one authorized ADB device, or pass <serial> as the first argument." >&2
    exit 1
  fi
  SERIAL="${DEVICES[0]}"
else
  found=0
  for d in "${DEVICES[@]}"; do
    if [[ "$d" == "$SERIAL" ]]; then
      found=1
      break
    fi
  done
  if [[ $found -eq 0 ]]; then
    echo "Error: ADB device '$SERIAL' is not connected and authorized." >&2
    exit 1
  fi
fi

ADB=(adb -s "$SERIAL")
HOSTNAME="$("${ADB[@]}" shell hostname | tr -d '\r')"
"${ADB[@]}" shell 'command -v arduino-app-cli' >/dev/null
echo "Deploying Vayumitra to $HOSTNAME ($SERIAL)"

echo "Building the production React frontend..."
(
  cd "$SCRIPT_DIR/frontend"
  npm run build
)

mapfile -t SOURCE_FILES < <(
  git -C "$SCRIPT_DIR" ls-files --cached --others --exclude-standard | sort -u
)

FILES=()
for f in "${SOURCE_FILES[@]}"; do
  [[ "$f" == "deploy.ps1" || "$f" == "deploy.sh" || "$f" == ".gitignore" ]] && continue
  [[ "$f" =~ ^(frontend|python/static|tests)/ ]] && continue
  [[ "$f" =~ (^|/)(data|\.cache|\.venv|__pycache__|node_modules|\.env[^/]*)(/|$) ]] && continue
  [[ -f "$SCRIPT_DIR/$f" ]] || continue
  FILES+=("$f")
done

while IFS= read -r -d '' static_file; do
  FILES+=("${static_file#"$SCRIPT_DIR/"}")
done < <(find "$SCRIPT_DIR/python/static" -type f -print0 | sort -z)

for required in app.yaml python/main.py python/requirements.txt python/static/index.html sketch/sketch.ino sketch/sketch.yaml; do
  present=0
  for f in "${FILES[@]}"; do
    if [[ "$f" == "$required" ]]; then
      present=1
      break
    fi
  done
  if [[ $present -eq 0 ]]; then
    echo "Error: Missing required application file: $required" >&2
    exit 1
  fi
done

APP_STATUS="$(
  "${ADB[@]}" shell 'arduino-app-cli app ps --all --format json' | python3 -c '
import json, sys
data = json.load(sys.stdin)
for app in data.get("apps", []):
    if app.get("name") == "vayumitra" and not app.get("example") and not app.get("release"):
        print(app.get("status", ""))
        break
'
)"

if [[ -n "$APP_STATUS" && "$APP_STATUS" != "stopped" ]]; then
  echo "Stopping Vayumitra before updating its source..."
  "${ADB[@]}" shell "arduino-app-cli app stop $APP_ID"
fi

for f in "${FILES[@]}"; do
  local_path="$SCRIPT_DIR/$f"
  remote_path="$REMOTE_ROOT/$f"
  remote_dir="$(dirname "$remote_path")"
  "${ADB[@]}" shell "mkdir -p '$remote_dir'"
  "${ADB[@]}" push "$local_path" "$remote_path" >/dev/null

  local_hash="$(sha256sum "$local_path" | awk '{print $1}')"
  remote_hash="$("${ADB[@]}" shell "sha256sum '$remote_path'" | awk '{print $1}')"
  if [[ "$local_hash" != "$remote_hash" ]]; then
    echo "Error: File verification failed: $f" >&2
    exit 1
  fi
done

LOCAL_ENV="$SCRIPT_DIR/.env"
if [[ -f "$LOCAL_ENV" ]] && grep -qE '^\s*GOOGLE_WEATHER_API_KEY\s*=\s*[^[:space:]#]+' "$LOCAL_ENV"; then
  remote_env="$REMOTE_ROOT/data/.env"
  "${ADB[@]}" shell "mkdir -p '$REMOTE_ROOT/data'"
  "${ADB[@]}" push "$LOCAL_ENV" "$remote_env" >/dev/null
  "${ADB[@]}" shell "chmod 600 '$remote_env'"
  echo "Weather credentials installed in the private board data directory."
fi

echo "Verified ${#FILES[@]} files. Starting Vayumitra..."
"${ADB[@]}" shell "arduino-app-cli app start $APP_ID"
"${ADB[@]}" shell 'arduino-app-cli app ps'
echo "Deployment finished. View live logs with:"
echo "  adb -s $SERIAL shell arduino-app-cli app logs $APP_ID --follow"
