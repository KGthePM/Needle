param(
    [switch]$Once,
    [switch]$Force,
    [switch]$DebugOutput,
    [string]$FetcherPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Test-Python3 {
    param([string]$File, [string[]]$Prefix)
    try {
        & $File @Prefix -c 'import sys; raise SystemExit(sys.version_info.major != 3)' *> $null
        return $LASTEXITCODE -eq 0
    }
    catch { return $false }
}

function Quote-ProcessArgument {
    param([string]$Value)
    if ($Value -notmatch '[\s"]') { return $Value }
    return '"' + ($Value -replace '"', '\"') + '"'
}

function Find-Python {
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py -and (Test-Python3 $py.Source @('-3'))) {
        return @{ File = $py.Source; Prefix = @('-3') }
    }
    $python = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($python -and (Test-Python3 $python.Source @())) {
        return @{ File = $python.Source; Prefix = @() }
    }
    throw 'Python 3 was not found. Install Python, then run install-windows.ps1 again.'
}

function Resolve-Fetcher {
    if ($FetcherPath) {
        return [IO.Path]::GetFullPath($FetcherPath)
    }
    $installed = Join-Path $env:LOCALAPPDATA 'Needle\bin\needle.py'
    if (Test-Path -LiteralPath $installed) {
        return $installed
    }
    return [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\fetcher\needle.py'))
}

$script:Python = Find-Python
$script:Fetcher = Resolve-Fetcher
if (-not (Test-Path -LiteralPath $script:Fetcher -PathType Leaf)) {
    throw "Needle's fetcher was not found at $($script:Fetcher)."
}

# The settings page shows the version next to the update button even before the first
# fetch returns; the fetcher file is the source of truth.
$script:AppVersion = ''
$versionMatch = Select-String -LiteralPath $script:Fetcher -Pattern '^\s*VERSION\s*=\s*"([^"]+)"' | Select-Object -First 1
if ($versionMatch) { $script:AppVersion = $versionMatch.Matches[0].Groups[1].Value }

if ($Once) {
    $arguments = @($script:Python.Prefix) + @($script:Fetcher, '--text')
    if ($Force) { $arguments += '--force' }
    if ($DebugOutput) { $arguments += '--debug' }
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $script:Python.File
    $info.Arguments = (($arguments | ForEach-Object { Quote-ProcessArgument ([string]$_) }) -join ' ')
    $info.UseShellExecute = $false
    $process = [Diagnostics.Process]::Start($info)
    $process.WaitForExit()
    $exitCode = $process.ExitCode
    $process.Dispose()
    exit $exitCode
}

if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw 'The Needle tray app requires Windows.'
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class NeedleNativeMethods {
    [DllImport("user32.dll", CharSet = CharSet.Auto)]
    public static extern bool DestroyIcon(IntPtr handle);

    [DllImport("user32.dll")]
    public static extern bool SetForegroundWindow(IntPtr handle);
}
'@
[Windows.Forms.Application]::EnableVisualStyles()

function Get-Value {
    param($Object, [string]$Name, $Default = $null)
    if ($null -eq $Object) { return $Default }
    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property -or $null -eq $property.Value) { return $Default }
    return $property.Value
}

function Get-WindowsThemeMode {
    param($Config)
    $windows = $null
    if ($null -ne $Config) {
        if ($Config -is [Collections.IDictionary]) { $windows = $Config['windows'] }
        else {
            $property = $Config.PSObject.Properties['windows']
            if ($null -ne $property) { $windows = $property.Value }
        }
    }
    $mode = $null
    if ($null -ne $windows) {
        if ($windows -is [Collections.IDictionary]) { $mode = $windows['theme'] }
        else {
            $property = $windows.PSObject.Properties['theme']
            if ($null -ne $property) { $mode = $property.Value }
        }
    }
    $mode = ([string]$mode).ToLowerInvariant()
    if ($mode -notin @('light', 'system', 'dark', 'night', 'custom')) { return 'system' }
    return $mode
}

function Get-ThemePalette {
    param(
        [string]$Mode = 'system',
        $CustomTheme = $null,
        [bool]$SystemUsesLight = $true
    )
    $palettes = @{
        light = [ordered]@{
            background = '#F7F8FA'; surface = '#FFFFFF'; text = '#23272F'; muted = '#626974'; border = '#D2D6DC'
            accent = '#2563EB'; hover = '#EEF2F7'; track = '#DDE2E8'; success = '#237A3B'; warning = '#A65D00'
            critical = '#B22222'; claude = '#C15F3C'; codex = '#17845B'; zai = '#4169E1'; openrouter = '#8F52B8'
        }
        dark = [ordered]@{
            background = '#181B20'; surface = '#22262D'; text = '#F2F4F7'; muted = '#AAB1BC'; border = '#3B424D'
            accent = '#2563EB'; hover = '#2B3038'; track = '#343B45'; success = '#55B879'; warning = '#E4A343'
            critical = '#F06A6A'; claude = '#E07A52'; codex = '#4DB889'; zai = '#7192F3'; openrouter = '#BC7BDA'
        }
        night = [ordered]@{
            background = '#060B14'; surface = '#0B1320'; text = '#E6EDF7'; muted = '#8A9AB0'; border = '#22324A'
            accent = '#2563EB'; hover = '#111E30'; track = '#1A2A40'; success = '#45C486'; warning = '#F0B95A'
            critical = '#FF6B78'; claude = '#E88561'; codex = '#49C694'; zai = '#75A7FF'; openrouter = '#C58AF0'
        }
        custom = [ordered]@{
            background = '#181B20'; surface = '#22262D'; text = '#F2F4F7'; muted = '#AAB1BC'; border = '#3B424D'
            accent = '#2563EB'; hover = '#2B3038'; track = '#343B45'; success = '#55B879'; warning = '#E4A343'
            critical = '#F06A6A'; claude = '#E07A52'; codex = '#4DB889'; zai = '#7192F3'; openrouter = '#BC7BDA'
        }
    }
    $roles = @('background', 'surface', 'text', 'muted', 'border', 'accent', 'hover', 'track', 'success', 'warning', 'critical', 'claude', 'codex', 'zai', 'openrouter')
    $mode = $Mode.ToLowerInvariant()
    if ($mode -notin @('light', 'system', 'dark', 'night', 'custom')) { $mode = 'system' }
    if ($mode -eq 'system') { $mode = if ($SystemUsesLight) { 'light' } else { 'dark' } }
    if ($mode -eq 'custom' -and $null -ne $CustomTheme) {
        $names = @(
            if ($CustomTheme -is [Collections.IDictionary]) { $CustomTheme.Keys }
            else { $CustomTheme.PSObject.Properties | ForEach-Object { $_.Name } }
        )
        $complete = $names.Count -eq $roles.Count
        foreach ($role in $roles) {
            $value = if ($CustomTheme -is [Collections.IDictionary]) { $CustomTheme[$role] } else {
                $property = $CustomTheme.PSObject.Properties[$role]
                if ($null -ne $property) { $property.Value } else { $null }
            }
            if ($role -notin $names -or [string]$value -notmatch '^#[0-9a-fA-F]{6}$') { $complete = $false; break }
        }
        if ($complete) {
            $palette = [ordered]@{}
            foreach ($role in $roles) {
                $palette[$role] = if ($CustomTheme -is [Collections.IDictionary]) { [string]$CustomTheme[$role] } else { [string]$CustomTheme.PSObject.Properties[$role].Value }
            }
            return $palette
        }
    }
    return $palettes[$mode]
}

function Test-CompleteThemePalette {
    param($Palette)
    if ($null -eq $Palette) { return $false }
    $roles = @('background', 'surface', 'text', 'muted', 'border', 'accent', 'hover', 'track', 'success', 'warning', 'critical', 'claude', 'codex', 'zai', 'openrouter')
    $names = @(
        if ($Palette -is [Collections.IDictionary]) { $Palette.Keys }
        else { $Palette.PSObject.Properties | ForEach-Object { $_.Name } }
    )
    if ($names.Count -ne $roles.Count) { return $false }
    foreach ($role in $roles) {
        if ($role -notin $names) { return $false }
        $value = if ($Palette -is [Collections.IDictionary]) { $Palette[$role] } else { $Palette.PSObject.Properties[$role].Value }
        if ([string]$value -notmatch '^#[0-9a-fA-F]{6}$') { return $false }
    }
    return $true
}

function ConvertTo-ThemeHex {
    param([Drawing.Color]$Color)
    return '#{0:X2}{1:X2}{2:X2}' -f $Color.R, $Color.G, $Color.B
}

function Get-SystemUsesLightTheme {
    try {
        $value = Get-ItemPropertyValue -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize' -Name AppsUseLightTheme -ErrorAction Stop
        return [int]$value -ne 0
    }
    catch { return $true }
}

function Get-HighContrastThemePalette {
    return [ordered]@{
        background = ConvertTo-ThemeHex ([Drawing.SystemColors]::Window)
        surface = ConvertTo-ThemeHex ([Drawing.SystemColors]::Control)
        text = ConvertTo-ThemeHex ([Drawing.SystemColors]::WindowText)
        muted = ConvertTo-ThemeHex ([Drawing.SystemColors]::GrayText)
        border = ConvertTo-ThemeHex ([Drawing.SystemColors]::ActiveBorder)
        accent = ConvertTo-ThemeHex ([Drawing.SystemColors]::Highlight)
        hover = ConvertTo-ThemeHex ([Drawing.SystemColors]::ControlLight)
        track = ConvertTo-ThemeHex ([Drawing.SystemColors]::ScrollBar)
        success = ConvertTo-ThemeHex ([Drawing.SystemColors]::WindowText)
        warning = ConvertTo-ThemeHex ([Drawing.SystemColors]::WindowText)
        critical = ConvertTo-ThemeHex ([Drawing.SystemColors]::WindowText)
        claude = ConvertTo-ThemeHex ([Drawing.SystemColors]::Highlight)
        codex = ConvertTo-ThemeHex ([Drawing.SystemColors]::Highlight)
        zai = ConvertTo-ThemeHex ([Drawing.SystemColors]::Highlight)
        openrouter = ConvertTo-ThemeHex ([Drawing.SystemColors]::Highlight)
    }
}

function Get-ThemeColor {
    param([string]$Role)
    return [Drawing.ColorTranslator]::FromHtml([string]$script:ThemePalette[$Role])
}

function Get-ThemeContrastColor {
    param([string]$Role)
    $base = Get-ThemeColor $Role
    $brightness = 299 * $base.R + 587 * $base.G + 114 * $base.B
    if ($brightness -gt 127500) { return [Drawing.Color]::Black }
    return [Drawing.Color]::White
}

function Set-ActiveTheme {
    param($Config)
    $mode = Get-WindowsThemeMode $Config
    $windows = Get-Value $Config 'windows'
    $customTheme = Get-Value $windows 'custom_theme'
    if ([Windows.Forms.SystemInformation]::HighContrast) {
        $script:ThemePalette = Get-HighContrastThemePalette
    }
    else {
        $systemUsesLight = if ($mode -eq 'system') { Get-SystemUsesLightTheme } else { $true }
        $script:ThemePalette = Get-ThemePalette $mode $customTheme $systemUsesLight
    }
    $script:Flyout.BackColor = Get-ThemeColor 'background'
    $script:Flyout.ForeColor = Get-ThemeColor 'text'
    $script:Header.BackColor = Get-ThemeColor 'surface'
    $script:Header.ForeColor = Get-ThemeColor 'text'
    $script:Content.BackColor = Get-ThemeColor 'background'
    $script:Content.ForeColor = Get-ThemeColor 'text'
}

# A provider's 5-hour and weekly windows decide its binding limit. Services with other
# limits (Gemini's daily, Copilot's monthly) use every window that has a length instead.
function Get-BindingLeft {
    param($Provider)
    $windows = @(Get-Value $Provider 'windows' @())
    $left = @(
        foreach ($window in $windows) {
            $label = [string](Get-Value $window 'label' '')
            if ($label -in @('5-hour', 'Weekly')) {
                100.0 - [double](Get-Value $window 'used' 100)
            }
        }
    )
    if ($left.Count -eq 0) {
        $left = @(
            foreach ($window in $windows) {
                if (Get-Value $window 'window_seconds') { 100.0 - [double](Get-Value $window 'used' 100) }
            }
        )
    }
    if ($left.Count -eq 0) { return $null }
    return [double](($left | Measure-Object -Minimum).Minimum)
}

function Get-WindowLeft {
    param($Provider, [string]$Label)
    foreach ($window in @(Get-Value $Provider 'windows' @())) {
        if ([string](Get-Value $window 'label' '') -eq $Label) {
            return 100.0 - [double](Get-Value $window 'used' 100)
        }
    }
    return $null
}

function Get-TrayHoverPercentageMode {
    param($Config = $null)
    if ($null -eq $Config) { $Config = Get-Config }
    $windows = Get-Value $Config 'windows'
    $mode = [string](Get-Value $windows 'tray_hover_percentage_mode' 'weekly')
    if ($mode -notin @('hourly', 'weekly', 'both')) { return 'weekly' }
    return $mode
}

function Get-LevelColor {
    param([double]$Left)
    if ($Left -le 10) { return [Drawing.Color]::Firebrick }
    if ($Left -le 30) { return [Drawing.Color]::DarkOrange }
    return [Drawing.Color]::ForestGreen
}

function Get-LevelThemeColor {
    param([double]$Left)
    if ($Left -le 10) { return Get-ThemeColor 'critical' }
    if ($Left -le 30) { return Get-ThemeColor 'warning' }
    return Get-ThemeColor 'success'
}

function Format-Duration {
    param([double]$Seconds)
    $seconds = [Math]::Max(0, [int]$Seconds)
    $days = [Math]::Floor($seconds / 86400)
    $hours = [Math]::Floor(($seconds % 86400) / 3600)
    $minutes = [Math]::Floor(($seconds % 3600) / 60)
    if ($days) { return '{0}d {1}h' -f $days, $hours }
    if ($hours) { return '{0}h {1}m' -f $hours, $minutes }
    return '{0}m' -f [Math]::Max($minutes, 1)
}

# "Updated 3m ago | next refresh in 2m": how old a provider's numbers are, and whether
# Refresh would fetch new ones yet. Claude and Codex wait 5 minutes between real reads.
function Format-Freshness {
    param($Provider)
    $fetched = [double](Get-Value $Provider 'fetched_at' 0)
    if ($fetched -le 0) { return '' }
    $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $text = if ($now - $fetched -lt 60) { 'Updated just now' } else { 'Updated {0} ago' -f (Format-Duration ($now - $fetched)) }
    $next = [double](Get-Value $Provider 'refresh_at' 0)
    if ($next -gt $now) { $text += ' | next refresh in {0}' -f (Format-Duration ($next - $now)) }
    return $text
}

# Seconds until a refresh would fetch anything new: the soonest enabled provider off cooldown.
function Get-RefreshWait {
    param([bool]$SkipCooldowns)
    if (-not $script:Data) { return 0 }
    $enabledIds = @(Get-EnabledServiceIds (Get-Config))
    $key = if ($SkipCooldowns) { 'force_refresh_at' } else { 'refresh_at' }
    $times = @(
        foreach ($provider in @(Get-Value $script:Data 'providers' @())) {
            if ((Get-ProviderService $provider) -in $enabledIds) { [double](Get-Value $provider $key 0) }
        }
    )
    if ($times.Count -eq 0 -or $times -contains 0) { return 0 }
    $soonest = ($times | Measure-Object -Minimum).Minimum
    return [Math]::Max(0, $soonest - [DateTimeOffset]::UtcNow.ToUnixTimeSeconds())
}

function Update-RefreshButton {
    param($Button, [string]$Text, [bool]$SkipCooldowns)
    if ($script:RefreshProcess) {
        $Button.Text = 'Refreshing...'
        $Button.Enabled = $false
        return
    }
    $wait = Get-RefreshWait $SkipCooldowns
    $Button.Text = if ($wait -gt 0) { '{0} (available in {1})' -f $Text, (Format-Duration $wait) } else { $Text }
    $Button.Enabled = $wait -le 0
}

# Keeps "ago" and countdown text current while the flyout stays open, without a full
# re-render that would reset scrolling and focus.
function Update-FlyoutClock {
    foreach ($entry in @($script:FreshnessLabels)) {
        if (-not $entry.Label.IsDisposed) { $entry.Label.Text = Format-Freshness $entry.Provider }
    }
    foreach ($entry in @($script:RefreshButtons)) {
        if (-not $entry.Button.IsDisposed) { Update-RefreshButton $entry.Button $entry.Text $entry.SkipCooldowns }
    }
}

# What the last release check found when no update is waiting, shown under Check for updates.
function Format-UpdateStatus {
    $check = if ($script:Data) { Get-Value $script:Data 'update_check' } else { $null }
    $checkedAt = [double](Get-Value $check 'checked_at' 0)
    if ($checkedAt -le 0) { return '' }
    if (-not (Get-Value $check 'latest')) { return 'Could not reach GitHub' }
    $age = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $checkedAt
    $when = if ($age -lt 60) { 'just now' } else { '{0} ago' -f (Format-Duration $age) }
    return 'Up to date, checked {0}' -f $when
}

# The fetcher decides the pace from when the numbers were read.
function Get-Pace {
    param($Window)
    switch ([string](Get-Value $Window 'pace' '')) {
        'fast' { return 'fast' }
        'slow' { return 'plenty' }
        'even' { return 'on pace' }
    }
    return ''
}

# Local short time, with the weekday when it isn't today.
function Format-Clock {
    param([double]$Timestamp)
    $time = [DateTimeOffset]::FromUnixTimeSeconds([long]$Timestamp).LocalDateTime
    $text = $time.ToString('t')
    if ($time.Date -ne [DateTime]::Today) { $text = $time.ToString('ddd') + ' ' + $text }
    return $text
}

function New-GaugeIcon {
    param($Left)
    $bitmap = [Drawing.Bitmap]::new(32, 32)
    $graphics = [Drawing.Graphics]::FromImage($bitmap)
    $graphics.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $graphics.Clear([Drawing.Color]::Transparent)
    $background = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(255, 42, 45, 50))
    $graphics.FillEllipse($background, 1, 1, 30, 30)

    $color = if ($null -eq $Left) { [Drawing.Color]::SlateGray } else { Get-LevelColor ([double]$Left) }
    $arc = [Drawing.Pen]::new($color, 4)
    $arc.StartCap = [Drawing.Drawing2D.LineCap]::Round
    $arc.EndCap = [Drawing.Drawing2D.LineCap]::Round
    $graphics.DrawArc($arc, 5, 5, 22, 22, 135, 270)

    $amount = if ($null -eq $Left) { 0.5 } else { [Math]::Max(0, [Math]::Min(1, [double]$Left / 100)) }
    $angle = (135 + 270 * $amount) * [Math]::PI / 180
    $needle = [Drawing.Pen]::new([Drawing.Color]::White, 2)
    $graphics.DrawLine($needle, 16, 16, 16 + 9 * [Math]::Cos($angle), 16 + 9 * [Math]::Sin($angle))
    $hub = [Drawing.SolidBrush]::new([Drawing.Color]::White)
    $graphics.FillEllipse($hub, 13, 13, 6, 6)

    $handle = $bitmap.GetHicon()
    try {
        return ([Drawing.Icon]::FromHandle($handle).Clone())
    }
    finally {
        [void][NeedleNativeMethods]::DestroyIcon($handle)
        $hub.Dispose()
        $needle.Dispose()
        $arc.Dispose()
        $background.Dispose()
        $graphics.Dispose()
        $bitmap.Dispose()
    }
}

# 1234 -> 1.2K, 133000 -> 133K, 1200000 -> 1.2M
function Format-Compact {
    param($Value)
    $n = [Math]::Max(0.0, [double]$Value)
    $culture = [Globalization.CultureInfo]::InvariantCulture
    foreach ($step in @(@(1e9, 'B'), @(1e6, 'M'), @(1e3, 'K'))) {
        if ($n -ge $step[0]) {
            $v = $n / $step[0]
            $text = if ($v -lt 10) { [Math]::Round($v, 1, [MidpointRounding]::AwayFromZero).ToString('0.#', $culture) } else { [Math]::Round($v, [MidpointRounding]::AwayFromZero).ToString('0', $culture) }
            return $text + $step[1]
        }
    }
    return ([Math]::Floor($n)).ToString('0', $culture)
}

# Local AI needs no setup: it shows once the fetcher has found some local usage.
# Extra accounts of a service (claude:work) belong to that service's settings.
function Get-ProviderService {
    param($Provider)
    $service = [string](Get-Value $Provider 'service' '')
    if ($service) { return $service }
    return [string](Get-Value $Provider 'id' '')
}

function Get-TrayServiceIds {
    param($Config, [switch]$Hidden)
    $ids = @(Get-EnabledServiceIds $Config)
    # Local AI is enabled by default and has no setup entry in the service catalog.
    if (Get-Value (Get-Value $Config 'local') 'enabled' $true) { $ids += 'local' }
    $hiddenIds = @(Get-Value (Get-Value $Config 'windows') 'hidden_services' @())
    foreach ($id in $ids) {
        if (($id -in $hiddenIds) -eq $Hidden.IsPresent) { $id }
    }
}

function Test-ProviderShown {
    param($Provider, $VisibleIds)
    if ((Get-ProviderService $Provider) -notin $VisibleIds) { return $false }
    # A lost sign-in retains cached usage. Old caches also flagged never-connected accounts.
    return Test-ProviderConnected $Provider
}

function Get-Summary {
    param($Data)
    $tags = @{ claude = 'C'; codex = 'O'; zai = 'Z'; gemini = 'G'; copilot = 'P'; anthropic_api = 'C$'; openai_api = 'O$' }
    $parts = @()
    $config = Get-Config
    $visibleIds = @(Get-TrayServiceIds $config)
    $mode = Get-TrayHoverPercentageMode $config
    foreach ($provider in @(Get-Value $Data 'providers' @())) {
        $providerId = [string](Get-Value $provider 'id' '')
        if (-not (Test-ProviderShown $provider $visibleIds)) { continue }
        # Local AI isn't a limit, so it stays out of the hover text; it has its own card.
        if (Get-Value $provider 'tally') { continue }
        # The fetcher names each account's letter (C2 for a second Claude); older caches don't.
        $tag = [string](Get-Value $provider 'tag' '')
        if (-not $tag) { $tag = if ($tags.ContainsKey($providerId)) { $tags[$providerId] } else { ([string](Get-Value $provider 'name' '?')).Substring(0, 1) } }
        if (Get-Value $provider 'stale' $false) {
            $parts += "$tag stale"
            continue
        }
        $windowLabels = switch ($mode) {
            'hourly' { @('5-hour') }
            'weekly' { @('Weekly') }
            default { @('5-hour', 'Weekly') }
        }
        $usageParts = @(
            foreach ($label in $windowLabels) {
                $left = Get-WindowLeft $provider $label
                if ($null -eq $left) { continue }
                $suffix = if ($mode -eq 'both') {
                    if ($label -eq '5-hour') { '/H' } else { '/W' }
                }
                else { '' }
                '{0}%{1}' -f [Math]::Round($left), $suffix
            }
        )
        if ($usageParts.Count -gt 0) {
            $parts += $tag + ' ' + ($usageParts -join ' ')
            continue
        }
        # Daily or monthly limits (Gemini, Copilot) have no 5-hour or weekly window; show the tightest.
        $hasPace = @(@(Get-Value $provider 'windows' @()) | Where-Object { [string](Get-Value $_ 'label' '') -in @('5-hour', 'Weekly') }).Count -gt 0
        $binding = if ($hasPace) { $null } else { Get-BindingLeft $provider }
        if ($null -ne $binding) {
            $parts += '{0} {1}%' -f $tag, [Math]::Round($binding)
            continue
        }
        if (@(Get-Value $provider 'windows' @()).Count -gt 0) {
            $parts += $tag + ' n/a'
            continue
        }
        $balance = Get-Value $provider 'balance'
        $remaining = Get-Value $balance 'remaining'
        if ($null -ne $remaining) { $parts += ('$' + [Math]::Round([double]$remaining)) }
    }
    if ($parts.Count -eq 0) { return 'Needle - no usage data yet' }
    $separator = if ($mode -eq 'both') { ' ' } else { '  ' }
    $summary = 'Needle | '
    foreach ($part in $parts) {
        $joiner = if ($summary -eq 'Needle | ') { '' } else { $separator }
        $candidate = $summary + $joiner + $part
        if ($candidate.Length -gt 63) {
            $ellipsis = if ($summary.EndsWith(' ')) { '...' } else { ' ...' }
            if (($summary.Length + $ellipsis.Length) -le 63) { return $summary + $ellipsis }
            return $summary.TrimEnd()
        }
        $summary = $candidate
    }
    return $summary
}

function Get-LowestLeft {
    param($Data)
    $values = @()
    $visibleIds = @(Get-TrayServiceIds (Get-Config))
    foreach ($provider in @(Get-Value $Data 'providers' @())) {
        if ((Get-ProviderService $provider) -notin $visibleIds -or -not (Test-ProviderConnected $provider)) { continue }
        if (Get-Value $provider 'stale' $false) { continue }
        $left = Get-BindingLeft $provider
        if ($null -ne $left) { $values += [double]$left }
        $balance = Get-Value $provider 'balance'
        $remaining = Get-Value $balance 'remaining'
        $total = [double](Get-Value $balance 'total' 0)
        if ($null -ne $remaining -and $total -gt 0) { $values += 100 * [double]$remaining / $total }
    }
    if ($values.Count -eq 0) { return $null }
    return [double](($values | Measure-Object -Minimum).Minimum)
}

$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$created = $false
$script:Mutex = [Threading.Mutex]::new($true, "Local\NeedleTray-$sid", [ref]$created)
if (-not $created) { exit 0 }
$script:StopEvent = [Threading.EventWaitHandle]::new(
    $false,
    [Threading.EventResetMode]::AutoReset,
    "Local\NeedleTrayStop-$sid"
)
$script:StoppedEvent = [Threading.EventWaitHandle]::new(
    $false,
    [Threading.EventResetMode]::ManualReset,
    "Local\NeedleTrayStopped-$sid"
)

$script:ConfigPath = if ($env:NEEDLE_CONFIG) { $env:NEEDLE_CONFIG } else { Join-Path $env:APPDATA 'Needle\config.json' }
$script:CachePath = if ($env:NEEDLE_CACHE) { $env:NEEDLE_CACHE } else { Join-Path $env:LOCALAPPDATA 'Needle\cache\usage.json' }
$script:StartupPath = Join-Path ([Environment]::GetFolderPath('Startup')) 'Needle.lnk'
$script:PowerShellPath = (Get-Process -Id $PID).Path
$script:LauncherPath = Join-Path $PSScriptRoot 'Needle.exe'
$script:Data = $null
$script:LastError = $null
$script:RefreshProcess = $null
$script:CheckingUpdates = $false
$script:FreshnessLabels = @()
$script:RefreshButtons = @()
$script:RefreshOutput = $null
$script:RefreshError = $null
$script:CurrentIcon = $null
$script:CurrentView = 'Usage'
$script:ConfigError = $null
$script:AllowDeactivate = $false
$script:ModalDepth = 0
$script:IsRendering = $false
$script:RenderQueued = $false
$script:RenderPending = $false
$script:LastFlyoutClose = 0
$script:LocalCollapsed = $false
$script:FlyoutAnchor = $null
$script:FlyoutOpensUp = $true
$script:Services = @(
    [pscustomobject]@{ Id = 'claude'; Name = 'Claude'; Description = 'Uses your Claude Code sign-in.'; Keyed = $false; KeyUrl = ''; KeyHint = '' },
    [pscustomobject]@{ Id = 'codex'; Name = 'ChatGPT / Codex'; Description = 'Uses your OpenCode or Codex CLI sign-in.'; Keyed = $false; KeyUrl = ''; KeyHint = '' },
    [pscustomobject]@{ Id = 'zai'; Name = 'z.ai'; Description = 'Coding Plan usage from an API key.'; Keyed = $true; KeyUrl = 'https://z.ai/manage-apikey/apikey-list'; KeyHint = 'Paste your z.ai Coding Plan API key.' },
    [pscustomobject]@{ Id = 'openrouter'; Name = 'OpenRouter'; Description = 'Account balance or per-key spending limit.'; Keyed = $true; KeyUrl = 'https://openrouter.ai/settings/keys'; KeyHint = 'Paste an OpenRouter key. A management key shows your whole balance; a regular key shows that key''s own limit.' },
    [pscustomobject]@{ Id = 'gemini'; Name = 'Gemini'; Description = 'Uses your Gemini CLI sign-in.'; Keyed = $false; KeyUrl = ''; KeyHint = '' },
    [pscustomobject]@{ Id = 'copilot'; Name = 'GitHub Copilot'; Description = 'Uses your GitHub CLI or Copilot editor sign-in.'; Keyed = $false; KeyUrl = ''; KeyHint = '' },
    [pscustomobject]@{ Id = 'anthropic_api'; Name = 'Anthropic API'; Description = 'This month''s API spending from an Admin API key.'; Keyed = $true; KeyUrl = 'https://console.anthropic.com/settings/admin-keys'; KeyHint = 'Paste an Anthropic Admin API key (it starts with sk-ant-admin). Needle only reads spending.' },
    [pscustomobject]@{ Id = 'openai_api'; Name = 'OpenAI API'; Description = 'This month''s API spending from an Admin API key.'; Keyed = $true; KeyUrl = 'https://platform.openai.com/settings/organization/admin-keys'; KeyHint = 'Paste an OpenAI Admin API key. Needle only reads spending.' }
)
# Services that can track more than one account, and how to sign in to another one.
$script:AccountSetup = @{
    claude = @{ Field = 'Sign-in folder'; Example = '~\.claude-work'; Help = 'Sign in to the other account in its own folder first: set CLAUDE_CONFIG_DIR to that folder and run claude. Then enter the folder.' }
    codex = @{ Field = 'Sign-in folder'; Example = '~\.codex-work'; Help = 'Sign in to the other account in its own folder first: set CODEX_HOME to that folder and run codex. Then enter the folder.' }
    gemini = @{ Field = 'Sign-in folder'; Example = '~\gemini-work\.gemini'; Help = 'Sign in to the other account first: set GEMINI_CLI_HOME to a folder and run gemini. Then enter its .gemini folder.' }
    copilot = @{ Field = 'GitHub username'; Example = ''; Help = 'Add the other GitHub account to the GitHub CLI first with gh auth login. Then enter its GitHub username.' }
}
$script:BudgetServices = @('anthropic_api', 'openai_api')
$script:ThemePalette = Get-ThemePalette 'system'

if (Test-Path -LiteralPath $script:CachePath) {
    try { $script:Data = Get-Content -LiteralPath $script:CachePath -Raw | ConvertFrom-Json } catch {}
}

$script:Alerted = @{}
$script:Tray = [Windows.Forms.NotifyIcon]::new()
$script:Tray.Visible = $true
$script:UiFont = [Drawing.Font]::new('Segoe UI', 9)
$script:UiBoldFont = [Drawing.Font]::new('Segoe UI Semibold', 10)
$script:UiTitleFont = [Drawing.Font]::new('Segoe UI Semibold', 13)
$script:UiMonoFont = [Drawing.Font]::new('Consolas', 9)
$script:Signature = 'PineNeedle'
$script:SignatureUrl = 'https://pinecomputenj.com/needle'
$script:Flyout = [Windows.Forms.Form]::new()
$script:Flyout.FormBorderStyle = [Windows.Forms.FormBorderStyle]::None
$script:Flyout.StartPosition = [Windows.Forms.FormStartPosition]::Manual
$script:Flyout.ShowInTaskbar = $false
$script:Flyout.TopMost = $true
$script:Flyout.KeyPreview = $true
$script:Flyout.BackColor = Get-ThemeColor 'background'
$script:Flyout.ForeColor = Get-ThemeColor 'text'
$script:Flyout.ClientSize = [Drawing.Size]::new(420, 480)
$script:Header = [Windows.Forms.Panel]::new()
$script:Header.Dock = [Windows.Forms.DockStyle]::Top
$script:Header.Height = 48
$script:Header.BackColor = Get-ThemeColor 'surface'
$script:Header.ForeColor = Get-ThemeColor 'text'
$script:Content = [Windows.Forms.Panel]::new()
$script:Content.Dock = [Windows.Forms.DockStyle]::Fill
$script:Content.AutoScroll = $true
$script:Content.BackColor = $script:Flyout.BackColor
$script:Flyout.Controls.Add($script:Content)
$script:Flyout.Controls.Add($script:Header)

function New-FlyoutButton {
    param(
        [string]$Text,
        [int]$X,
        [int]$Y,
        [int]$Width,
        [int]$Height = 34,
        [scriptblock]$Action,
        [switch]$Primary,
        [switch]$Danger
    )
    $button = [Windows.Forms.Button]::new()
    $button.Text = $Text
    $button.Location = [Drawing.Point]::new($X, $Y)
    $button.Size = [Drawing.Size]::new($Width, $Height)
    $button.FlatStyle = [Windows.Forms.FlatStyle]::Flat
    $button.FlatAppearance.BorderColor = Get-ThemeColor 'border'
    $button.FlatAppearance.MouseOverBackColor = Get-ThemeColor 'hover'
    $button.FlatAppearance.MouseDownBackColor = Get-ThemeColor 'track'
    $button.Font = $script:UiFont
    $button.Cursor = [Windows.Forms.Cursors]::Hand
    $button.BackColor = Get-ThemeColor 'surface'
    $button.ForeColor = Get-ThemeColor 'text'
    if ($Primary) {
        $button.BackColor = Get-ThemeColor 'accent'
        $button.ForeColor = Get-ThemeContrastColor 'accent'
        $button.FlatAppearance.BorderColor = $button.BackColor
        $button.Font = $script:UiBoldFont
    }
    if ($Danger) { $button.ForeColor = Get-ThemeColor 'critical' }
    if ($Action) { $button.Add_Click($Action) }
    return $button
}

function Add-FlyoutText {
    param(
        [string]$Text,
        [int]$X = 16,
        [int]$Width = 388,
        [Drawing.Font]$Font = $script:UiFont,
        [Drawing.Color]$Color = [Drawing.Color]::Empty,
        [Windows.Forms.HorizontalAlignment]$Align = [Windows.Forms.HorizontalAlignment]::Left,
        [int]$After = 8
    )
    $label = [Windows.Forms.Label]::new()
    $label.Text = $Text
    $label.Location = [Drawing.Point]::new($X, $script:RenderY)
    $label.Width = $Width
    $label.AutoSize = $true
    $label.MaximumSize = [Drawing.Size]::new($Width, 0)
    $label.Font = $Font
    $label.TextAlign = if ($Align -eq [Windows.Forms.HorizontalAlignment]::Center) { [Drawing.ContentAlignment]::TopCenter } else { [Drawing.ContentAlignment]::TopLeft }
    $label.ForeColor = if ($Color -ne [Drawing.Color]::Empty) { $Color } else { Get-ThemeColor 'text' }
    $label.BackColor = [Drawing.Color]::Transparent
    $script:Content.Controls.Add($label)
    $script:RenderY += $label.PreferredHeight + $After
    return $label
}

function Add-FlyoutDivider {
    param([int]$TopMargin = 5, [int]$BottomMargin = 10)
    $script:RenderY += $TopMargin
    $line = [Windows.Forms.Panel]::new()
    $line.Location = [Drawing.Point]::new(16, $script:RenderY)
    $line.Size = [Drawing.Size]::new(388, 1)
    $line.BackColor = Get-ThemeColor 'border'
    $script:Content.Controls.Add($line)
    $script:RenderY += 1 + $BottomMargin
}

function Get-Config {
    $script:ConfigError = $null
    if (-not (Test-Path -LiteralPath $script:ConfigPath)) { return [pscustomobject]@{} }
    try {
        $config = Get-Content -LiteralPath $script:ConfigPath -Raw | ConvertFrom-Json
        if ($null -eq $config) { return [pscustomobject]@{} }
        return $config
    }
    catch {
        $script:ConfigError = 'The raw config could not be read. Open it to fix the JSON.'
        return [pscustomobject]@{}
    }
}

function Get-EnabledServiceIds {
    param($Config)
    return @(
        foreach ($service in $script:Services) {
            $section = Get-Value $Config $service.Id
            if ($null -ne $section -and [bool](Get-Value $section 'enabled' $true)) { $service.Id }
        }
    )
}

function Test-ProviderConnected {
    param($Provider)
    if ($null -eq $Provider) { return $false }
    $property = $Provider.PSObject.Properties['connected']
    if ($null -ne $property -and $null -ne $property.Value) { return [bool]$property.Value }
    return @(Get-Value $Provider 'windows' @()).Count -gt 0 -or $null -ne (Get-Value $Provider 'balance')
}

function Show-FlyoutMessage {
    param([string]$Text, [Windows.Forms.MessageBoxIcon]$Icon = [Windows.Forms.MessageBoxIcon]::Warning)
    $previousAllowDeactivate = $script:AllowDeactivate
    $script:AllowDeactivate = $true
    $script:ModalDepth++
    try {
        [void][Windows.Forms.MessageBox]::Show($script:Flyout, $Text, 'Needle', [Windows.Forms.MessageBoxButtons]::OK, $Icon)
    }
    finally {
        $script:ModalDepth--
        $script:AllowDeactivate = $previousAllowDeactivate
        if ($script:ModalDepth -eq 0 -and $script:RenderPending) {
            $script:RenderPending = $false
            Request-FlyoutRender
        }
    }
}

function Invoke-ConfigCommand {
    param([string]$Flag, [AllowNull()][string]$Value = $null, [AllowNull()][string]$InputText = $null, [string[]]$More = @())
    $arguments = @($script:Python.Prefix) + @($script:Fetcher, $Flag)
    if ($null -ne $Value) { $arguments += $Value }
    if ($More.Count -gt 0) { $arguments += $More }
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $script:Python.File
    $info.Arguments = (($arguments | ForEach-Object { Quote-ProcessArgument ([string]$_) }) -join ' ')
    $info.WorkingDirectory = Split-Path -Parent $script:Fetcher
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.RedirectStandardInput = $null -ne $InputText
    try {
        $process = [Diagnostics.Process]::Start($info)
        if ($null -ne $InputText) {
            $process.StandardInput.Write($InputText)
            $process.StandardInput.Close()
        }
        $stdout = $process.StandardOutput.ReadToEnd()
        $stderr = $process.StandardError.ReadToEnd()
        $process.WaitForExit()
        $exitCode = $process.ExitCode
        $process.Dispose()
        if ($exitCode -ne 0) {
            $message = if ($stderr.Trim()) { $stderr.Trim() } elseif ($stdout.Trim()) { $stdout.Trim() } else { "The settings command exited with code $exitCode." }
            Show-FlyoutMessage $message
            return $false
        }
        return $true
    }
    catch {
        Show-FlyoutMessage ("Could not update settings: " + $_.Exception.Message)
        return $false
    }
}

function Set-ThemedDialog {
    param([Windows.Forms.Form]$Dialog)
    $Dialog.BackColor = Get-ThemeColor 'background'
    $Dialog.ForeColor = Get-ThemeColor 'text'
    foreach ($control in @($Dialog.Controls)) {
        $pending = [Collections.Queue]::new()
        $pending.Enqueue($control)
        while ($pending.Count -gt 0) {
            $item = $pending.Dequeue()
            if ($item -is [Windows.Forms.TextBox]) {
                $item.BackColor = Get-ThemeColor 'surface'
                $item.ForeColor = Get-ThemeColor 'text'
            }
            elseif ($item -is [Windows.Forms.ComboBox] -or $item -is [Windows.Forms.CheckBox]) {
                $item.BackColor = Get-ThemeColor 'surface'
                $item.ForeColor = Get-ThemeColor 'text'
            }
            elseif ($item -is [Windows.Forms.LinkLabel]) {
                $item.BackColor = [Drawing.Color]::Transparent
                $item.LinkColor = Get-ThemeColor 'accent'
                $item.ActiveLinkColor = Get-ThemeColor 'critical'
                $item.VisitedLinkColor = Get-ThemeColor 'muted'
            }
            elseif ($item -is [Windows.Forms.Label]) {
                $item.BackColor = [Drawing.Color]::Transparent
                $item.ForeColor = Get-ThemeColor 'text'
            }
            elseif ($item -is [Windows.Forms.Panel]) {
                $item.BackColor = Get-ThemeColor 'background'
                $item.ForeColor = Get-ThemeColor 'text'
            }
            foreach ($child in @($item.Controls)) { $pending.Enqueue($child) }
        }
    }
}

function Show-CustomThemeEditor {
    param($InitialPalette)
    $roleLabels = [ordered]@{
        background = 'Background'
        surface = 'Surface'
        text = 'Text'
        muted = 'Muted text'
        border = 'Borders and dividers'
        accent = 'Accent'
        hover = 'Hover surface'
        track = 'Progress track'
        success = 'Success status'
        warning = 'Warning status'
        critical = 'Critical status'
        claude = 'Claude'
        codex = 'ChatGPT / Codex'
        zai = 'z.ai'
        openrouter = 'OpenRouter'
    }
    $initial = Get-ThemePalette 'custom' $InitialPalette
    $colors = [ordered]@{}
    foreach ($role in $roleLabels.Keys) {
        $colors[$role] = [string]$initial[$role]
    }

    $dialog = [Windows.Forms.Form]::new()
    $dialog.Text = 'Edit custom palette'
    $dialog.FormBorderStyle = [Windows.Forms.FormBorderStyle]::FixedDialog
    $dialog.StartPosition = [Windows.Forms.FormStartPosition]::CenterParent
    $dialog.ClientSize = [Drawing.Size]::new(470, 550)
    $dialog.MaximizeBox = $false
    $dialog.MinimizeBox = $false
    $dialog.ShowInTaskbar = $false
    $dialog.Font = $script:UiFont

    $footer = [Windows.Forms.Panel]::new()
    $footer.Dock = [Windows.Forms.DockStyle]::Bottom
    $footer.Height = 58
    $list = [Windows.Forms.Panel]::new()
    $list.Dock = [Windows.Forms.DockStyle]::Fill
    $list.AutoScroll = $true
    $dialog.Controls.Add($list)
    $dialog.Controls.Add($footer)

    $swatches = @{}
    $valueLabels = @{}
    $y = 14
    foreach ($role in $roleLabels.Keys) {
        $name = [Windows.Forms.Label]::new()
        $name.Text = $roleLabels[$role]
        $name.Location = [Drawing.Point]::new(16, $y + 5)
        $name.Size = [Drawing.Size]::new(185, 22)
        $list.Controls.Add($name)

        $value = [Windows.Forms.Label]::new()
        $value.Text = $colors[$role].ToUpperInvariant()
        $value.Location = [Drawing.Point]::new(205, $y + 5)
        $value.Size = [Drawing.Size]::new(82, 22)
        $value.Font = $script:UiMonoFont
        $list.Controls.Add($value)
        $valueLabels[$role] = $value

        $roleForClick = $role
        $swatch = New-FlyoutButton '' 302 $y 120 28 ({
            $picker = [Windows.Forms.ColorDialog]::new()
            $picker.FullOpen = $true
            $picker.Color = [Drawing.ColorTranslator]::FromHtml([string]$colors[$roleForClick])
            try {
                if ($picker.ShowDialog($dialog) -eq [Windows.Forms.DialogResult]::OK) {
                    $colors[$roleForClick] = ConvertTo-ThemeHex $picker.Color
                    $swatches[$roleForClick].BackColor = $picker.Color
                    $swatches[$roleForClick].FlatAppearance.MouseOverBackColor = $picker.Color
                    $swatches[$roleForClick].FlatAppearance.MouseDownBackColor = $picker.Color
                    $valueLabels[$roleForClick].Text = $colors[$roleForClick]
                }
            }
            finally { $picker.Dispose() }
        }.GetNewClosure())
        $swatch.BackColor = [Drawing.ColorTranslator]::FromHtml($colors[$role])
        $swatch.FlatAppearance.BorderColor = Get-ThemeColor 'border'
        $swatch.FlatAppearance.MouseOverBackColor = $swatch.BackColor
        $swatch.FlatAppearance.MouseDownBackColor = $swatch.BackColor
        $list.Controls.Add($swatch)
        $swatches[$role] = $swatch
        $y += 34
    }
    $list.AutoScrollMinSize = [Drawing.Size]::new(0, $y + 8)

    $reset = New-FlyoutButton 'Reset' 16 13 86 32 ({
        $defaults = Get-ThemePalette 'custom'
        foreach ($role in $roleLabels.Keys) {
            $colors[$role] = $defaults[$role]
            $swatches[$role].BackColor = [Drawing.ColorTranslator]::FromHtml($colors[$role])
            $swatches[$role].FlatAppearance.MouseOverBackColor = $swatches[$role].BackColor
            $swatches[$role].FlatAppearance.MouseDownBackColor = $swatches[$role].BackColor
            $valueLabels[$role].Text = $colors[$role]
        }
    }.GetNewClosure())
    $cancel = New-FlyoutButton 'Cancel' 275 13 82 32 ({ $dialog.DialogResult = [Windows.Forms.DialogResult]::Cancel }.GetNewClosure())
    $save = New-FlyoutButton 'Save' 368 13 82 32 ({
        $json = $colors | ConvertTo-Json -Compress
        if (Invoke-ConfigCommand '--set-windows-custom-theme' -InputText $json) {
            $dialog.DialogResult = [Windows.Forms.DialogResult]::OK
        }
    }.GetNewClosure()) -Primary
    $footer.Controls.Add($reset)
    $footer.Controls.Add($cancel)
    $footer.Controls.Add($save)
    $dialog.AcceptButton = $save
    $dialog.CancelButton = $cancel
    Set-ThemedDialog $dialog
    foreach ($role in $roleLabels.Keys) {
        $swatches[$role].BackColor = [Drawing.ColorTranslator]::FromHtml($colors[$role])
        $swatches[$role].FlatAppearance.MouseOverBackColor = $swatches[$role].BackColor
        $swatches[$role].FlatAppearance.MouseDownBackColor = $swatches[$role].BackColor
    }

    $previousAllowDeactivate = $script:AllowDeactivate
    $script:AllowDeactivate = $true
    $script:ModalDepth++
    try { return $dialog.ShowDialog($script:Flyout) -eq [Windows.Forms.DialogResult]::OK }
    finally {
        $dialog.Dispose()
        $script:ModalDepth--
        $script:AllowDeactivate = $previousAllowDeactivate
        if ($script:ModalDepth -eq 0 -and $script:RenderPending) {
            $script:RenderPending = $false
            Request-FlyoutRender
        }
    }
}

function Show-KeyPrompt {
    param($Service)
    $dialog = [Windows.Forms.Form]::new()
    $dialog.Text = "$($Service.Name) key"
    $dialog.FormBorderStyle = [Windows.Forms.FormBorderStyle]::FixedDialog
    $dialog.StartPosition = [Windows.Forms.FormStartPosition]::CenterParent
    $dialog.ClientSize = [Drawing.Size]::new(410, 196)
    $dialog.MaximizeBox = $false
    $dialog.MinimizeBox = $false
    $dialog.ShowInTaskbar = $false
    $dialog.Font = $script:UiFont

    $hint = [Windows.Forms.Label]::new()
    $hint.Text = $Service.KeyHint
    $hint.Location = [Drawing.Point]::new(18, 16)
    $hint.Size = [Drawing.Size]::new(374, 42)
    $dialog.Controls.Add($hint)
    $box = [Windows.Forms.TextBox]::new()
    $box.Location = [Drawing.Point]::new(18, 65)
    $box.Size = [Drawing.Size]::new(374, 25)
    $box.UseSystemPasswordChar = $true
    $dialog.Controls.Add($box)
    $link = [Windows.Forms.LinkLabel]::new()
    $link.Text = 'Get an API key'
    $link.Location = [Drawing.Point]::new(18, 101)
    $link.AutoSize = $true
    $url = $Service.KeyUrl
    $link.Add_LinkClicked(({ Start-Process $url }).GetNewClosure())
    $dialog.Controls.Add($link)
    $cancel = New-FlyoutButton 'Cancel' 217 147 82 30 ({ $dialog.DialogResult = [Windows.Forms.DialogResult]::Cancel }.GetNewClosure())
    $save = New-FlyoutButton 'Save' 310 147 82 30 ({ $dialog.DialogResult = [Windows.Forms.DialogResult]::OK }.GetNewClosure()) -Primary
    $dialog.Controls.Add($cancel)
    $dialog.Controls.Add($save)
    $dialog.AcceptButton = $save
    $dialog.CancelButton = $cancel
    Set-ThemedDialog $dialog

    $previousAllowDeactivate = $script:AllowDeactivate
    $script:AllowDeactivate = $true
    $script:ModalDepth++
    try {
        $result = $dialog.ShowDialog($script:Flyout)
        if ($result -ne [Windows.Forms.DialogResult]::OK) { return $null }
        $key = $box.Text.Trim()
        if (-not $key) {
            Show-FlyoutMessage 'Enter an API key before saving.'
            return $null
        }
        return $key
    }
    finally {
        $dialog.Dispose()
        $script:ModalDepth--
        $script:AllowDeactivate = $previousAllowDeactivate
        if ($script:ModalDepth -eq 0 -and $script:RenderPending) {
            $script:RenderPending = $false
            Request-FlyoutRender
        }
    }
}

function Show-RemovePrompt {
    param($Service)
    if (-not $Service.Keyed) {
        $previousAllowDeactivate = $script:AllowDeactivate
        $script:AllowDeactivate = $true
        $script:ModalDepth++
        try {
            $answer = [Windows.Forms.MessageBox]::Show($script:Flyout, "Remove $($Service.Name) from Needle?", 'Needle', [Windows.Forms.MessageBoxButtons]::OKCancel, [Windows.Forms.MessageBoxIcon]::Question)
            if ($answer -eq [Windows.Forms.DialogResult]::OK) { return 'Keep' }
            return $null
        }
        finally {
            $script:ModalDepth--
            $script:AllowDeactivate = $previousAllowDeactivate
            if ($script:ModalDepth -eq 0 -and $script:RenderPending) {
                $script:RenderPending = $false
                Request-FlyoutRender
            }
        }
    }

    $dialog = [Windows.Forms.Form]::new()
    $dialog.Text = "Remove $($Service.Name)"
    $dialog.FormBorderStyle = [Windows.Forms.FormBorderStyle]::FixedDialog
    $dialog.StartPosition = [Windows.Forms.FormStartPosition]::CenterParent
    $dialog.ClientSize = [Drawing.Size]::new(430, 158)
    $dialog.MaximizeBox = $false
    $dialog.MinimizeBox = $false
    $dialog.ShowInTaskbar = $false
    $dialog.Font = $script:UiFont
    $label = [Windows.Forms.Label]::new()
    $label.Text = "Remove $($Service.Name) from Needle? You can keep its saved key for later, or delete the key too."
    $label.Location = [Drawing.Point]::new(18, 18)
    $label.Size = [Drawing.Size]::new(394, 45)
    $dialog.Controls.Add($label)
    $cancel = New-FlyoutButton 'Cancel' 18 96 82 32 ({ $dialog.DialogResult = [Windows.Forms.DialogResult]::Cancel }.GetNewClosure())
    $keep = New-FlyoutButton 'Remove, keep key' 112 96 139 32 ({ $dialog.DialogResult = [Windows.Forms.DialogResult]::No }.GetNewClosure())
    $delete = New-FlyoutButton 'Remove and delete key' 263 96 149 32 ({ $dialog.DialogResult = [Windows.Forms.DialogResult]::Yes }.GetNewClosure()) -Danger
    $dialog.Controls.Add($cancel)
    $dialog.Controls.Add($keep)
    $dialog.Controls.Add($delete)
    $dialog.CancelButton = $cancel
    Set-ThemedDialog $dialog
    $previousAllowDeactivate = $script:AllowDeactivate
    $script:AllowDeactivate = $true
    $script:ModalDepth++
    try {
        $result = $dialog.ShowDialog($script:Flyout)
        if ($result -eq [Windows.Forms.DialogResult]::No) { return 'Keep' }
        if ($result -eq [Windows.Forms.DialogResult]::Yes) { return 'Delete' }
        return $null
    }
    finally {
        $dialog.Dispose()
        $script:ModalDepth--
        $script:AllowDeactivate = $previousAllowDeactivate
        if ($script:ModalDepth -eq 0 -and $script:RenderPending) {
            $script:RenderPending = $false
            Request-FlyoutRender
        }
    }
}

# A small dialog with one text box per field. Returns @{ Button; Values } or $null when cancelled.
# $Buttons lists the extra buttons left of OK, e.g. @('No budget').
function Show-TextPrompt {
    param([string]$Title, [string]$Hint, [string[]]$Fields, [string[]]$Defaults = @(), [string]$OkText = 'Save', [string[]]$Buttons = @())
    $dialog = [Windows.Forms.Form]::new()
    $dialog.Text = $Title
    $dialog.FormBorderStyle = [Windows.Forms.FormBorderStyle]::FixedDialog
    $dialog.StartPosition = [Windows.Forms.FormStartPosition]::CenterParent
    $dialog.MaximizeBox = $false
    $dialog.MinimizeBox = $false
    $dialog.ShowInTaskbar = $false
    $dialog.Font = $script:UiFont
    $hintLabel = [Windows.Forms.Label]::new()
    $hintLabel.Text = $Hint
    $hintLabel.Location = [Drawing.Point]::new(18, 16)
    $hintLabel.Size = [Drawing.Size]::new(374, 58)
    $dialog.Controls.Add($hintLabel)
    $y = 80
    $boxes = @()
    for ($i = 0; $i -lt $Fields.Count; $i++) {
        $caption = [Windows.Forms.Label]::new()
        $caption.Text = $Fields[$i]
        $caption.Location = [Drawing.Point]::new(18, $y)
        $caption.AutoSize = $true
        $dialog.Controls.Add($caption)
        $box = [Windows.Forms.TextBox]::new()
        $box.Location = [Drawing.Point]::new(18, $y + 20)
        $box.Size = [Drawing.Size]::new(374, 25)
        if ($i -lt $Defaults.Count) { $box.Text = $Defaults[$i] }
        $dialog.Controls.Add($box)
        $boxes += $box
        $y += 54
    }
    $dialog.ClientSize = [Drawing.Size]::new(410, $y + 50)
    $script:PromptButton = $null
    $x = 310
    $ok = New-FlyoutButton $OkText $x ($y + 6) 82 30 ({ $script:PromptButton = $OkText; $dialog.DialogResult = [Windows.Forms.DialogResult]::OK }.GetNewClosure()) -Primary
    $dialog.Controls.Add($ok)
    foreach ($name in $Buttons) {
        $x -= 104
        $extraName = $name
        $extra = New-FlyoutButton $name $x ($y + 6) 96 30 ({ $script:PromptButton = $extraName; $dialog.DialogResult = [Windows.Forms.DialogResult]::OK }.GetNewClosure())
        $dialog.Controls.Add($extra)
    }
    $cancel = New-FlyoutButton 'Cancel' ($x - 90) ($y + 6) 82 30 ({ $dialog.DialogResult = [Windows.Forms.DialogResult]::Cancel }.GetNewClosure())
    $dialog.Controls.Add($cancel)
    $dialog.AcceptButton = $ok
    $dialog.CancelButton = $cancel
    Set-ThemedDialog $dialog
    $previousAllowDeactivate = $script:AllowDeactivate
    $script:AllowDeactivate = $true
    $script:ModalDepth++
    try {
        if ($dialog.ShowDialog($script:Flyout) -ne [Windows.Forms.DialogResult]::OK) { return $null }
        return @{ Button = $script:PromptButton; Values = @($boxes | ForEach-Object { $_.Text.Trim() }) }
    }
    finally {
        $dialog.Dispose()
        $script:ModalDepth--
        $script:AllowDeactivate = $previousAllowDeactivate
        if ($script:ModalDepth -eq 0 -and $script:RenderPending) {
            $script:RenderPending = $false
            Request-FlyoutRender
        }
    }
}

function Add-ServiceAccount {
    param($Service)
    $setup = $script:AccountSetup[$Service.Id]
    $answer = Show-TextPrompt "Add a $($Service.Name) account" $setup.Help @('Name', $setup.Field) @('Work', $setup.Example) 'Add'
    if ($null -eq $answer) { return }
    $name, $where = $answer.Values
    if (-not $name -or -not $where) {
        Show-FlyoutMessage 'Enter a name and where to find the sign-in.'
        return
    }
    if (Invoke-ConfigCommand '--add-account' $Service.Id $null @($name, $where)) {
        Start-Refresh $true
        Request-FlyoutRender
    }
}

function Remove-ServiceAccount {
    param($Service, [string]$Name)
    $previousAllowDeactivate = $script:AllowDeactivate
    $script:AllowDeactivate = $true
    $script:ModalDepth++
    try {
        $answer = [Windows.Forms.MessageBox]::Show($script:Flyout, "Stop tracking the $($Service.Name) account $Name? Its sign-in isn't changed.", 'Needle', [Windows.Forms.MessageBoxButtons]::OKCancel, [Windows.Forms.MessageBoxIcon]::Question)
    }
    finally {
        $script:ModalDepth--
        $script:AllowDeactivate = $previousAllowDeactivate
    }
    if ($answer -ne [Windows.Forms.DialogResult]::OK) { return }
    if (Invoke-ConfigCommand '--remove-account' $Service.Id $null @($Name)) {
        Start-Refresh $true
        Request-FlyoutRender
    }
}

function Set-ServiceBudget {
    param($Service)
    $current = Get-Value (Get-Value (Get-Config) $Service.Id) 'monthly_budget' $null
    $default = if ($null -ne $current -and [double]$current -gt 0) { ([double]$current).ToString([Globalization.CultureInfo]::InvariantCulture) } else { '' }
    $hint = 'Monthly budget in US dollars. Needle shows this month''s spending against it and warns as it runs low. Without a budget it only shows what you''ve spent.'
    $answer = Show-TextPrompt "$($Service.Name) budget" $hint @('Dollars per month') @($default) 'Save' @('No budget')
    if ($null -eq $answer) { return }
    $value = if ($answer.Button -eq 'No budget') { 'off' } else { [string]$answer.Values[0] }
    if (-not $value) { return }
    if (Invoke-ConfigCommand '--set-budget' $Service.Id $null @($value)) {
        Start-Refresh $true
        Request-FlyoutRender
    }
}

function Set-ServiceKey {
    param($Service)
    $key = Show-KeyPrompt $Service
    if ($null -eq $key) { return $false }
    return Invoke-ConfigCommand '--set-service-key' $Service.Id $key
}

function Enable-Service {
    param([string]$ServiceId)
    $service = @($script:Services | Where-Object { $_.Id -eq $ServiceId })[0]
    $config = Get-Config
    $section = Get-Value $config $ServiceId
    $hasKey = -not [string]::IsNullOrWhiteSpace([string](Get-Value $section 'api_key' ''))
    $changed = if ($service.Keyed -and -not $hasKey) { Set-ServiceKey $service } else { Invoke-ConfigCommand '--enable-service' $ServiceId }
    if ($changed) {
        Start-Refresh $true
        Request-FlyoutRender
    }
}

function Remove-Service {
    param([string]$ServiceId)
    $service = @($script:Services | Where-Object { $_.Id -eq $ServiceId })[0]
    $choice = Show-RemovePrompt $service
    if (-not $choice) { return }
    if (-not (Invoke-ConfigCommand '--disable-service' $ServiceId)) { return }
    if ($choice -eq 'Delete' -and -not (Invoke-ConfigCommand '--clear-service-key' $ServiceId)) { return }
    Start-Refresh $true
    Request-FlyoutRender
}

function Open-Config {
    if (-not (Test-Path -LiteralPath $script:ConfigPath)) {
        [IO.Directory]::CreateDirectory((Split-Path -Parent $script:ConfigPath)) | Out-Null
        Set-Content -LiteralPath $script:ConfigPath -Value ('{}' + [Environment]::NewLine) -Encoding utf8
    }
    Start-Process -FilePath notepad.exe -ArgumentList (Quote-ProcessArgument $script:ConfigPath)
}

function Test-Startup { return Test-Path -LiteralPath $script:StartupPath }

function Set-Startup {
    param([bool]$Enabled)
    if (-not $Enabled) {
        Remove-Item -LiteralPath $script:StartupPath -Force -ErrorAction SilentlyContinue
        return
    }
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($script:StartupPath)
    $shortcut.TargetPath = $script:LauncherPath
    $shortcut.Arguments = ''
    $shortcut.WorkingDirectory = $PSScriptRoot
    $shortcut.Description = 'Needle AI usage monitor'
    $shortcut.Save()
}

function Start-DebugWindow {
    $arguments = '-NoExit -NoProfile -ExecutionPolicy Bypass -File {0} -Once -Force -DebugOutput' -f (Quote-ProcessArgument $PSCommandPath)
    Start-Process -FilePath $script:PowerShellPath -ArgumentList $arguments
}

function Start-UpdateWindow {
    $parts = @($script:Python.File) + @($script:Python.Prefix) + @($script:Fetcher) |
        ForEach-Object { "'" + ([string]$_ -replace "'", "''") + "'" }
    $command = '& ' + ($parts -join ' ') + ' --update'
    $arguments = '-NoExit -NoProfile -ExecutionPolicy Bypass -Command ' + (Quote-ProcessArgument $command)
    Start-Process -FilePath $script:PowerShellPath -ArgumentList $arguments
}

function Add-UpdateButton {
    $update = if ($script:Data) { Get-Value $script:Data 'update' } else { $null }
    if (-not $update) { return }
    $button = New-FlyoutButton ('Update to {0}...' -f (Get-Value $update 'latest' '')) 16 $script:RenderY 388 34 {
        Hide-Flyout
        Start-UpdateWindow
    } -Primary
    $script:Content.Controls.Add($button)
    $script:RenderY += 40
    $notes = [string](Get-Value $update 'notes' '')
    if ($notes) { [void](Add-FlyoutText $notes 16 388 $script:UiFont (Get-ThemeColor 'muted') Left 8) }
}

function Render-Header {
    foreach ($control in @($script:Header.Controls)) { $control.Dispose() }
    $titleX = 16
    if ($script:CurrentView -ne 'Usage') {
        $back = New-FlyoutButton '< Back' 8 8 68 31 {
            $script:CurrentView = 'Usage'
            Request-FlyoutRender
        }
        $back.FlatAppearance.BorderSize = 0
        $script:Header.Controls.Add($back)
        $titleX = 86
    }
    $title = [Windows.Forms.Label]::new()
    $title.Text = $script:CurrentView
    $title.Font = $script:UiTitleFont
    $title.Location = [Drawing.Point]::new($titleX, 13)
    $title.AutoSize = $true
    $title.ForeColor = Get-ThemeColor 'text'
    $title.BackColor = [Drawing.Color]::Transparent
    $script:Header.Controls.Add($title)
    $close = New-FlyoutButton 'X' 379 8 32 31 { Hide-Flyout }
    $close.FlatAppearance.BorderSize = 0
    $script:Header.Controls.Add($close)
}

function Render-UsageView {
    $config = Get-Config
    $visibleIds = @(Get-TrayServiceIds $config)
    $hiddenIds = @(Get-TrayServiceIds $config -Hidden)
    $providerColors = @{
        claude = Get-ThemeColor 'claude'
        codex = Get-ThemeColor 'codex'
        zai = Get-ThemeColor 'zai'
        openrouter = Get-ThemeColor 'openrouter'
        # Not part of the editable palette, so custom palettes saved before these services stay valid.
        gemini = [Drawing.ColorTranslator]::FromHtml('#2AA8CC')
        copilot = [Drawing.ColorTranslator]::FromHtml('#D6609F')
        anthropic_api = Get-ThemeColor 'claude'
        openai_api = Get-ThemeColor 'codex'
        local = Get-ThemeColor 'success'
    }
    $providers = @()
    if ($script:Data) {
        $providers = @(
            foreach ($provider in @(Get-Value $script:Data 'providers' @())) {
                if (Test-ProviderShown $provider $visibleIds) { $provider }
            }
        )
    }
    # Extra accounts don't count toward the number of services already connected.
    $connectedIds = @($providers | ForEach-Object { Get-Value $_ 'id' '' })

    if ($providers.Count -eq 0) {
        $script:RenderY = 52
        $heading = if ($hiddenIds.Count) { 'No services visible' } else { 'No services connected yet' }
        $help = if ($hiddenIds.Count) { 'Use Add more to show hidden services or connect a new one.' } else { 'Use Add more to connect a service.' }
        [void](Add-FlyoutText $heading 16 388 $script:UiTitleFont (Get-ThemeColor 'text') Center 8)
        [void](Add-FlyoutText $help 40 340 $script:UiFont (Get-ThemeColor 'muted') Center 22)
        $add = New-FlyoutButton '+ Add more' 100 $script:RenderY 220 44 {
            $script:CurrentView = 'Add more'
            Request-FlyoutRender
        } -Primary
        $script:Content.Controls.Add($add)
        $script:RenderY += 66
        if ($script:ConfigError) { [void](Add-FlyoutText $script:ConfigError 32 356 $script:UiFont (Get-ThemeColor 'critical') Center 8) }
        Add-UpdateButton
        $settings = New-FlyoutButton 'Settings' 100 $script:RenderY 220 34 {
            $script:CurrentView = 'Settings'
            Request-FlyoutRender
        }
        $script:Content.Controls.Add($settings)
        $script:RenderY += 44
        return
    }

    foreach ($provider in $providers) {
        $id = [string](Get-Value $provider 'id' '')
        $name = [string](Get-Value $provider 'name' $id)
        $plan = [string](Get-Value $provider 'plan' '')
        $service = Get-ProviderService $provider
        $color = if ($providerColors.ContainsKey($service)) { $providerColors[$service] } else { Get-ThemeColor 'muted' }
        $title = if ($plan) { "$name ($plan)" } else { $name }
        $dot = [Windows.Forms.Panel]::new()
        $dot.Location = [Drawing.Point]::new(17, $script:RenderY + 4)
        $dot.Size = [Drawing.Size]::new(10, 10)
        $dot.BackColor = $color
        $script:Content.Controls.Add($dot)
        $hide = New-FlyoutButton 'Hide' 346 ($script:RenderY - 4) 58 26 {
            param($sender, $eventArgs)
            if (Invoke-ConfigCommand '--hide-tray-service' $sender.Tag) { Update-Tray }
        }
        $hide.Tag = $service
        $hide.AccessibleName = "Hide $name and all accounts for this service"
        $script:Content.Controls.Add($hide)
        $tally = Get-Value $provider 'tally'
        if ($tally) {
            # Local AI folds down to one line: click its title to show or hide the breakdown.
            $arrow = if ($script:LocalCollapsed) { [char]0x25B8 } else { [char]0x25BE }
            $total = if ($script:LocalCollapsed) { '   ' + (Format-Compact (Get-Value $tally 'all_time' 0)) + [char]0x2191 } else { '' }
            $titleLabel = Add-FlyoutText "$title$total  $arrow" 34 304 $script:UiBoldFont ([Drawing.Color]::Empty) Left 8
            $titleLabel.Cursor = [Windows.Forms.Cursors]::Hand
            $titleLabel.Add_Click({
                $script:LocalCollapsed = -not $script:LocalCollapsed
                Request-FlyoutRender
            })
            if ($script:LocalCollapsed) {
                Add-FlyoutDivider 7 10
                continue
            }
        }
        else {
            [void](Add-FlyoutText $title 34 304 $script:UiBoldFont ([Drawing.Color]::Empty) Left 8)
        }

        $stale = Get-Value $provider 'stale' $false
        if ($stale) {
            [void](Add-FlyoutText 'Refresh failed. Showing last known usage.' 34 370 $script:UiBoldFont (Get-ThemeColor 'warning') Left 5)
        }
        foreach ($window in @(Get-Value $provider 'windows' @())) {
            $resetAt = [double](Get-Value $window 'resets_at' 0)
            $left = 100.0 - [double](Get-Value $window 'used' 100)
            if ($stale) {
                $label = Get-Value $window 'label' 'Limit'
                $row = if ($resetAt -gt 0 -and $resetAt -le [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()) {
                    "$label window reset. Waiting for a new reading."
                } else {
                    '{0}: {1}% left at last refresh' -f $label, [Math]::Round($left)
                }
                [void](Add-FlyoutText $row 34 370 $script:UiFont (Get-ThemeColor 'muted') Left 5)
                continue
            }
            $filled = [Math]::Max(0, [Math]::Min(16, [Math]::Round(16 * $left / 100)))
            $bar = ('#' * $filled) + ('-' * (16 - $filled))
            $reset = if ($resetAt -gt 0) { Format-Duration ($resetAt - [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()) } else { '' }
            $pace = Get-Pace $window
            $detail = [string](Get-Value $window 'detail' '')
            $tail = if ($detail) { $detail } elseif ($reset -and $pace) { "$reset | $pace" } elseif ($reset) { $reset } else { $pace }
            $row = '{0,-12} [{1}] {2,3}% left' -f ([string](Get-Value $window 'label' 'Limit')), $bar, [Math]::Round($left)
            if ($tail) { $row += " | $tail" }
            [void](Add-FlyoutText $row 34 370 $script:UiMonoFont (Get-LevelThemeColor $left) Left 5)
            $runsOut = [double](Get-Value $window 'runs_out_at' 0)
            if ($runsOut -gt 0) {
                $note = 'At this pace it runs out around {0}' -f (Format-Clock $runsOut)
                if ($resetAt -gt 0) { $note += ', {0} before it resets' -f (Format-Duration ($resetAt - $runsOut)) }
                [void](Add-FlyoutText "$note." 34 370 $script:UiFont (Get-ThemeColor 'muted') Left 5)
            }
        }

        $balance = Get-Value $provider 'balance'
        if ($balance) {
            $remaining = Get-Value $balance 'remaining'
            $total = Get-Value $balance 'total'
            if ($null -eq $remaining) {
                $row = '{0}: ${1:N2} spent, no limit' -f (Get-Value $balance 'label' 'Credits'), [double](Get-Value $balance 'spent' 0)
                [void](Add-FlyoutText $row 34 370 $script:UiMonoFont ([Drawing.Color]::Empty) Left 5)
            }
            else {
                $row = '{0}: ${1:N2} left of ${2:N2}' -f (Get-Value $balance 'label' 'Credits'), [double]$remaining, [double]$total
                $percent = if ([double]$total -gt 0) { 100 * [double]$remaining / [double]$total } else { 0 }
                [void](Add-FlyoutText $row 34 370 $script:UiMonoFont (Get-LevelThemeColor $percent) Left 5)
            }
        }

        # Local AI counts up: totals, top models and a price estimate, always in the success color.
        if ($tally) {
            $good = Get-ThemeColor 'success'
            foreach ($pair in @(@('Today', 'today'), @('This week', 'week'), @('All time', 'all_time'))) {
                $row = '{0,-12} {1,6} tokens' -f $pair[0], (Format-Compact (Get-Value $tally $pair[1] 0))
                [void](Add-FlyoutText $row 34 370 $script:UiMonoFont $good Left 5)
            }
            $top = @(Get-Value $tally 'top_models' @())
            if ($top.Count -gt 0) {
                $names = @($top | ForEach-Object { '{0} {1}' -f (Get-Value $_ 'model' '?'), (Format-Compact (Get-Value $_ 'tokens' 0)) })
                [void](Add-FlyoutText ('Top: ' + ($names -join ', ')) 34 370 $script:UiFont (Get-ThemeColor 'muted') Left 5)
            }
            $cost = [double](Get-Value $tally 'est_cost' 0)
            $estimate = 'Worth about ${0} at API prices (estimate)' -f $cost.ToString('0.00', [Globalization.CultureInfo]::InvariantCulture)
            [void](Add-FlyoutText $estimate 34 370 $script:UiFont (Get-ThemeColor 'muted') Left 5)
        }

        $source = [string](Get-Value $provider 'source' '')
        if ($source) {
            $sourceText = if ($stale) { "Last reading from $source" } else { "Using $source" }
            [void](Add-FlyoutText $sourceText 34 370 $script:UiFont (Get-ThemeColor 'muted') Left 5)
        }
        $errorText = [string](Get-Value $provider 'error' '')
        if ($errorText) {
            [void](Add-FlyoutText ('! ' + $errorText) 34 370 $script:UiFont (Get-ThemeColor 'critical') Left 5)
        }
        $freshness = Format-Freshness $provider
        if ($freshness) {
            $freshLabel = Add-FlyoutText $freshness 34 370 $script:UiFont (Get-ThemeColor 'muted') Left 5
            $script:FreshnessLabels += @{ Label = $freshLabel; Provider = $provider }
        }
        Add-FlyoutDivider 7 10
    }

    # The fetcher's one quiet sentence about where heavy work should go. Rendered, never recomputed.
    $hint = Get-Value $script:Data 'hint'
    $visibleNames = @($providers | Where-Object { -not (Get-Value $_ 'stale' $false) } | ForEach-Object { Get-Value $_ 'name' '' })
    if ($hint -and (Get-Value $hint 'from') -in $visibleNames -and
        ((Get-Value $hint 'type') -ne 'route' -or (Get-Value $hint 'to') -in $visibleNames)) {
        $text = if ((Get-Value $hint 'type' '') -eq 'route') {
            '{0} has room until {1} — heavy jobs there until then' -f (Get-Value $hint 'to' ''), (Format-Clock (Get-Value $hint 'until' 0))
        }
        else {
            '{0} frees up around {1}' -f (Get-Value $hint 'from' ''), (Format-Clock (Get-Value $hint 'until' 0))
        }
        [void](Add-FlyoutText "$text." 34 370 $script:UiFont (Get-ThemeColor 'muted') Left 5)
        Add-FlyoutDivider 7 10
    }

    if ($script:LastError) {
        [void](Add-FlyoutText ('! ' + $script:LastError) 16 388 $script:UiFont (Get-ThemeColor 'critical') Left 8)
    }
    if ($hiddenIds.Count -or @($script:Services | Where-Object { $_.Id -notin $connectedIds }).Count) {
        $add = New-FlyoutButton '+ Add more' 16 $script:RenderY 388 38 {
            $script:CurrentView = 'Add more'
            Request-FlyoutRender
        }
        $script:Content.Controls.Add($add)
        $script:RenderY += 46
    }
    Add-UpdateButton
    $settings = New-FlyoutButton 'Settings' 16 $script:RenderY 388 34 {
        $script:CurrentView = 'Settings'
        Request-FlyoutRender
    }
    $script:Content.Controls.Add($settings)
    $script:RenderY += 44
}

function Render-AddServiceView {
    $config = Get-Config
    $enabledIds = @(Get-EnabledServiceIds $config)
    $hiddenIds = @(Get-TrayServiceIds $config -Hidden)
    if ($hiddenIds.Count) {
        [void](Add-FlyoutText 'Hidden services' 16 388 $script:UiBoldFont ([Drawing.Color]::Empty) Left 8)
        foreach ($id in $hiddenIds) {
            $name = if ($id -eq 'local') { 'Local AI' } else { ($script:Services | Where-Object { $_.Id -eq $id }).Name }
            $show = New-FlyoutButton "Show $name" 16 $script:RenderY 388 34 {
                param($sender, $eventArgs)
                if (Invoke-ConfigCommand '--show-tray-service' $sender.Tag) {
                    $script:CurrentView = 'Usage'
                    Update-Tray
                }
            }
            $show.Tag = $id
            $script:Content.Controls.Add($show)
            $script:RenderY += 40
        }
    }
    $providersById = @{}
    if ($script:Data) {
        foreach ($provider in @(Get-Value $script:Data 'providers' @())) {
            $providersById[[string](Get-Value $provider 'id' '')] = $provider
        }
    }
    $connectedIds = @(
        foreach ($id in $enabledIds) {
            if ($providersById.ContainsKey($id) -and (Test-ProviderConnected $providersById[$id])) { $id }
        }
    )
    $available = @($script:Services | Where-Object { $_.Id -notin $connectedIds -and $_.Id -notin $hiddenIds })
    if ($available.Count -eq 0) {
        if ($hiddenIds.Count) { return }
        $script:RenderY = 48
        [void](Add-FlyoutText 'All services are connected.' 16 388 $script:UiBoldFont (Get-ThemeColor 'muted') Center 10)
        return
    }
    if ($hiddenIds.Count) { Add-FlyoutDivider 5 10 }
    [void](Add-FlyoutText 'Connect another service or retry an incomplete setup.' 16 388 $script:UiFont (Get-ThemeColor 'muted') Left 12)
    foreach ($service in $available) {
        $idForClick = $service.Id
        $section = Get-Value $config $service.Id
        $enabled = $service.Id -in $enabledIds
        $hasKey = -not [string]::IsNullOrWhiteSpace([string](Get-Value $section 'api_key' ''))
        $provider = if ($providersById.ContainsKey($service.Id)) { $providersById[$service.Id] } else { $null }
        $buttonText = if ($enabled -and -not $service.Keyed) { "Check $($service.Name) sign-in" }
                      elseif ($enabled) { "Retry $($service.Name)" } else { $service.Name }
        $buttonWidth = if ($enabled -and $service.Keyed -and $hasKey) { 285 } else { 388 }
        if ($enabled -and $service.Keyed -and -not $hasKey) {
            $buttonText = "Add $($service.Name) key"
            $serviceForKey = $service
            $action = ({
                if (Set-ServiceKey $serviceForKey) {
                    Start-Refresh $true
                    Request-FlyoutRender
                }
            }.GetNewClosure())
        }
        elseif ($enabled) {
            $action = ({ Start-Refresh $true; Request-FlyoutRender }.GetNewClosure())
        }
        else {
            $action = ({ Enable-Service $idForClick }.GetNewClosure())
        }
        $button = New-FlyoutButton $buttonText 16 $script:RenderY $buttonWidth 38 $action
        $button.TextAlign = [Drawing.ContentAlignment]::MiddleLeft
        $button.Padding = [Windows.Forms.Padding]::new(10, 0, 0, 0)
        $button.Font = $script:UiBoldFont
        $script:Content.Controls.Add($button)
        if ($enabled -and $service.Keyed -and $hasKey) {
            $serviceForKey = $service
            $change = New-FlyoutButton 'Change key' 309 $script:RenderY 95 38 ({
                if (Set-ServiceKey $serviceForKey) {
                    Start-Refresh $true
                    Request-FlyoutRender
                }
            }.GetNewClosure())
            $script:Content.Controls.Add($change)
        }
        $script:RenderY += 42
        [void](Add-FlyoutText $service.Description 28 364 $script:UiFont (Get-ThemeColor 'muted') Left 13)
        $errorText = [string](Get-Value $provider 'error' '')
        if ($errorText) { [void](Add-FlyoutText $errorText 28 364 $script:UiFont (Get-ThemeColor 'critical') Left 10) }
    }
    if ($script:ConfigError) { [void](Add-FlyoutText $script:ConfigError 16 388 $script:UiFont (Get-ThemeColor 'critical') Left 8) }
}

function Render-SettingsView {
    $config = Get-Config
    $enabledIds = @(Get-EnabledServiceIds $config)
    [void](Add-FlyoutText 'Services' 16 388 $script:UiBoldFont ([Drawing.Color]::Empty) Left 8)
    if ($enabledIds.Count -eq 0) {
        [void](Add-FlyoutText 'No services added.' 16 388 $script:UiFont (Get-ThemeColor 'muted') Left 10)
    }
    foreach ($service in @($script:Services | Where-Object { $_.Id -in $enabledIds })) {
        [void](Add-FlyoutText $service.Name 20 190 $script:UiBoldFont ([Drawing.Color]::Empty) Left 5)
        $buttonY = $script:RenderY - 29
        if ($service.Keyed) {
            $serviceForKey = $service
            $keyButton = New-FlyoutButton 'Change key' 218 $buttonY 91 30 ({
                if (Set-ServiceKey $serviceForKey) {
                    Start-Refresh $true
                    Request-FlyoutRender
                }
            }.GetNewClosure())
            $script:Content.Controls.Add($keyButton)
        }
        if ($service.Id -in $script:BudgetServices) {
            $serviceForBudget = $service
            $budgetButton = New-FlyoutButton 'Budget' 128 $buttonY 83 30 ({ Set-ServiceBudget $serviceForBudget }.GetNewClosure())
            $script:Content.Controls.Add($budgetButton)
        }
        $idForRemove = $service.Id
        $remove = New-FlyoutButton 'Remove' 316 $buttonY 88 30 ({ Remove-Service $idForRemove }.GetNewClosure()) -Danger
        $script:Content.Controls.Add($remove)
        $script:RenderY = [Math]::Max($script:RenderY, $buttonY + 38)
        if ($script:AccountSetup.ContainsKey($service.Id)) {
            $providersById = @{}
            if ($script:Data) {
                foreach ($provider in @(Get-Value $script:Data 'providers' @())) { $providersById[[string](Get-Value $provider 'id' '')] = $provider }
            }
            foreach ($account in @(Get-Value (Get-Value $config $service.Id) 'accounts' @())) {
                $accountName = [string](Get-Value $account 'name' '')
                if (-not $accountName) { continue }
                $slug = ($accountName.ToLowerInvariant() -replace '[^a-z0-9]+', '-').Trim('-')
                if (-not $slug) { $slug = 'account' }
                $state = $providersById["$($service.Id):$slug"]
                $accountError = [string](Get-Value $state 'error' '')
                $status = if ($accountError) { 'not working' } elseif (Test-ProviderConnected $state) { 'connected' } else { 'connecting' }
                [void](Add-FlyoutText "$accountName  ($status)" 36 270 $script:UiFont ([Drawing.Color]::Empty) Left 4)
                $accountY = $script:RenderY - 27
                $serviceForAccount = $service
                $nameForRemove = $accountName
                $removeAccount = New-FlyoutButton 'Remove' 316 $accountY 88 26 ({ Remove-ServiceAccount $serviceForAccount $nameForRemove }.GetNewClosure())
                $script:Content.Controls.Add($removeAccount)
                if ($accountError) { [void](Add-FlyoutText $accountError 36 368 $script:UiFont (Get-ThemeColor 'critical') Left 4) }
                $script:RenderY = [Math]::Max($script:RenderY, $accountY + 32)
            }
            $serviceForAdd = $service
            $addAccount = New-FlyoutButton 'Add account' 36 $script:RenderY 110 28 ({ Add-ServiceAccount $serviceForAdd }.GetNewClosure())
            $script:Content.Controls.Add($addAccount)
            $script:RenderY += 36
        }
    }
    Add-FlyoutDivider 5 10
    [void](Add-FlyoutText 'Display' 16 388 $script:UiBoldFont ([Drawing.Color]::Empty) Left 8)
    [void](Add-FlyoutText 'Theme' 20 384 $script:UiFont ([Drawing.Color]::Empty) Left 5)
    $windowsConfig = Get-Value $config 'windows'
    $customTheme = Get-Value $windowsConfig 'custom_theme'
    $themeMode = Get-WindowsThemeMode $config
    $themeModeText = switch ($themeMode) {
        'light' { 'Light' }
        'dark' { 'Dark' }
        'night' { 'Night' }
        'custom' { 'Custom' }
        default { 'System' }
    }
    $themeModeSelect = [Windows.Forms.ComboBox]::new()
    $themeModeSelect.Location = [Drawing.Point]::new(20, $script:RenderY)
    $themeModeSelect.Size = [Drawing.Size]::new(384, 30)
    $themeModeSelect.DropDownStyle = [Windows.Forms.ComboBoxStyle]::DropDownList
    $themeModeSelect.Font = $script:UiFont
    $themeModeSelect.BackColor = Get-ThemeColor 'surface'
    $themeModeSelect.ForeColor = Get-ThemeColor 'text'
    foreach ($name in @('Light', 'System', 'Dark', 'Night', 'Custom')) { [void]$themeModeSelect.Items.Add($name) }
    $themeModeSelect.SelectedItem = $themeModeText
    $savedCustomTheme = $customTheme
    $initialCustomPalette = Get-ThemePalette 'custom' $script:ThemePalette
    $themeModeSelect.Add_SelectedIndexChanged(({
        param($sender, $eventArgs)
        try {
            $selectedMode = ([string]$sender.SelectedItem).ToLowerInvariant()
            if ($selectedMode -eq (Get-WindowsThemeMode (Get-Config))) { return }
            if ($selectedMode -eq 'custom' -and -not (Test-CompleteThemePalette $savedCustomTheme)) {
                [void](Show-CustomThemeEditor $initialCustomPalette)
                Request-FlyoutRender
                return
            }
            [void](Invoke-ConfigCommand '--set-windows-theme' $selectedMode)
            Request-FlyoutRender
        }
        catch {
            Request-FlyoutRender
            Show-FlyoutMessage ("Could not change the theme: " + $_.Exception.Message)
        }
    }.GetNewClosure()))
    $script:Content.Controls.Add($themeModeSelect)
    $script:RenderY += 39
    if ($themeMode -eq 'custom') {
        $editorPalette = if (Test-CompleteThemePalette $customTheme) { Get-ThemePalette 'custom' $customTheme } else { $script:ThemePalette }
        $editPalette = New-FlyoutButton 'Edit custom palette' 20 $script:RenderY 384 32 ({
            [void](Show-CustomThemeEditor $editorPalette)
            Request-FlyoutRender
        }.GetNewClosure())
        $script:Content.Controls.Add($editPalette)
        $script:RenderY += 40
    }
    [void](Add-FlyoutText 'Tray hover limits' 20 384 $script:UiFont ([Drawing.Color]::Empty) Left 5)
    $hoverMode = Get-TrayHoverPercentageMode $config
    $hoverModeText = switch ($hoverMode) {
        'hourly' { 'Hourly (5-hour)' }
        'both' { 'Both' }
        default { 'Weekly' }
    }
    $hoverModeSelect = [Windows.Forms.ComboBox]::new()
    $hoverModeSelect.Location = [Drawing.Point]::new(20, $script:RenderY)
    $hoverModeSelect.Size = [Drawing.Size]::new(384, 30)
    $hoverModeSelect.DropDownStyle = [Windows.Forms.ComboBoxStyle]::DropDownList
    $hoverModeSelect.Font = $script:UiFont
    $hoverModeSelect.BackColor = Get-ThemeColor 'surface'
    $hoverModeSelect.ForeColor = Get-ThemeColor 'text'
    [void]$hoverModeSelect.Items.Add('Hourly (5-hour)')
    [void]$hoverModeSelect.Items.Add('Weekly')
    [void]$hoverModeSelect.Items.Add('Both')
    $hoverModeSelect.SelectedItem = $hoverModeText
    $hoverModeSelect.Add_SelectedIndexChanged({
        param($sender, $eventArgs)
        $selectedMode = switch ([string]$sender.SelectedItem) {
            'Hourly (5-hour)' { 'hourly' }
            'Both' { 'both' }
            default { 'weekly' }
        }
        if ($selectedMode -eq (Get-TrayHoverPercentageMode)) { return }
        if (Invoke-ConfigCommand '--set-tray-hover-percentage-mode' $selectedMode) {
            Update-Tray
        }
        else {
            Request-FlyoutRender
        }
    })
    $script:Content.Controls.Add($hoverModeSelect)
    $script:RenderY += 39
    [void](Add-FlyoutText 'Hourly uses each provider''s 5-hour limit.' 20 384 $script:UiFont (Get-ThemeColor 'muted') Left 10)
    Add-FlyoutDivider 0 10
    $refresh = New-FlyoutButton 'Refresh' 16 $script:RenderY 388 34 {
        Start-Refresh $false
        Request-FlyoutRender
    }
    Update-RefreshButton $refresh 'Refresh' $false
    $script:RefreshButtons += @{ Button = $refresh; Text = 'Refresh'; SkipCooldowns = $false }
    $script:Content.Controls.Add($refresh)
    $script:RenderY += 40
    $force = New-FlyoutButton 'Refresh skipping cooldowns' 16 $script:RenderY 388 34 {
        Start-Refresh $true
        Request-FlyoutRender
    }
    Update-RefreshButton $force 'Refresh skipping cooldowns' $true
    $script:RefreshButtons += @{ Button = $force; Text = 'Refresh skipping cooldowns'; SkipCooldowns = $true }
    $script:Content.Controls.Add($force)
    $script:RenderY += 40
    # Version line: always visible next to the update button (Dave, 10/9/26), data first,
    # fetcher file as the fallback before the first fetch returns.
    $shownVersion = if ($script:Data) { [string](Get-Value $script:Data 'version' '') } else { '' }
    if (-not $shownVersion) { $shownVersion = $script:AppVersion }
    if ($shownVersion) { [void](Add-FlyoutText ("Needle " + $shownVersion) 20 384 $script:UiFont (Get-ThemeColor 'muted') Left 8) }
    $update = if ($script:Data) { Get-Value $script:Data 'update' } else { $null }
    if ($update) {
        $check = New-FlyoutButton ('Update to {0}...' -f (Get-Value $update 'latest' '')) 16 $script:RenderY 388 34 {
            Hide-Flyout
            Start-UpdateWindow
        } -Primary
        $script:Content.Controls.Add($check)
        $script:RenderY += 40
    }
    else {
        $checkText = if ($script:CheckingUpdates) { 'Checking for updates...' } else { 'Check for updates' }
        $check = New-FlyoutButton $checkText 16 $script:RenderY 388 34 {
            Start-Refresh $false $true
            Request-FlyoutRender
        }
        $check.Enabled = $null -eq $script:RefreshProcess
        $script:Content.Controls.Add($check)
        $script:RenderY += 40
        $status = Format-UpdateStatus
        if ($status -and -not $script:CheckingUpdates) {
            [void](Add-FlyoutText $status 20 384 $script:UiFont (Get-ThemeColor 'muted') Left 8)
        }
    }
    $raw = New-FlyoutButton 'Open raw config' 16 $script:RenderY 388 34 { Open-Config }
    $script:Content.Controls.Add($raw)
    $script:RenderY += 40
    $debug = New-FlyoutButton 'Debug in terminal' 16 $script:RenderY 388 34 { Start-DebugWindow }
    $script:Content.Controls.Add($debug)
    $script:RenderY += 42
    $startup = [Windows.Forms.CheckBox]::new()
    $startup.Text = 'Start with Windows'
    $startup.Location = [Drawing.Point]::new(20, $script:RenderY)
    $startup.Size = [Drawing.Size]::new(384, 28)
    $startup.Checked = Test-Startup
    $startup.Font = $script:UiFont
    $startup.BackColor = Get-ThemeColor 'background'
    $startup.ForeColor = Get-ThemeColor 'text'
    $startup.Add_Click({
        param($sender, $eventArgs)
        try { Set-Startup $sender.Checked }
        catch {
            $sender.Checked = -not $sender.Checked
            Show-FlyoutMessage ("Could not change startup settings: " + $_.Exception.Message)
        }
    })
    $script:Content.Controls.Add($startup)
    $script:RenderY += 32
    $notify = [Windows.Forms.CheckBox]::new()
    $notify.Text = 'Notify when a limit runs low'
    $notify.Location = [Drawing.Point]::new(20, $script:RenderY)
    $notify.Size = [Drawing.Size]::new(384, 28)
    $notify.Checked = $false -ne (Get-Value $config 'notify' $true)
    $notify.Font = $script:UiFont
    $notify.BackColor = Get-ThemeColor 'background'
    $notify.ForeColor = Get-ThemeColor 'text'
    $notify.Add_Click({
        param($sender, $eventArgs)
        $value = if ($sender.Checked) { 'on' } else { 'off' }
        if (-not (Invoke-ConfigCommand '--set-notify' $value)) { $sender.Checked = -not $sender.Checked }
    })
    $script:Content.Controls.Add($notify)
    $script:RenderY += 37
    if ($script:ConfigError) { [void](Add-FlyoutText $script:ConfigError 16 388 $script:UiFont (Get-ThemeColor 'critical') Left 8) }
    Add-FlyoutDivider 0 10
    $exit = New-FlyoutButton 'Exit Needle' 16 $script:RenderY 388 34 { [Windows.Forms.Application]::Exit() } -Danger
    $script:Content.Controls.Add($exit)
    $script:RenderY += 44
    # Hovering the signature reveals the version and who made it, like a signature in the corner.
    $signature = Add-FlyoutText $script:Signature 16 388 $script:UiFont (Get-ThemeColor 'muted') Center 8
    $signature.AutoSize = $false
    $signature.Size = [Drawing.Size]::new(388, $signature.PreferredHeight)
    $signature.Cursor = [Windows.Forms.Cursors]::Hand
    $version = if ($script:Data) { [string](Get-Value $script:Data 'version' '') } else { '' }
    $revealed = if ($version) { 'Needle {0} {1} sharpened by {2}' -f $version, [char]0x00B7, $script:Signature } else { 'Sharpened by {0}' -f $script:Signature }
    $signature.Add_MouseEnter(({ $signature.Text = $revealed }).GetNewClosure())
    $signature.Add_MouseLeave(({ $signature.Text = $script:Signature }).GetNewClosure())
    $signature.Add_Click({ Start-Process $script:SignatureUrl })
}

function Position-Flyout {
    if ($null -eq $script:FlyoutAnchor) { return }
    $screen = [Windows.Forms.Screen]::FromPoint($script:FlyoutAnchor)
    $area = $screen.WorkingArea
    $x = $script:FlyoutAnchor.X - $script:Flyout.Width + 12
    $y = if ($script:FlyoutOpensUp) {
        $script:FlyoutAnchor.Y - $script:Flyout.Height - 8
    }
    else {
        $script:FlyoutAnchor.Y + 8
    }
    $x = [Math]::Max($area.Left, [Math]::Min($x, $area.Right - $script:Flyout.Width))
    $y = [Math]::Max($area.Top, [Math]::Min($y, $area.Bottom - $script:Flyout.Height))
    $script:Flyout.Location = [Drawing.Point]::new($x, $y)
}

function Request-FlyoutRender {
    if ($script:ModalDepth -gt 0 -or $script:IsRendering) {
        $script:RenderPending = $true
        return
    }
    if ($script:RenderQueued -or $script:Flyout.IsDisposed) { return }
    if (-not $script:Flyout.IsHandleCreated) {
        $script:RenderPending = $true
        return
    }
    $script:RenderQueued = $true
    try {
        [void]$script:Flyout.BeginInvoke([Action]{
            $script:RenderQueued = $false
            if ($script:ModalDepth -gt 0 -or $script:IsRendering) {
                $script:RenderPending = $true
                return
            }
            if (-not $script:Flyout.IsDisposed) {
                try { Render-Flyout }
                catch { Show-FlyoutMessage ("Could not update the flyout: " + $_.Exception.Message) }
            }
        })
    }
    catch {
        $script:RenderQueued = $false
        if (-not $script:Flyout.IsDisposed) { throw }
    }
}

function Render-Flyout {
    if ($script:ModalDepth -gt 0 -or $script:IsRendering) {
        $script:RenderPending = $true
        return
    }
    $script:IsRendering = $true
    try {
        Set-ActiveTheme (Get-Config)
        foreach ($control in @($script:Content.Controls)) { $control.Dispose() }
        $script:FreshnessLabels = @()
        $script:RefreshButtons = @()
        $script:Content.AutoScrollPosition = [Drawing.Point]::Empty
        $script:RenderY = 16
        Render-Header
        switch ($script:CurrentView) {
            'Add more' { Render-AddServiceView }
            'Settings' { Render-SettingsView }
            default { Render-UsageView }
        }
        $contentHeight = $script:RenderY + 12
        $anchor = if ($null -ne $script:FlyoutAnchor) { $script:FlyoutAnchor } else { [Windows.Forms.Cursor]::Position }
        $screen = [Windows.Forms.Screen]::FromPoint($anchor)
        $area = $screen.WorkingArea
        $available = if ($script:FlyoutOpensUp) {
            [Math]::Min($anchor.Y - 8, $area.Bottom) - $area.Top
        }
        else {
            $area.Bottom - [Math]::Max($anchor.Y + 8, $area.Top)
        }
        $maximum = [Math]::Max(1, [Math]::Min(620, $available))
        $height = [Math]::Min($maximum, [Math]::Max(230, $contentHeight + $script:Header.Height))
        $script:Flyout.ClientSize = [Drawing.Size]::new(420, $height)
        $script:Content.AutoScrollMinSize = [Drawing.Size]::new(0, $contentHeight)
        if ($script:Flyout.Visible) { Position-Flyout }
        $script:Flyout.Invalidate()
    }
    finally {
        $script:IsRendering = $false
        if ($script:ModalDepth -eq 0 -and $script:RenderPending) {
            $script:RenderPending = $false
            Request-FlyoutRender
        }
    }
}

function Hide-Flyout {
    if ($script:Flyout.Visible) {
        $script:LastFlyoutClose = [Environment]::TickCount
        $script:Flyout.Hide()
    }
}

function Show-Flyout {
    if ($script:Flyout.Visible) {
        Hide-Flyout
        return
    }
    $elapsed = [Environment]::TickCount - $script:LastFlyoutClose
    if ($elapsed -ge 0 -and $elapsed -lt 350) { return }
    $script:CurrentView = 'Usage'
    $cursor = [Windows.Forms.Cursor]::Position
    $screen = [Windows.Forms.Screen]::FromPoint($cursor)
    $area = $screen.WorkingArea
    $script:FlyoutAnchor = $cursor
    $spaceAbove = $cursor.Y - $area.Top
    $spaceBelow = $area.Bottom - $cursor.Y
    $script:FlyoutOpensUp = $spaceAbove -ge $spaceBelow
    Render-Flyout
    Position-Flyout
    $script:Flyout.Show()
    $script:Flyout.Activate()
    [void][NeedleNativeMethods]::SetForegroundWindow($script:Flyout.Handle)
}

# One notification per provider the first time it drops to 10% or less, and one more
# when it's back above 10%. Nothing repeats while it sits there.
function Update-Alerts {
    param([string[]]$Extra = @())
    if (-not $script:Data) { return }
    $config = Get-Config
    if ($false -eq (Get-Value $config 'notify' $true)) {
        $script:Alerted = @{}
        return
    }
    $enabledIds = @(Get-EnabledServiceIds $config)
    $lefts = @{}
    $low = @()
    $back = @()
    foreach ($provider in @(Get-Value $script:Data 'providers' @())) {
        $id = [string](Get-Value $provider 'id' '')
        if ((Get-ProviderService $provider) -notin $enabledIds -or -not (Test-ProviderConnected $provider)) { continue }
        $left = Get-BindingLeft $provider
        if ($null -eq $left) { continue }
        $lefts[$id] = $left
        # Keep any prior alert state until we have a fresh reading.
        if (Get-Value $provider 'stale' $false) { continue }
        $name = [string](Get-Value $provider 'name' $id)
        if ($left -le 10 -and -not $script:Alerted.ContainsKey($id)) {
            $script:Alerted[$id] = $true
            $low += '{0} is nearly out: {1}% left' -f $name, [Math]::Round($left)
        }
        elseif ($left -gt 10 -and $script:Alerted.ContainsKey($id)) {
            $script:Alerted.Remove($id)
            $back += '{0} is back: {1}% left' -f $name, [Math]::Round($left)
        }
    }
    # Services that were removed or lost their data just drop out quietly.
    foreach ($id in @($script:Alerted.Keys)) {
        if (-not $lefts.ContainsKey($id)) { $script:Alerted.Remove($id) }
    }
    # A second balloon replaces the first, so everything goes in one.
    $lines = @($low) + @($back) + @($Extra | Where-Object { $_ })
    if ($lines.Count -eq 0) { return }
    $icon = if ($low.Count) { [Windows.Forms.ToolTipIcon]::Warning } else { [Windows.Forms.ToolTipIcon]::Info }
    $script:Tray.ShowBalloonTip(10000, 'Needle', ($lines -join "`n"), $icon)
}

# The fetcher reports a Local AI milestone on the one refresh that crossed it. The
# biggest one announced is kept in a file so a restart never repeats it. Returns the
# line to announce, or nothing.
function Update-Milestone {
    if (-not $script:Data) { return }
    $local = @(Get-Value $script:Data 'providers' @()) | Where-Object { [string](Get-Value $_ 'id' '') -eq 'local' } | Select-Object -First 1
    $milestone = Get-Value $local 'milestone'
    if (-not $milestone) { return }
    $value = [double](Get-Value $milestone 'value' 0)
    $path = Join-Path (Split-Path -Parent $script:CachePath) 'tray-milestone.json'
    $announced = 0.0
    try { if (Test-Path -LiteralPath $path) { $announced = [double](Get-Content -LiteralPath $path -Raw) } } catch { $announced = 0.0 }
    if ($value -le $announced) { return }
    try { Set-Content -LiteralPath $path -Value ([string][long]$value) -Encoding ASCII } catch { }
    return '{0} tokens run locally!' -f (Format-Compact $value)
}

function Update-Tray {
    $left = if ($script:Data) { Get-LowestLeft $script:Data } else { $null }
    $icon = New-GaugeIcon $left
    $oldIcon = $script:CurrentIcon
    $script:CurrentIcon = $icon
    $script:Tray.Icon = $icon
    if ($oldIcon) { $oldIcon.Dispose() }
    $tooltip = if ($script:Data) { Get-Summary $script:Data } elseif ($script:RefreshProcess) { 'Needle - refreshing...' } elseif ($script:LastError) { 'Needle - error; click for details' } else { 'Needle' }
    if ($tooltip.Length -gt 63) { $tooltip = $tooltip.Substring(0, 63) }
    $script:Tray.Text = $tooltip
    if ($script:Flyout.Visible) { Request-FlyoutRender }
}

function Start-Refresh {
    param([bool]$SkipCooldowns, [bool]$CheckUpdates = $false)
    if ($script:RefreshProcess -and -not $script:RefreshProcess.HasExited) { return }
    $arguments = @($script:Python.Prefix) + @($script:Fetcher)
    if ($SkipCooldowns) { $arguments += '--force' }
    if ($CheckUpdates) { $arguments += '--check-updates' }
    $script:CheckingUpdates = $CheckUpdates
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $script:Python.File
    $info.Arguments = (($arguments | ForEach-Object { Quote-ProcessArgument ([string]$_) }) -join ' ')
    $info.WorkingDirectory = Split-Path -Parent $script:Fetcher
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = [Text.Encoding]::UTF8
    $info.StandardErrorEncoding = [Text.Encoding]::UTF8
    $script:LastError = $null
    $script:RefreshProcess = [Diagnostics.Process]::Start($info)
    $script:RefreshOutput = $script:RefreshProcess.StandardOutput.ReadToEndAsync()
    $script:RefreshError = $script:RefreshProcess.StandardError.ReadToEndAsync()
    $script:Tray.Text = 'Needle - refreshing...'
    if ($script:Flyout.Visible) { Request-FlyoutRender }
}

$script:PollTimer = [Windows.Forms.Timer]::new()
$script:PollTimer.Interval = 250
$script:PollTimer.Add_Tick({
    if ($script:StopEvent.WaitOne(0)) {
        [Windows.Forms.Application]::Exit()
        return
    }
    if (-not $script:RefreshProcess -or -not $script:RefreshProcess.HasExited) { return }
    $process = $script:RefreshProcess
    $output = $script:RefreshOutput
    $errorOutput = $script:RefreshError
    $script:RefreshProcess = $null
    $script:RefreshOutput = $null
    $script:RefreshError = $null
    $script:CheckingUpdates = $false
    try {
        $stdout = $output.GetAwaiter().GetResult()
        $stderr = $errorOutput.GetAwaiter().GetResult()
        if ($process.ExitCode -ne 0) {
            $script:LastError = if ($stderr.Trim()) { $stderr.Trim() } else { "The fetcher exited with code $($process.ExitCode)." }
        }
        elseif (-not $stdout.Trim()) {
            $script:LastError = 'The fetcher returned no data.'
        }
        else {
            try { $script:Data = $stdout | ConvertFrom-Json }
            catch { $script:LastError = 'The fetcher returned unreadable data.' }
            if (-not $script:LastError) { Update-Alerts -Extra @(Update-Milestone) }
        }
    }
    finally {
        $process.Dispose()
        Update-Tray
    }
})

$script:RefreshTimer = [Windows.Forms.Timer]::new()
$script:RefreshTimer.Interval = 10 * 60 * 1000
$script:RefreshTimer.Add_Tick({ Start-Refresh $false })
$script:ClockTimer = [Windows.Forms.Timer]::new()
$script:ClockTimer.Interval = 15 * 1000
$script:ClockTimer.Add_Tick({ if ($script:Flyout.Visible) { Update-FlyoutClock } })
$script:Flyout.Add_Deactivate({
    if (-not $script:AllowDeactivate) { Hide-Flyout }
})
$script:Flyout.Add_KeyDown({
    param($sender, $eventArgs)
    if ($eventArgs.KeyCode -eq [Windows.Forms.Keys]::Escape) {
        $eventArgs.SuppressKeyPress = $true
        Hide-Flyout
    }
})
$script:Tray.Add_MouseClick({
    param($sender, $eventArgs)
    if ($eventArgs.Button -eq [Windows.Forms.MouseButtons]::Left -or $eventArgs.Button -eq [Windows.Forms.MouseButtons]::Right) {
        if (-not $script:Flyout.Visible -and $script:Data) {
            $updated = [double](Get-Value $script:Data 'updated' 0)
            if ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $updated -ge 300) { Start-Refresh $false }
        }
        Show-Flyout
    }
})

try {
    Update-Tray
    Start-Refresh $Force.IsPresent
    $script:PollTimer.Start()
    $script:RefreshTimer.Start()
    $script:ClockTimer.Start()
    [Windows.Forms.Application]::Run()
}
finally {
    $script:PollTimer.Stop()
    $script:RefreshTimer.Stop()
    $script:ClockTimer.Stop()
    $refreshStopped = $true
    if ($script:RefreshProcess) {
        if (-not $script:RefreshProcess.HasExited) {
            try { & "$env:SystemRoot\System32\taskkill.exe" /PID $script:RefreshProcess.Id /T /F *> $null } catch {}
            try { $refreshStopped = $script:RefreshProcess.WaitForExit(5000) } catch { $refreshStopped = $false }
        }
        try { $script:RefreshProcess.Dispose() } catch {}
    }
    $script:Tray.Visible = $false
    $script:Tray.Dispose()
    $script:Flyout.Dispose()
    if ($script:CurrentIcon) { $script:CurrentIcon.Dispose() }
    $script:UiFont.Dispose()
    $script:UiBoldFont.Dispose()
    $script:UiTitleFont.Dispose()
    $script:UiMonoFont.Dispose()
    $script:PollTimer.Dispose()
    $script:RefreshTimer.Dispose()
    $script:ClockTimer.Dispose()
    $script:Mutex.ReleaseMutex()
    $script:Mutex.Dispose()
    if ($refreshStopped) { [void]$script:StoppedEvent.Set() }
    $script:StopEvent.Dispose()
    $script:StoppedEvent.Dispose()
}
