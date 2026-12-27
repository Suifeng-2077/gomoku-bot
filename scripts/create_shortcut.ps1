[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# scripts\ 的上一级目录就是项目根目录。
$projectRoot = Split-Path -Parent $PSScriptRoot
$targetBat = Join-Path $projectRoot '启动五子棋机器人.bat'
if (-not (Test-Path -LiteralPath $targetBat -PathType Leaf)) {
    throw "找不到启动脚本：$targetBat"
}

$desktop = [Environment]::GetFolderPath('Desktop')
if ([string]::IsNullOrWhiteSpace($desktop)) {
    throw '无法定位当前用户的桌面目录。'
}
$shortcutPath = Join-Path $desktop '五子棋机器人.lnk'

$chromeCandidates = @()
if ($env:ProgramFiles) {
    $chromeCandidates += Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'
}
if (${env:ProgramFiles(x86)}) {
    $chromeCandidates += Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe'
}
if ($env:LOCALAPPDATA) {
    $chromeCandidates += Join-Path $env:LOCALAPPDATA 'Google\Chrome\Application\chrome.exe'
}

$iconLocation = $null
foreach ($candidate in $chromeCandidates) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
        $iconLocation = "$candidate,0"
        break
    }
}

if (-not $iconLocation) {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($pythonCommand -and $pythonCommand.Source -and (Test-Path -LiteralPath $pythonCommand.Source -PathType Leaf)) {
        $iconLocation = "$($pythonCommand.Source),0"
    }
}

# CreateShortcut + Save 会覆盖同名快捷方式；先删除旧文件，保证图标等字段也被刷新。
if (Test-Path -LiteralPath $shortcutPath) {
    Remove-Item -LiteralPath $shortcutPath -Force
}

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $targetBat
$shortcut.WorkingDirectory = $projectRoot
$shortcut.Description = '五子棋机器人 - Rapfi 引擎与 gomoku.com 自动对弈'
if ($iconLocation) {
    $shortcut.IconLocation = $iconLocation
}
$shortcut.Save()

Write-Host "桌面快捷方式已创建：$shortcutPath"
