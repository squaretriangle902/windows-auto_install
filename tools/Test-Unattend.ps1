<#
.SYNOPSIS
    Проверяет собранный answer-файл и, если указан -DriveLetter, сверяет его
    с реальной флешкой: язык интерфейса из sources\lang.ini, наличие индекса
    образа в sources\install.wim, конфликтующие $OEM$\$$\Panther\unattend.xml.

.EXAMPLE
    .\tools\Test-Unattend.ps1
    .\tools\Test-Unattend.ps1 -DriveLetter E
#>
[CmdletBinding()]
param(
    [string] $AnswerFile,
    [string] $DriveLetter = ''
)

$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $AnswerFile) { $AnswerFile = Join-Path $repoRoot 'dist\autounattend.xml' }

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$script:errorCount   = 0
$script:warningCount = 0

function Add-Error {
    param([string] $Message)
    $script:errorCount++
    Write-Host ('[error] ' + $Message) -ForegroundColor Red
}
function Add-Warning {
    param([string] $Message)
    $script:warningCount++
    Write-Host ('[warn ] ' + $Message) -ForegroundColor Yellow
}
function Add-Ok {
    param([string] $Message)
    Write-Host ('[ok   ] ' + $Message) -ForegroundColor Green
}

# Читает список образов из XML-манифеста WIM (без DISM и без прав администратора)
function Get-WimImageList {
    param([Parameter(Mandatory = $true)][string] $Path)

    $length     = (Get-Item -LiteralPath $Path).Length
    $tailLength = [int][Math]::Min([long]4194304, $length)
    $start      = $length - $tailLength
    if (($start % 2) -ne 0) { $start++; $tailLength-- }

    $stream = [System.IO.File]::OpenRead($Path)
    try {
        $stream.Position = $start
        $buffer = New-Object byte[] $tailLength
        $read   = 0
        while ($read -lt $tailLength) {
            $chunk = $stream.Read($buffer, $read, $tailLength - $read)
            if ($chunk -le 0) { break }
            $read += $chunk
        }
    }
    finally {
        $stream.Close()
    }

    $text  = [System.Text.Encoding]::Unicode.GetString($buffer, 0, ($read - ($read % 2)))
    $index = $text.LastIndexOf('<WIM>')
    if ($index -lt 0) { return @() }

    $xmlText = $text.Substring($index)
    $end     = $xmlText.IndexOf('</WIM>')
    if ($end -gt 0) { $xmlText = $xmlText.Substring(0, $end + 6) }

    $document = [xml] $xmlText
    return @($document.WIM.IMAGE | ForEach-Object { [pscustomobject] @{ Index = [int] $_.INDEX; Name = [string] $_.NAME } })
}

# ============================ answer-файл ============================
Write-Host ('Файл: ' + $AnswerFile)
if (-not (Test-Path -LiteralPath $AnswerFile)) {
    throw ('Не найден ' + $AnswerFile + '. Сначала запустите tools\Build-Unattend.ps1')
}

$raw = [System.IO.File]::ReadAllText($AnswerFile)

$doc = $null
try {
    $doc = [xml] $raw
    Add-Ok 'XML well-formed'
}
catch {
    Add-Error ('XML не парсится: ' + $_.Exception.Message)
}

if ($null -eq $doc) {
    Write-Host ''
    Write-Host ('Итог: ошибок ' + $script:errorCount + ', предупреждений ' + $script:warningCount)
    exit 1
}

$ns = New-Object System.Xml.XmlNamespaceManager($doc.NameTable)
$ns.AddNamespace('u', 'urn:schemas-microsoft-com:unattend')

if ($raw -match '\{\{[A-Za-z]+\}\}') {
    Add-Error 'В файле остались необработанные токены {{...}}'
}
else {
    Add-Ok 'Токенов не осталось'
}

foreach ($pass in @('windowsPE', 'specialize', 'oobeSystem')) {
    $node = $doc.SelectSingleNode('/u:unattend/u:settings[@pass="' + $pass + '"]', $ns)
    if ($null -ne $node) { Add-Ok ('pass "' + $pass + '"') } else { Add-Error ('Нет settings pass="' + $pass + '"') }
}

$requiredNodes = [ordered] @{
    'WillWipeDisk'        = '//u:settings[@pass="windowsPE"]//u:DiskConfiguration/u:Disk/u:WillWipeDisk'
    'CreatePartitions'    = '//u:settings[@pass="windowsPE"]//u:DiskConfiguration/u:Disk/u:CreatePartitions/u:CreatePartition'
    'ImageInstall'        = '//u:settings[@pass="windowsPE"]//u:ImageInstall/u:OSImage'
    'InstallTo'           = '//u:settings[@pass="windowsPE"]//u:ImageInstall/u:OSImage/u:InstallTo'
    'AcceptEula'          = '//u:settings[@pass="windowsPE"]//u:UserData/u:AcceptEula'
    'ProductKey'          = '//u:settings[@pass="windowsPE"]//u:UserData/u:ProductKey/u:Key'
    'OOBE'                = '//u:settings[@pass="oobeSystem"]//u:OOBE'
    'LocalAccount'        = '//u:settings[@pass="oobeSystem"]//u:LocalAccounts/u:LocalAccount'
    'FirstLogonCommands'  = '//u:settings[@pass="oobeSystem"]//u:FirstLogonCommands/u:SynchronousCommand'
}

foreach ($name in $requiredNodes.Keys) {
    if ($null -ne $doc.SelectSingleNode($requiredNodes[$name], $ns)) { Add-Ok $name }
    else { Add-Error ('Отсутствует обязательный элемент: ' + $name) }
}

# ============================ предупреждения ============================
if ($raw -match 'HideLocalAccountScreen') {
    Add-Warning 'HideLocalAccountScreen действует только в Windows Server, в клиентской Win11 игнорируется'
}
if ($raw -match 'BypassNRO') {
    Add-Warning 'BypassNRO в сборках 24H2+ не работает: на экране сети нажмите Shift+F10 и введите start ms-cxh:localonly'
}
$wipeNode = $doc.SelectSingleNode('//u:settings[@pass="windowsPE"]//u:DiskConfiguration/u:Disk/u:WillWipeDisk', $ns)
if ($null -ne $wipeNode -and $wipeNode.InnerText -eq 'true') {
    Add-Warning 'WillWipeDisk=true: все данные на диске из DiskID будут уничтожены'
}
if ($raw -notmatch '<Password>') {
    Add-Warning 'Учётная запись создаётся без пароля: локальный вход без ввода пароля, Windows может предложить настроить PIN'
}

# ============================ сверка с медиа ============================
if ($DriveLetter) {
    $root = $DriveLetter.TrimEnd(':', '\') + ':\'
    Write-Host ''
    Write-Host ('Медиа: ' + $root)

    if (-not (Test-Path -LiteralPath $root)) {
        Add-Error ('Диск ' + $root + ' недоступен')
    }
    else {
        $installWim = $root + 'sources\install.wim'
        if (-not (Test-Path -LiteralPath $installWim)) {
            Add-Error 'На медиа нет sources\install.wim'
        }

        # Язык интерфейса должен быть в sources\lang.ini
        $uiNode = $doc.SelectSingleNode('//u:component[@name="Microsoft-Windows-International-Core-WinPE"]/u:UILanguage', $ns)
        if ($null -eq $uiNode) {
            Add-Error 'В answer-файле нет UILanguage для windowsPE'
        }
        else {
            $ui = $uiNode.InnerText
            if ($raw -match '<UILanguage>(?<v>[^<]+)</UILanguage>' -and $Matches['v'] -ne $ui) {
                Add-Warning ('UILanguage в windowsPE и oobeSystem различаются: ' + $ui + ' / ' + $Matches['v'])
            }
            $langIni = $root + 'sources\lang.ini'
            if (Test-Path -LiteralPath $langIni) {
                $langText = [System.IO.File]::ReadAllText($langIni)
                if ($langText -match ('(?im)^\s*' + [regex]::Escape($ui) + '\s*=')) {
                    Add-Ok ('UILanguage "' + $ui + '" есть в sources\lang.ini')
                }
                else {
                    Add-Error ('UILanguage "' + $ui + '" отсутствует в sources\lang.ini — установка не стартует')
                }
            }
        }

        # Индекс/имя образа должен существовать в install.wim
        $imageIndex = 0
        $imageName  = ''
        $metadata   = $doc.SelectNodes('//u:settings[@pass="windowsPE"]//u:ImageInstall/u:OSImage/u:InstallFrom/u:MetaData', $ns)
        foreach ($meta in $metadata) {
            $keyNode   = $meta.SelectSingleNode('u:Key', $ns)
            $valueNode = $meta.SelectSingleNode('u:Value', $ns)
            if ($null -eq $keyNode -or $null -eq $valueNode) { continue }
            if ($keyNode.InnerText -eq '/IMAGE/INDEX') { $imageIndex = [int] $valueNode.InnerText }
            if ($keyNode.InnerText -eq '/IMAGE/NAME')  { $imageName  = [string] $valueNode.InnerText }
        }

        if (Test-Path -LiteralPath $installWim) {
            try {
                $images = Get-WimImageList -Path $installWim
                if ($images.Count -eq 0) {
                    Add-Warning 'Не удалось прочитать манифест install.wim — сверка редакции пропущена'
                }
                elseif ($imageIndex -gt 0) {
                    $hit = @($images | Where-Object { $_.Index -eq $imageIndex })
                    if ($hit.Count -gt 0) { Add-Ok ('ImageIndex ' + $imageIndex + ' = ' + $hit[0].Name) }
                    else { Add-Error ('ImageIndex ' + $imageIndex + ' отсутствует в install.wim (всего образов: ' + $images.Count + ')') }
                }
                elseif ($imageName) {
                    $hit = @($images | Where-Object { $_.Name -eq $imageName })
                    if ($hit.Count -gt 0) { Add-Ok ('ImageName ' + $imageName) }
                    else { Add-Error ('ImageName "' + $imageName + '" отсутствует в install.wim') }
                }
            }
            catch {
                Add-Warning ('Сверка с install.wim не удалась: ' + $_.Exception.Message)
            }
        }

        # Конфликтующий answer-файл перекрывает specialize/oobeSystem
        $legacy = $root + 'sources\$OEM$\$$\Panther\unattend.xml'
        if (Test-Path -LiteralPath $legacy) {
            Add-Warning ('Найден конфликтующий ' + $legacy + ' — удалите или переименуйте (Deploy делает это сам)')
        }

        # Актуальность задеплоенного файла
        $deployed = $root + 'autounattend.xml'
        if (Test-Path -LiteralPath $deployed) {
            $hashLocal    = (Get-FileHash -LiteralPath $AnswerFile -Algorithm SHA256).Hash
            $hashDeployed = (Get-FileHash -LiteralPath $deployed -Algorithm SHA256).Hash
            if ($hashLocal -eq $hashDeployed) { Add-Ok 'На флешке актуальный autounattend.xml' }
            else { Add-Warning 'autounattend.xml на флешке отличается от dist — запустите tools\Deploy-ToUsb.ps1' }
        }
        else {
            Add-Warning 'На флешке нет autounattend.xml'
        }

        $oemScript = $root + 'sources\$OEM$\$$\Setup\Scripts\SetupComplete.cmd'
        if (Test-Path -LiteralPath $oemScript) { Add-Ok 'SetupComplete.cmd задеплоен' }
        else { Add-Warning 'SetupComplete.cmd не найден на флешке — payload не развёрнут' }
    }
}

Write-Host ''
Write-Host ('Итог: ошибок ' + $script:errorCount + ', предупреждений ' + $script:warningCount)

if ($script:errorCount -gt 0) { exit 1 }
exit 0
