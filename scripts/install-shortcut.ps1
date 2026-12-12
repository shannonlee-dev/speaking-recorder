param(
    [string]$ExecutablePath = (Join-Path $PSScriptRoot '..\dist\AudioTower.exe')
)
$ErrorActionPreference = 'Stop'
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
Copy-Item -LiteralPath $ExecutablePath -Destination $destination -Force
$shell = New-Object -ComObject WScript.Shell
$shortcutPath = Join-Path $desktop 'Audio Tower.lnk'
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $destination
$shortcut.WorkingDirectory = $installDirectory
$iconSource = Join-Path $PSScriptRoot '..\assets\audio-tower.ico'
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
