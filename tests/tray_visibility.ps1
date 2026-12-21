param([string]$PythonPath)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$env:NEEDLE_CONFIG -or !$PythonPath) { throw 'Run this test via WindowsTrayTests with a temporary config.' }
Add-Type -AssemblyName System.Windows.Forms
$tray = Join-Path $PSScriptRoot '..\windows\needle-tray.ps1'
$ast = [System.Management.Automation.Language.Parser]::ParseFile($tray, [ref]$null, [ref]$null)
foreach ($node in $ast.EndBlock.Statements) {
    if ($node -is [System.Management.Automation.Language.FunctionDefinitionAst]) {
        . ([scriptblock]::Create($node.Extent.Text))
    }
}

# Exercise the real buttons and config commands without starting a tray or fetching data.
$script:Python = @{ File = $PythonPath; Prefix = @() }
$script:Fetcher = Join-Path $PSScriptRoot '..\fetcher\needle.py'
$script:ConfigPath = $env:NEEDLE_CONFIG
$script:Services = @(
    [pscustomobject]@{ Id = 'claude'; Name = 'Claude'; Keyed = $false; Description = 'Sign in' }
    [pscustomobject]@{ Id = 'codex'; Name = 'Codex'; Keyed = $false; Description = 'Sign in' }
)
$script:Data = @'
{"providers":[
    {"id":"claude","name":"Claude","connected":false,"needs_signin":true,"error":"Not signed in."},
    {"id":"claude:work","service":"claude","name":"Work","tag":"C2","connected":true,"needs_signin":true,"stale":true,"error":"Sign-in expired.","windows":[{"label":"Weekly","used":98}]},
    {"id":"codex","name":"Codex","windows":[{"label":"Weekly","used":22}]},
    {"id":"local","name":"Local AI","connected":false}
]}
'@ | ConvertFrom-Json
$script:LastError = $null
$script:LocalCollapsed = $false
$script:ThemePalette = Get-ThemePalette 'light'
$script:UiFont = $script:UiBoldFont = $script:UiTitleFont = $script:UiMonoFont = [Drawing.SystemFonts]::DefaultFont
$script:Content = [Windows.Forms.Panel]::new()
$script:CurrentView = 'Usage'
function Show-FlyoutMessage { param($Message) throw $Message }
function Request-FlyoutRender {
    foreach ($control in @($script:Content.Controls)) { $control.Dispose() }
    $script:RenderY = 16
    if ($script:CurrentView -eq 'Usage') { Render-UsageView } else { Render-AddServiceView }
}
function Update-Tray { Request-FlyoutRender }
function Click-Button {
    param($Text, $Tag)
    $matches = @($script:Content.Controls | Where-Object { $_.Text -eq $Text -and (!$Tag -or $_.Tag -eq $Tag) })
    if (!$matches.Count) { throw "Missing button: $Text $Tag" }
    $matches[0].PerformClick()
}

Request-FlyoutRender
if ('Local AI' -in $script:Content.Controls.Text) { throw 'Empty Local AI card was shown' }
if ('Claude' -in $script:Content.Controls.Text -or '! Not signed in.' -in $script:Content.Controls.Text) { throw 'First-time setup in Usage' }
if ('! Sign-in expired.' -notin $script:Content.Controls.Text) { throw 'Lost sign-in warning missing' }
if ('Weekly: 2% left at last refresh' -notin $script:Content.Controls.Text) { throw 'Stale value not labeled' }
if ((Get-Summary $script:Data) -notmatch 'C2 stale' -or (Get-LowestLeft $script:Data) -ne 78) { throw 'Stale usage in tray' }
Click-Button 'Hide' 'claude'
if ('Work' -in $script:Content.Controls.Text -or 'Claude' -in $script:Content.Controls.Text) { throw 'Account still visible' }
if ((Get-Summary $script:Data) -ne 'Needle | O 78%' -or (Get-LowestLeft $script:Data) -ne 78) { throw 'Hidden limit in tray' }
Click-Button 'Hide' 'codex'
if ('No services visible' -notin $script:Content.Controls.Text) { throw 'Missing empty state' }
Click-Button '+ Add more'
Click-Button 'Show Claude'
if ('Work' -notin $script:Content.Controls.Text -or 'Claude' -in $script:Content.Controls.Text) { throw 'Wrong accounts restored' }
if ($null -ne (Get-LowestLeft $script:Data)) { throw 'Stale reading still drives gauge' }
$work = $script:Data.providers | Where-Object { $_.id -eq 'claude:work' }
$work.windows[0] | Add-Member -NotePropertyName resets_at -NotePropertyValue 1
Request-FlyoutRender
if ('Weekly window reset. Waiting for a new reading.' -notin $script:Content.Controls.Text) { throw 'Expired limit still shown' }
$work.stale = $false
$work.error = $null
$work.needs_signin = $false
$work.windows[0].resets_at = 0
if ((Get-LowestLeft $script:Data) -ne 2) { throw 'Fresh reading did not restore gauge' }
$local = $script:Data.providers | Where-Object { $_.id -eq 'local' }
$local.connected = $true
$local | Add-Member -NotePropertyName tally -NotePropertyValue ([pscustomobject]@{ all_time = 12 })
Request-FlyoutRender
Click-Button 'Hide' 'local'
Click-Button '+ Add more'
if ('Check Claude sign-in' -notin $script:Content.Controls.Text -or 'Not signed in.' -notin $script:Content.Controls.Text) { throw 'Missing setup option' }
Click-Button 'Show Local AI'
if ('local' -notin $script:Content.Controls.Tag) { throw 'Local AI was not restored' }
$script:Content.Dispose()
