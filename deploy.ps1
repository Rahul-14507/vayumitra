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

Write-Host 'Building the production React frontend...'
Push-Location (Join-Path $PSScriptRoot 'frontend')
try {
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) {
        throw 'Frontend build failed. Run npm ci in frontend if dependencies are missing.'
    }
} finally {
    Pop-Location
}

# Include application source and freshly built static assets. The frontend
# toolchain stays on the PC; only its production build is needed on the UNO Q.
$sourceFiles = @(git -C $PSScriptRoot ls-files --cached --others --exclude-standard)
if ($LASTEXITCODE -ne 0) {
    throw 'Unable to list project files with Git.'
}
$files = @($sourceFiles | Sort-Object -Unique | Where-Object {
    $_ -notin @('deploy.ps1', '.gitignore') -and
    $_ -notmatch '^(frontend|python/static|tests)/' -and
    $_ -notmatch '(^|/)(data|\.cache|\.venv|__pycache__|node_modules|\.env[^/]*)(/|$)' -and
    (Test-Path -LiteralPath (Join-Path $PSScriptRoot $_) -PathType Leaf)
})
$staticDirectory = Join-Path $PSScriptRoot 'python/static'
$files += @(Get-ChildItem -LiteralPath $staticDirectory -File -Recurse | ForEach-Object {
    $_.FullName.Substring($PSScriptRoot.Length + 1).Replace('\', '/')
})

foreach ($required in @('app.yaml', 'python/main.py', 'python/requirements.txt', 'python/static/index.html', 'sketch/sketch.ino', 'sketch/sketch.yaml')) {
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

$localEnv = Join-Path $PSScriptRoot '.env'
if (Test-Path -LiteralPath $localEnv) {
    $keyLine = @(Get-Content -LiteralPath $localEnv | Where-Object {
        $_ -match '^\s*GOOGLE_WEATHER_API_KEY\s*=(.*)$' -and $Matches[1].Trim().Trim([char]34, [char]39)
    })
    if ($keyLine.Count -gt 0) {
        $remoteEnv = "$remoteRoot/data/.env"
        Invoke-Adb shell "mkdir -p $(ConvertTo-ShellPath "$remoteRoot/data")"
        Invoke-Adb push $localEnv $remoteEnv
        Invoke-Adb shell "chmod 600 $(ConvertTo-ShellPath $remoteEnv)"
        Write-Host 'Weather credentials installed in the private board data directory.'
    }
}

Write-Host "Verified $($files.Count) files. Starting Vayumitra..."
Invoke-Adb shell "arduino-app-cli app start $appId"
Invoke-Adb shell 'arduino-app-cli app ps'
Write-Host 'Deployment finished. View live logs with:'
Write-Host "  & '$adb' -s $Serial shell arduino-app-cli app logs $appId --follow"
