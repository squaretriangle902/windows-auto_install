<#
.SYNOPSIS
    Собирает dist\autounattend.xml из autounattend.template.xml и config\settings.psd1.

.DESCRIPTION
    Единственный способ получить answer-файл для деплоя: dist перезаписывается
    при каждой сборке. Правки вносим в шаблон и в настройки.

.EXAMPLE
    .\tools\Build-Unattend.ps1
#>
[CmdletBinding()]
param(
    [string] $ConfigPath,
    [string] $TemplatePath,
    [string] $OutputPath
)

$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $ConfigPath)   { $ConfigPath   = Join-Path $repoRoot 'config\settings.psd1' }
if (-not $TemplatePath) { $TemplatePath = Join-Path $repoRoot 'autounattend.template.xml' }
if (-not $OutputPath)   { $OutputPath   = Join-Path $repoRoot 'dist\autounattend.xml' }

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$config   = Import-PowerShellDataFile -Path (Resolve-Path -LiteralPath $ConfigPath).Path
$template = [System.IO.File]::ReadAllText((Resolve-Path -LiteralPath $TemplatePath).Path)

if ($config.PasswordPlainText) {
    $passwordValue = [string] $config.UserPassword
    $plainTextFlag = 'true'
}
else {
    $passwordValue = [Convert]::ToBase64String([System.Text.Encoding]::Unicode.GetBytes([string] $config.UserPassword))
    $plainTextFlag = 'false'
}

$tokens = [ordered] @{
    UILanguage        = $config.UILanguage
    SystemLocale      = $config.SystemLocale
    UserLocale        = $config.UserLocale
    InputLocales      = $config.InputLocales
    DiskNumber        = $config.DiskNumber
    ImageIndex        = $config.ImageIndex
    ProductKey        = $config.ProductKey
    Organization      = $config.Organization
    ComputerName      = $config.ComputerName
    TimeZone          = $config.TimeZone
    UserName          = $config.UserName
    UserDisplayName   = $config.UserDisplayName
    PasswordValue     = $passwordValue
    PasswordPlainText = $plainTextFlag
}

$result = $template
foreach ($key in $tokens.Keys) {
    $result = $result.Replace('{{' + $key + '}}', [string] $tokens[$key])
}

$leftover = [regex]::Matches($result, '\{\{[A-Za-z]+\}\}')
if ($leftover.Count -gt 0) {
    $names = (($leftover | ForEach-Object { $_.Value }) | Select-Object -Unique) -join ', '
    throw ('В шаблоне остались неизвестные токены: ' + $names)
}

# Well-formedness проверяем до записи
$null = [xml] $result

$outDir = Split-Path -Parent $OutputPath
if (-not (Test-Path -LiteralPath $outDir)) {
    $null = New-Item -ItemType Directory -Path $outDir
}

# Setup требует UTF-8 с BOM для не-ASCII содержимого шаблона
$utf8Bom = New-Object System.Text.UTF8Encoding($true)
[System.IO.File]::WriteAllText($OutputPath, $result, $utf8Bom)

Write-Host ('[build] ' + $OutputPath)
Write-Host ('        DiskID=' + $config.DiskNumber + '  ImageIndex=' + $config.ImageIndex + '  User=' + $config.UserName + '  UILanguage=' + $config.UILanguage)
