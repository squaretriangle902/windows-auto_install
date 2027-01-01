<#
    Removes a conservative set of inbox apps for all users.
    Runs as SYSTEM from SetupComplete.cmd during Windows Setup.

    Edit $patterns below to taste; wildcards are supported.
    Apps protected by policy cannot be removed and are skipped silently.
    A log is written to %TEMP%\remove-appx.log and to setup-complete.log.
#>
$ErrorActionPreference = 'Continue'

$patterns = @(
    'MSTeams*'                                # Microsoft Teams (consumer)
    'Microsoft.MicrosoftTeams*'
    'Clipchamp.Clipchamp*'
    'Microsoft.BingNews*'
    'Microsoft.BingWeather*'
    'Microsoft.GetHelp*'
    'Microsoft.Getstarted*'
    'Microsoft.MicrosoftOfficeHub*'
    'Microsoft.MicrosoftSolitaireCollection*'
    'Microsoft.People*'
    'Microsoft.SkypeApp*'
    'Microsoft.WindowsFeedbackHub*'
    'Microsoft.Xbox.TCUI*'
    'Microsoft.XboxApp*'
    'Microsoft.XboxGamingOverlay*'
    'Microsoft.XboxIdentityProvider*'
    'Microsoft.XboxSpeechToTextOverlay*'
    'Microsoft.YourPhone*'
    'Microsoft.ZuneMusic*'
    'Microsoft.ZuneVideo*'
    'MicrosoftWindows.Client.WebExperience*'  # Widgets
)

$log = Join-Path $env:TEMP 'remove-appx.log'

foreach ($pattern in $patterns) {

    Get-AppxProvisionedPackage -Online -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -like $pattern } |
        ForEach-Object {
            try {
                Remove-AppxProvisionedPackage -Online -PackageName $_.PackageName -ErrorAction Stop | Out-Null
                Add-Content -LiteralPath $log -Value ('provisioned : ' + $pattern)
            }
            catch {
                Add-Content -LiteralPath $log -Value ('skip provisioned : ' + $pattern + ' -> ' + $_.Exception.Message)
            }
        }

    Get-AppxPackage -AllUsers -Name $pattern -ErrorAction SilentlyContinue |
        ForEach-Object {
            try {
                Remove-AppxPackage -Package $_.PackageFullName -AllUsers -ErrorAction Stop
                Add-Content -LiteralPath $log -Value ('removed : ' + $pattern)
            }
            catch {
                Add-Content -LiteralPath $log -Value ('skip installed : ' + $pattern + ' -> ' + $_.Exception.Message)
            }
        }
}
