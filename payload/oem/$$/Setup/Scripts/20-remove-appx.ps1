<#
    Removes inbox apps listed below for all users.
    Runs as SYSTEM from SetupComplete.cmd during Windows Setup.

    Package names are verified against Windows 11 build 26300 media.
    Wildcards are supported. Non-removable packages are skipped and logged,
    so a name mismatch never fails the installation.
    Log: %TEMP%\remove-appx.log plus setup-complete.log.
#>
$ErrorActionPreference = 'Continue'

$patterns = @(
    # Communication and accounts
    'MSTeams*'                                # Microsoft Teams (consumer)
    'Microsoft.OutlookForWindows*'            # new Outlook
    'Microsoft.Todos*'                        # Microsoft To Do
    'Microsoft.YourPhone*'                    # Phone Link
    'MicrosoftWindows.CrossDevice*'           # Mobile devices hub

    # Media, news, entertainment
    'Clipchamp.Clipchamp*'
    'Microsoft.ZuneMusic*'                    # Media Player
    'Microsoft.BingNews*'                     # Microsoft News
    'Microsoft.BingWeather*'                  # Weather
    'Microsoft.BingSearch*'                   # Bing search integration
    'MicrosoftWindows.Client.WebExperience*'  # Widgets
    'Microsoft.MicrosoftSolitaireCollection*'
    'Microsoft.MicrosoftStickyNotes*'

    # Xbox stack
    'Microsoft.GamingApp*'
    'Microsoft.XboxGamingOverlay*'
    'Microsoft.Xbox.TCUI*'
    'Microsoft.XboxIdentityProvider*'
    'Microsoft.XboxSpeechToTextOverlay*'

    # Utilities nobody asked for
    'Microsoft.GetHelp*'
    'MicrosoftCorporationII.QuickAssist*'      # Quick Assist (remote help)
    'Microsoft.PowerAutomateDesktop*'
    'Microsoft.Windows.DevHome*'
    'Microsoft.StartExperiencesApp*'
    'Microsoft.StorePurchaseApp*'

    # OneDrive stubs; the sync client itself is a per-user install
    'Microsoft.OneDriveSync*'
    'Microsoft.OneDrive.Photos*'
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
            if ($_.NonRemovable) {
                Add-Content -LiteralPath $log -Value ('skip non-removable : ' + $pattern)
                return
            }
            try {
                Remove-AppxPackage -Package $_.PackageFullName -AllUsers -ErrorAction Stop
                Add-Content -LiteralPath $log -Value ('removed : ' + $pattern)
            }
            catch {
                Add-Content -LiteralPath $log -Value ('skip installed : ' + $pattern + ' -> ' + $_.Exception.Message)
            }
        }
}
