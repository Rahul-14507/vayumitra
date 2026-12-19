[CmdletBinding()]
param(
    [string]$Serial
)

$ErrorActionPreference = 'Stop'
$appId = 'user:vayumitra'
$remoteRoot = '/home/arduino/ArduinoApps/vayumitra'
$localAdb = Join-Path $PSScriptRoot '.cache/platform-tools/adb.exe'

if (Test-Path -LiteralPath $localAdb) {
    $adb = $localAdb
} else {
    $adbCommand = Get-Command adb.exe -ErrorAction SilentlyContinue
    if (-not $adbCommand) {
        throw 'ADB is missing. Follow the setup instructions in README.md.'
    }
    $adb = $adbCommand.Source
}

$deviceArguments = @()

function Invoke-Adb {
    & $adb @deviceArguments @args
    if ($LASTEXITCODE -ne 0) {
        throw "ADB command failed (exit $LASTEXITCODE): $args"
    }
}

function ConvertTo-ShellPath([string]$Path) {
    return "'" + $Path.Replace("'", "'\''") + "'"
}

$devices = @(Invoke-Adb devices | ForEach-Object {
    if ($_ -match '^([^\s]+)\s+device\s*$') {
        $Matches[1]
    }
})

if (-not $Serial) {
    if ($devices.Count -ne 1) {
        throw 'Connect exactly one authorized ADB device, or pass -Serial with the UNO Q serial.'
    }
    $Serial = $devices[0]
} elseif ($Serial -notin $devices) {
    throw "ADB device '$Serial' is not connected and authorized."
}

$deviceArguments = @('-s', $Serial)
$hostname = Invoke-Adb shell hostname
Invoke-Adb shell 'command -v arduino-app-cli' | Out-Null
Write-Host "Deploying Vayumitra to $hostname ($Serial)"

# Include tracked and new, non-ignored project files. Runtime data and
# host-side deployment tooling are excluded from the board copy.
$files = @(git -C $PSScriptRoot ls-files --cached --others --exclude-standard | Sort-Object -Unique | Where-Object {
    $_ -notin @('deploy.ps1', '.gitignore') -and
    $_ -notmatch '(^|/)(data|\.cache|__pycache__)(/|$)' -and
    (Test-Path -LiteralPath (Join-Path $PSScriptRoot $_) -PathType Leaf)
})
if ($LASTEXITCODE -ne 0) {
    throw 'Unable to list project files with Git.'
}
foreach ($required in @('app.yaml', 'python/main.py', 'sketch/sketch.ino', 'sketch/sketch.yaml')) {
    if ($required -notin $files) {
        throw "Missing required application file: $required"
    }
}

$apps = (Invoke-Adb shell 'arduino-app-cli app ps --all --format json' | Out-String | ConvertFrom-Json).apps
$currentApp = $apps | Where-Object { $_.name -eq 'vayumitra' -and -not $_.example -and -not $_.release }
if ($currentApp -and $currentApp.status -ne 'stopped') {
    Write-Host 'Stopping Vayumitra before updating its source...'
    Invoke-Adb shell "arduino-app-cli app stop $appId"
}

foreach ($file in $files) {
    $localPath = Join-Path $PSScriptRoot $file
    $remotePath = "$remoteRoot/$file"
    $remoteDirectory = $remotePath.Substring(0, $remotePath.LastIndexOf('/'))
    Invoke-Adb shell "mkdir -p $(ConvertTo-ShellPath $remoteDirectory)"
    Invoke-Adb push $localPath $remotePath

    $localHash = (Get-FileHash -LiteralPath $localPath -Algorithm SHA256).Hash
    $remoteHash = ((Invoke-Adb shell "sha256sum $(ConvertTo-ShellPath $remotePath)") -split '\s+')[0]
    if ($localHash -ne $remoteHash) {
        throw "File verification failed: $file"
    }
}

Write-Host "Verified $($files.Count) files. Starting Vayumitra..."
Invoke-Adb shell "arduino-app-cli app start $appId"
Invoke-Adb shell 'arduino-app-cli app ps'
Write-Host 'Deployment finished. View live logs with:'
Write-Host "  & '$adb' -s $Serial shell arduino-app-cli app logs $appId --follow"
