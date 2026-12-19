# Vayumitra

An offline-first farm decision twin for the Arduino UNO Q. See [TASK.md](TASK.md) for the active implementation roadmap and [PROJECT_PLAN.md](PROJECT_PLAN.md) for the detailed design.

## Local development

The frontend uses React and Vite, and the backend uses FastAPI with Uvicorn. Install Python 3.13 or newer and a Node.js version supported by Vite 7 (Node 22.12+ recommended). From the repository root in PowerShell, install the declared dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r python/requirements.txt
npm.cmd --prefix frontend ci
```

Run the local API in one terminal and the Vite development server in another:

```powershell
.\.venv\Scripts\python.exe -m uvicorn --app-dir python api:app --host 127.0.0.1 --port 8000 --reload
```

```powershell
npm.cmd --prefix frontend run dev
```

Open `http://localhost:5173` for the React development UI. Vite proxies `/api` to port 8000. The local API reports its actual runtime status, and Bridge readings are unavailable in local mode.

To test the production layout on the PC, run `npm.cmd --prefix frontend run build`, restart the local API if it was launched before the build, and open `http://127.0.0.1:8000`. FastAPI serves the generated `python/static` files and API on the same origin, allowing the phone to use a single URL once Stage 2 is complete. The production frontend has no external runtime dependencies.

| Endpoint | Response |
| --- | --- |
| `GET /` | Built React application |
| `GET /api/health` | API readiness and service identifier |
| `GET /api/status` | Runtime mode, server uptime, live Bridge state and last ping/heartbeat if available |
| `GET /docs` | Interactive API documentation |

## Phase 0 — Bridge communication

The board-side runtime continues to check both directions of the onboard Bridge, with no external sensors required.

- `python/main.py` runs on the UNO Q's Linux processor. It sends an integer ping every two seconds and checks the value returned by the MCU.
- `sketch/sketch.ino` runs on the STM32. It echoes pings and independently sends a heartbeat with a counter and MCU uptime every three seconds.
- Each received ping triggers a brief double-beating heart on the built-in LED matrix at brightness level 2 of 7. The animation runs without delaying heartbeat transmission.

In the App Lab Python console, expect repeating messages such as:

```text
Vayumitra Phase 0: Bridge test
[Python -> MCU -> Python] Ping 1: OK
[MCU -> Python] Heartbeat 4, uptime=12000 ms
```

The heartbeat counter may start above 1 because the sketch can start before Python. Phase 0 passes when both messages continue to appear on the physical UNO Q.

**Hardware verification:** Phase 0 passed on the UNO Q named `tommy` using Arduino App Lab 0.13.0 over USB. The Python console showed repeated successful pings and independent MCU heartbeats at 3000, 6000 and 9000 ms of uptime.

## Local development and deployment

This Git repository is the local source of truth. The board runs its own copy of the App in `/home/arduino/ArduinoApps/vayumitra`. Saving a file on the PC does not automatically update that copy.

### Using Arduino App Lab

Connect the UNO Q over USB, select the board, and open the existing Vayumitra app. For a small change, copy the contents of the modified local file into the corresponding App Lab editor, save it, and click **Run**. App Lab writes the source to the board and handles the firmware build and Python launch. The CLI workflow below is better suited to transferring multiple files as the project grows.

### USB deployment from Windows (ADB)

Connect the UNO Q with a USB-C data cable. From this repository in PowerShell, check the connection and deploy your current local files with:

```powershell
.\.cache\platform-tools\adb.exe devices
.\deploy.ps1
```

The deployment script builds the React production assets before stopping the running Vayumitra app, transfers the application files and generated assets, verifies every uploaded file against its local SHA-256 hash, and restarts the app through the board's App CLI. You do not need to commit changes first. Install the frontend dependencies with `npm.cmd --prefix frontend ci` before deploying. The script preserves board runtime data and caches. Deleted local source files are not automatically removed from the board.

If multiple ADB devices are connected, select the UNO Q explicitly using `./deploy.ps1 -Serial <device-serial>`.

ADB is installed locally under `.cache/platform-tools`, which is ignored by Git. To recreate that installation after cloning the repository or clearing the cache, download the official Windows Platform-Tools package and extract it:

```powershell
New-Item -ItemType Directory -Path .cache -Force | Out-Null
curl.exe --fail --location --output .cache\platform-tools-windows.zip https://dl.google.com/android/repository/platform-tools-latest-windows.zip
Expand-Archive -LiteralPath .cache\platform-tools-windows.zip -DestinationPath .cache
```

The script also supports an `adb.exe` already installed on your PATH. To open a board shell or follow the app's Python logs directly:

```powershell
.\.cache\platform-tools\adb.exe shell
.\.cache\platform-tools\adb.exe shell arduino-app-cli app logs user:vayumitra --follow
```

The CLI builds and flashes the C++ sketch onto the STM32 and starts `python/main.py` under Linux. That entry point serves the built React files and the API on port 8000 while running the existing Arduino Bridge loop. Run `./deploy.ps1` when a meaningful change is ready for board testing, in line with the deployment policy in [TASK.md](TASK.md).

See the official [Android Platform-Tools download](https://developer.android.com/tools/releases/platform-tools), [App CLI guide](https://docs.arduino.cc/software/app-lab/cli/cli) and [Bridge API reference](https://docs.arduino.cc/software/app-lab/bridge/bridge-api).




