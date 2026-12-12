param(
    [string]$ExecutablePath
)
$ErrorActionPreference = 'Stop'
if (-not $ExecutablePath) {
    $ExecutablePath = Join-Path $PSScriptRoot 'AudioTower.exe'
    if (-not (Test-Path -LiteralPath $ExecutablePath)) {
        $ExecutablePath = Join-Path $PSScriptRoot '..\dist\AudioTower\AudioTower.exe'
    }
}
if (-not (Test-Path -LiteralPath $ExecutablePath -PathType Leaf)) {
    throw "EXE not found: $ExecutablePath. Run build.bat first."
}
# The installed EXE and shortcut remain usable even while WSL is shut down.
$installDirectory = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Programs\AudioTower'
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
if ([string]::IsNullOrWhiteSpace($desktop)) { throw 'Windows Desktop folder could not be resolved.' }
New-Item -ItemType Directory -Force -Path $installDirectory | Out-Null
New-Item -ItemType Directory -Force -Path $desktop | Out-Null
$destination = Join-Path $installDirectory 'AudioTower.exe'
$runtime = Join-Path $installDirectory '_internal'
$source = Join-Path (Split-Path -Parent $ExecutablePath) '_internal'
if (Get-Process -Name AudioTower -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $destination }) {
    throw 'Close Audio Tower before updating.'
}
# Copy first. A failed transfer from WSL must leave the working installation intact.
$id = [guid]::NewGuid().ToString('N')
$stage = Join-Path $installDirectory "stage-$id"
New-Item -ItemType Directory -Path $stage | Out-Null
$stagedExe = Join-Path $stage 'AudioTower.exe'
$stagedRuntime = Join-Path $stage '_internal'
Copy-Item -LiteralPath $ExecutablePath -Destination $stagedExe
Copy-Item -LiteralPath $source -Destination $stagedRuntime -Recurse -Force
foreach ($file in @('PySide6\plugins\platforms\qwindows.dll', 'tune\ta_tune.dll', 'audio\VolumeBooster.ConsoleHost.exe')) {
    if (-not (Test-Path -LiteralPath (Join-Path $stagedRuntime $file) -PathType Leaf)) {
        throw "Incomplete runtime: $file"
    }
}
$backupDir = Join-Path $installDirectory "previous-$id"
$oldExe = Join-Path $backupDir 'AudioTower.exe'
$oldRuntime = Join-Path $backupDir '_internal'
if (Test-Path -LiteralPath $destination) {
    New-Item -ItemType Directory -Path $backupDir | Out-Null
    Move-Item -LiteralPath $destination -Destination $oldExe
    Write-Host "Backup: $backupDir"
} elseif (Test-Path -LiteralPath $runtime) {
    throw "Unexpected runtime without launcher: $runtime"
}
try {
    if (Test-Path -LiteralPath $runtime) {
        Move-Item -LiteralPath $runtime -Destination $oldRuntime
    }
    Move-Item -LiteralPath $stagedRuntime -Destination $runtime
    Move-Item -LiteralPath $stagedExe -Destination $destination
} catch {
    if (-not (Test-Path -LiteralPath $stagedRuntime)) {
        Move-Item -LiteralPath $runtime -Destination $stagedRuntime
    }
    if (Test-Path -LiteralPath $oldRuntime) {
        Move-Item -LiteralPath $oldRuntime -Destination $runtime
    }
    if (Test-Path -LiteralPath $oldExe) {
        Move-Item -LiteralPath $oldExe -Destination $destination
    }
    throw
}
[System.IO.Directory]::Delete($stage)
$shell = New-Object -ComObject WScript.Shell
$shortcutPath = Join-Path $desktop 'Audio Tower.lnk'
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $destination
$shortcut.WorkingDirectory = $installDirectory
$iconSource = Join-Path $runtime 'assets\audio-tower.ico'
if (Test-Path -LiteralPath $iconSource) {
    # A content-specific path prevents Explorer from reusing an older cached icon.
    $iconHash = (Get-FileHash -LiteralPath $iconSource -Algorithm SHA256).Hash.Substring(0, 12)
    $iconTarget = Join-Path $installDirectory "audio-tower-$iconHash.ico"
    Copy-Item -LiteralPath $iconSource -Destination $iconTarget -Force
    $shortcut.IconLocation = "$iconTarget,0"
} else {
    $shortcut.IconLocation = "$destination,0"
}
$shortcut.Description = 'Audio Tower · 소리 지도, 앱별 믹서와 녹음실'
$shortcut.Save()

# The app was briefly named in Korean; drop that shortcut once it points at this same EXE.
$koreanLink = Join-Path $desktop '오디오 관제탑.lnk'
if ((Test-Path -LiteralPath $koreanLink -PathType Leaf) -and
    ($shell.CreateShortcut($koreanLink).TargetPath -eq $destination)) {
    Remove-Item -LiteralPath $koreanLink
}

# Keep the previous installation available for rollback, with its shortcut off the desktop.
$previous = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Programs\SpeakingRecorder'
$oldLink = Join-Path $desktop 'Speaking Recorder.lnk'
if ((Test-Path -LiteralPath $oldLink -PathType Leaf) -and
    ($shell.CreateShortcut($oldLink).TargetPath -eq (Join-Path $previous 'Speaking_Recorder.exe')) -and
    (Test-Path -LiteralPath $previous -PathType Container) -and
    ($shell.CreateShortcut($shortcutPath).TargetPath -eq $destination)) {
    $backup = Join-Path $previous ("Speaking Recorder-" + [guid]::NewGuid().ToString('N') + ".lnk")
    Move-Item -LiteralPath $oldLink -Destination $backup
}
Write-Host "Installed: $destination"
Write-Host "Shortcut: $shortcutPath"
