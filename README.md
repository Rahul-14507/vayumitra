# Vayumitra

An offline-first farm decision twin for the Arduino UNO Q. See [PROJECT_PLAN.md](PROJECT_PLAN.md) for the project scope and roadmap.

## Phase 0 — Bridge communication

The app currently checks both directions of the onboard Bridge, with no external sensors required.

- `python/main.py` runs on the UNO Q's Linux processor. It sends an integer ping every two seconds and checks the value returned by the MCU.
- `sketch/sketch.ino` runs on the STM32. It echoes pings and independently sends a heartbeat with a counter and MCU uptime every three seconds.
- Each received ping triggers a brief expanding diamond on the built-in LED matrix at brightness level 2 of 7. The animation runs without delaying heartbeat transmission.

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

The deployment script stops the running Vayumitra app, transfers tracked and new non-ignored project files, verifies every uploaded file against its local SHA-256 hash, and restarts the app through the board's App CLI. You do not need to commit changes first. It preserves board runtime data and caches. Deleted local source files are not automatically removed from the board.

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

The CLI builds and flashes the C++ sketch onto the STM32 and starts the Python application under Linux. Run `./deploy.ps1` again whenever you want to deploy local changes.

See the official [Android Platform-Tools download](https://developer.android.com/tools/releases/platform-tools), [App CLI guide](https://docs.arduino.cc/software/app-lab/cli/cli) and [Bridge API reference](https://docs.arduino.cc/software/app-lab/bridge/bridge-api).




