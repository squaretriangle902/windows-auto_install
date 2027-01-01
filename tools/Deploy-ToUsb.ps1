<#
.SYNOPSIS
    Раскладывает собранный answer-файл и payload на загрузочную флешку.

.DESCRIPTION
    Цель ищется в порядке: -TargetRoot, -DriveLetter, метка тома MediaLabel
    из config\settings.psd1. Перед копированием проверяется, что перед нами
    действительно медиа Windows 11 (sources\install.wim, efi\boot\bootx64.efi).

.PARAMETER TargetRoot
    Полный путь к корню медиа. Для тестов и нестандартных случаев
    (например, смонтированный ISO).

.PARAMETER Force
    Разрешить запись в НЕ съёмный диск.

.EXAMPLE
    .\tools\Deploy-ToUsb.ps1 -WhatIf
    .\tools\Deploy-ToUsb.ps1
    .\tools\Deploy-ToUsb.ps1 -DriveLetter E
    .\tools\Deploy-ToUsb.ps1 -TargetRoot C:\dev\_deploytest -Force
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string] $DriveLetter = '',
    [string] $TargetRoot  = '',
    [string] $ConfigPath,
    [switch] $SkipBuild,
    [switch] $Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $ConfigPath) { $ConfigPath = Join-Path $repoRoot 'config\settings.psd1' }

$config = Import-PowerShellDataFile -Path (Resolve-Path -LiteralPath $ConfigPath).Path

function Resolve-Target {
    param(
        [string] $Root,
        [string] $Letter,
        [string] $Label
    )

    if ($Root) {
        if (-not (Test-Path -LiteralPath $Root)) { throw ('Каталог ' + $Root + ' не существует') }
        return (Resolve-Path -LiteralPath $Root).Path.TrimEnd('\') + '\'
    }

    if ($Letter) {
        $drive = $Letter.TrimEnd(':', '\') + ':\'
        if (-not (Test-Path -LiteralPath $drive)) { throw ('Диск ' + $drive + ' недоступен') }
        return $drive
    }

    $removable = @([System.IO.DriveInfo]::GetDrives() | Where-Object { $_.DriveType -eq 'Removable' -and $_.IsReady })
    $match = @($removable | Where-Object { $_.VolumeLabel -eq $Label })

    if ($match.Count -eq 0) {
        if ($removable.Count -eq 0) { $found = 'нет готовых съёмных дисков' }
        else { $found = ($removable | ForEach-Object { $_.Name + ' [' + $_.VolumeLabel + ']' }) -join ', ' }
        throw ('Не найдена флешка с меткой "' + $Label + '". Доступно: ' + $found + '. Укажите -DriveLetter или -TargetRoot.')
    }
    if ($match.Count -gt 1) {
        throw ('Несколько съёмных дисков с меткой "' + $Label + '". Укажите -DriveLetter.')
    }
    return $match[0].Name
}

# ============================ сборка ============================
if (-not $SkipBuild) {
    $buildScript = Join-Path $PSScriptRoot 'Build-Unattend.ps1'
    & $buildScript
}

$answerFile = Join-Path $repoRoot 'dist\autounattend.xml'
if (-not (Test-Path -LiteralPath $answerFile)) {
    throw ('Нет ' + $answerFile + '. Запустите tools\Build-Unattend.ps1')
}

# ============================ поиск и проверка цели ============================
$target = Resolve-Target -Root $TargetRoot -Letter $DriveLetter -Label $config.MediaLabel
Write-Host ('Цель: ' + $target)

$requiredFiles = @('sources\install.wim', 'sources\boot.wim', 'efi\boot\bootx64.efi', 'bootmgr')
foreach ($relative in $requiredFiles) {
    if (-not (Test-Path -LiteralPath ($target + $relative))) {
        throw ('Это не похоже на медиа Windows 11: отсутствует ' + $relative)
    }
}

$isRemovable = $false
try {
    $isRemovable = ([System.IO.DriveInfo]::new($target)).DriveType -eq 'Removable'
}
catch {
    $isRemovable = $false
}
if (-not $isRemovable -and -not $Force) {
    throw ('Цель ' + $target + ' не является съёмным диском. Если это осознанно, повторите с -Force.')
}

$oemSource = Join-Path $repoRoot 'payload\oem'
$oemTarget = $target + 'sources\$OEM$'

# ============================ деплой ============================
if ($PSCmdlet.ShouldProcess($target, 'Развернуть autounattend.xml и $OEM$ payload')) {

    Copy-Item -LiteralPath $answerFile -Destination ($target + 'autounattend.xml') -Force
    Write-Host ('  + ' + $target + 'autounattend.xml')

    if (Test-Path -LiteralPath $oemSource) {
        if (-not (Test-Path -LiteralPath $oemTarget)) {
            $null = New-Item -ItemType Directory -Path $oemTarget
        }
        Copy-Item -Path (Join-Path $oemSource '*') -Destination $oemTarget -Recurse -Force

        $files = @(Get-ChildItem -LiteralPath $oemSource -Recurse -File)
        Write-Host ('  + ' + $oemTarget + ' (' + $files.Count + ' файл(ов))')
        foreach ($file in $files) {
            Write-Host ('      ' + $file.FullName.Substring($oemSource.Length))
        }
    }
    else {
        Write-Host '  payload\oem отсутствует — копировать нечего'
    }

    # $OEM$\$$\Panther\unattend.xml перекрывает specialize/oobeSystem из autounattend.xml
    $legacy = $oemTarget + '\$$\Panther\unattend.xml'
    if (Test-Path -LiteralPath $legacy) {
        $backup = $legacy + '.bak'
        Move-Item -LiteralPath $legacy -Destination $backup -Force
        Write-Warning ('Конфликтующий ' + $legacy + ' переименован в ' + $backup)
    }

    # ============================ пост-проверка ============================
    $raw = [System.IO.File]::ReadAllText($target + 'autounattend.xml')
    $null = [xml] $raw
    if ($raw -match '\{\{[A-Za-z]+\}\}') {
        throw 'На цель попал файл с необработанными токенами'
    }
    Write-Host '[ok] Деплой завершён, XML на цели корректен'
}
else {
    Write-Host '[whatif] Изменения не вносились'
}
