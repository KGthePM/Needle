<h1 align="center">Needle</h1>

<p align="center"><b>See how much of your Claude, ChatGPT/Codex, Gemini, GitHub Copilot, z.ai and OpenRouter limits and your Anthropic and OpenAI API spending you have left, right in your panel, menu bar or tray.</b></p>

<p align="center">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/github/license/KGthePM/Needle"></a>
  <a href="https://github.com/KGthePM/Needle/releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/KGthePM/Needle"></a>
  <img alt="Linux Mint, KDE Plasma, macOS, Windows" src="https://img.shields.io/badge/platforms-Mint%20%7C%20KDE%20%7C%20macOS%20%7C%20Windows-2ea44f">
  <img alt="Python 3, standard library only" src="https://img.shields.io/badge/python-3%20%C2%B7%20stdlib%20only-3776AB">
  <a href="https://github.com/KGthePM/Needle/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/KGthePM/Needle?style=social"></a>
</p>

<p align="center"><img src="docs/needle-demo.gif" alt="Needle demo" width="376"></p>

- **One glance:** `C 58%   O 71%   Z 82%   $14`, amber under 30%, red under 10%, with a desktop notification when a limit runs low.
- **Pace warnings:** "At this pace it runs out around 3:40 PM, 1h 20m before it resets."
- **Nothing to paste for Claude, ChatGPT, Gemini or Copilot:** it reuses your existing Claude Code, OpenCode/Codex, Gemini CLI and GitHub CLI sign-ins.
- **Local AI tally:** counts the tokens you run on Ollama and what they'd have cost on a hosted API.
- **Free and open source (MIT)**, one shared fetcher, Python standard library only.

## Quick install

```bash
git clone https://github.com/KGthePM/Needle.git && cd Needle
./install.sh                    # Linux Mint (Cinnamon applet)
./plasma/install-plasma.sh      # KDE Plasma 6
cd mac && ./install-mac.sh      # macOS (SwiftBar)
```

```powershell
# Windows, from PowerShell in the cloned folder
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\windows\install-windows.ps1
```

Then add the Needle widget to your panel. Step-by-step setup for each platform is below.

---

A PineCompute project, signed [PineNeedle](https://pinecomputenj.com/needle).

Shows how much of your Claude, ChatGPT/Codex, Gemini, GitHub Copilot, z.ai and OpenRouter limits you have left: a Cinnamon panel applet on Linux Mint, a Plasma panel widget on KDE (Plasma 6), a SwiftBar menu-bar item on macOS, and a native system-tray app on Windows. All four use the same fetcher and settings format.

The compact display reads like `C 58%   O 71%   Z 82%   $14`, where `C` is Claude, `O` is ChatGPT/Codex (OpenAI), `Z` is z.ai, `G` is Gemini and `P` is GitHub Copilot. Cinnamon and macOS show the tighter of each service's 5-hour and weekly windows by default, so the number answers "how much can I use right now." To pick a different window, use **Settings > Menu bar shows** on the Mac or **Settings > Panel shows** in the Cinnamon popup: **5-hour**, **Weekly**, **Both** (reads like `C 92/41%`), **Alternate**, which swaps between a `5h` line and a `Wk` line every few seconds, or **Icon only**, which shows just the gauge. On a MacBook with a notch, macOS hides menu bar items that don't fit, so **Icon only** keeps Needle visible in a crowded menu bar; hover over the icon for the numbers. On the Mac the gauge icon keeps following the tightest limit whatever the text shows. A service without the chosen window shows its tightest one. Gemini's limits are daily and Copilot's are monthly, so they always show their tightest limit. The display turns amber under 30% and red under 10%. Click it for the full breakdown. When a gauge first turns red you get a desktop notification, and another when it's back above 10%. Nothing repeats while it sits in the red. This works on all three platforms; see [Notifications](#notifications).

Prefer it on the desktop instead of the panel? The PineNeedle desklet puts the same gauges in a card that lives on your desktop — one block per service with its windows labeled, plus your Local AI tally. Right-click the desktop, choose **Desklets**, find **PineNeedle** and press **+**. It reads the same data as the applet, so they always agree. Right-click the card → **Configure** to pick a theme, including **Retro CRT**, which turns the card into a little green-screen monitor with text-block gauges, and **Tube TV**, an old wood-cabinet television with rabbit ears whose channel knob refreshes the card, and **Pocket**, a gray handheld game console with a pea-green pixel screen whose A button refreshes the card, and **Xeno**, a dark biomechanical alien computer with a glowing teal screen, glowing energy-cell gauges and a heartbeat bulb that refreshes the card, and **Plasma TV**, a glossy black mid-2000s flat panel on a pedestal stand with volume-bar gauges and a channel button that refreshes the card, and **Modern TV**, a nearly bezel-less OLED panel on splayed metal feet with glowing pill gauges, an ambient backlight that takes the color of your tightest limit, and a logo light that refreshes the card, to switch between **Portrait** and **Landscape** (a wider card with services in two columns), and to choose **Detailed** or **Compact** layout. Compact shows one gauge per service: the **5-hour** window by default, or **Weekly** or **Tightest** under **Compact gauge**.

If you run models on your own computer, Needle also counts those tokens in the popup. It counts up as a reward rather than down as a limit, so it stays out of the compact display; see [Local AI](#local-ai).

## Install on Linux Mint

```bash
git clone https://github.com/KGthePM/Needle.git && cd Needle
./install.sh
```

Then right-click the panel, choose **Applets**, find **Needle** and press **+**.

## Install on KDE Plasma

Plasma 6 or newer is required. From the cloned repository:

```bash
./plasma/install-plasma.sh
```

Then right-click the panel, choose **Add Widgets**, find **Needle** and drag it to your panel. The widget shares its fetcher, keys and settings with the Cinnamon applet, so a machine with both gets the same numbers. The compact panel text, click popup, gauges, notifications, Local AI tally and update checks all work the same as on Mint. Themes follow Plasma's own colors in **System** mode, with Light, Dark and Night presets too.

## Add services

New installations start empty. Open Needle and choose **Add a service** (on Windows, **Add more**), then select each provider you want to track. A service moves into the main usage view only after Needle retrieves usable data from it. On the Mac and Linux, **Services** lists the ones you've added first, each with its status, key and **Remove**, then the ones you can still add. A setup that failed shows its error there with a way to try again. z.ai and OpenRouter open a password-style box for the API key; **Get an API key** opens the provider's key page. Claude, ChatGPT/Codex, Gemini and GitHub Copilot use existing sign-ins and do not need a pasted key.

- **Claude**: nothing to add. It uses your Claude Code sign-in, so you need to have logged in to `claude` with your Pro or Max plan. Claude Code's sign-in expires every few hours and normally refreshes only while `claude` runs. When Needle finds it expired, it runs `claude auth status` in the background so Claude Code refreshes it, then tries again. If that doesn't work (for example, the Mac just woke up and isn't online yet), Needle says it will try again and asks Claude Code once more on the next refresh. Each attempt is noted in `claude-refresh.json` next to Needle's cache. Needle never refreshes or writes the sign-in itself.
- **ChatGPT / Codex**: sign in with your ChatGPT plan in OpenCode or Codex CLI. Needle checks OpenCode first on each usage refresh. If it finds no usable sign-in or ChatGPT rejects it with HTTP 401, Needle tries Codex CLI (`~/.codex/auth.json`). A reading marked **Using Codex CLI** can therefore appear even when you're signed in to OpenCode. Needle picks up renewed sign-ins automatically. No OpenAI API key is needed.
- **Gemini**: nothing to paste. It uses the Gemini CLI's own sign-in, so run `gemini` once and choose **Sign in with Google**. Needle reads `~/.gemini/oauth_creds.json` and asks Google's Code Assist service, the one the CLI itself uses, how much of each model's daily quota is left. You get one gauge per model, such as **2.5 Pro** and **2.5 Flash**. The CLI's sign-in only lasts an hour. When it has expired, Needle uses the saved refresh token to get a short-lived one, using the sign-in details from your installed Gemini CLI, and keeps it in memory. It never writes or changes the CLI's sign-in file. Google only reports quota for accounts with a Gemini Code Assist plan, through Google AI Pro/Ultra or Google Cloud. For other accounts Needle shows Google's own reason. A Gemini API key from AI Studio has no quota endpoint, so it isn't supported.
- **GitHub Copilot**: Needle tries your editor sign-in first (VS Code, JetBrains or Vim), then the GitHub CLI (`gh auth login`). It reads the same monthly quota the Copilot editors show: **Premium requests** on paid plans, and **Chat** and **Completions** on Copilot Free. Unlimited quotas are left out.
- **z.ai**: paste your Coding Plan API key.
- **OpenRouter**: a management key shows your whole account balance. A regular key shows that key's own spending limit.
- **Anthropic API** and **OpenAI API**: paste an Admin API key (Anthropic's start with `sk-ant-admin`; create one under your organization's admin keys). Regular API keys can't read spending. Neither company reports how much prepaid credit is left, so Needle adds up what you've spent this calendar month (UTC). Set a monthly budget and it becomes a gauge, like `$42.10 of $50.00`, that turns amber and red like the others and shows as `C$` (Anthropic) or `O$` (OpenAI) in the compact display. Without a budget the card just says what you've spent and stays out of the compact display. Needle never sees or uses your regular API keys.

  Set the budget under the service's **Monthly budget** (Linux and Mac) or **Budget** (Windows) setting, or from a terminal:

  ```bash
  needle --set-budget anthropic_api 50     # or openai_api; "off" removes it
  ```

Use **Settings** to change a key or remove a service. Removing a keyed service can retain its key for an easier reconnect or delete it. Advanced users can still edit `config.json` directly under `~/.config/needle` on Linux and macOS or `%APPDATA%\Needle` on Windows.

On Windows, click **Hide** beside a service in **Usage** to hide it and all its accounts from the flyout, hover text and gauge. Needle remembers this after a restart. To bring it back, open **+ Add more** and click **Show** beside its name under **Hidden services**. Hidden services still refresh and can send notifications. To stop tracking one, use **Settings → Remove**.

If Claude has never returned usage, its sign-in instructions stay under **+ Add more**. After signing in with Claude Code, click **Check Claude sign-in**. If the sign-in later expires, **Usage** keeps the account's last readings and shows a warning.

### Advanced configuration: choosing a sign-in

If your tools use different accounts, you can limit the main account to one sign-in. Add `credential_source` to the relevant section of `config.json`:

| Section | First choice only | Fallback only |
| --- | --- | --- |
| `codex` | `"credential_source": "opencode"` | `"credential_source": "codex"` |
| `copilot` | `"credential_source": "editor"` | `"credential_source": "gh"` |

Needle respects existing overrides. Remove `credential_source` or set it to `"auto"` to restore automatic selection. [Extra accounts](#more-than-one-account) keep their own sign-ins.

Needle uses the OpenCode 2 CLI to ask its local service for the active OpenAI sign-in. OpenCode may start the service if needed. If the service is unavailable, Needle checks the legacy OpenCode sign-in file. Set `opencode_auth_path` under `codex` to use a specific file for the OpenCode lookup. Needle never stores or renews OpenCode credentials itself.

For Copilot, Needle looks for editor sign-ins in `~/.config/github-copilot` or `%LOCALAPPDATA%\github-copilot` on Windows.

## More than one account

If you have two Claude plans, say a personal Pro and a work Max, Needle can track both. The same works for ChatGPT/Codex, Gemini and GitHub Copilot. Each extra account shows up as its own card, named like **Claude · Work**, and gets the service's letter plus a number in the compact display: `C 58%   C2 40%   O 71%`. Notifications and pace warnings work per account.

Needle still reads sign-ins rather than storing passwords, so each extra account needs its own sign-in on this computer:

- **Claude**: sign in to the second account in its own folder, with `CLAUDE_CONFIG_DIR=~/.claude-work claude`, then add it with `needle --add-account claude Work ~/.claude-work`. When that sign-in expires, Needle asks Claude Code to refresh it using the same folder. On the Mac, Claude Code keeps sign-ins in the Keychain instead of the folder, so extra Claude accounts don't work there yet.
- **ChatGPT / Codex**: sign in with `CODEX_HOME=~/.codex-work codex`, then `needle --add-account codex Work ~/.codex-work`. Extra accounts read Codex CLI's sign-in only; OpenCode has one active sign-in, which stays the main account.
- **Gemini**: sign in with `GEMINI_CLI_HOME=~/gemini-work gemini`, then `needle --add-account gemini Work ~/gemini-work/.gemini`.
- **GitHub Copilot**: add the second GitHub account to the GitHub CLI with `gh auth login`, then `needle --add-account copilot Work your-work-username`.

You can also do all of this from Needle itself: open the service under **Services** (on the Mac, the service's submenu; on Windows, **Settings**) and choose **Add account**, which asks for a name and the sign-in folder (or GitHub username). Each extra account is listed there with its status and a **Remove** button. From a terminal, `needle --remove-account claude Work` removes one. To name the main account too, add `"account_name": "Personal"` to that service's section of `config.json`. Accounts are listed under `accounts` in the same section, so you can also edit them there.

## Local AI

Needle counts the tokens you run on local models and shows the running total in its own card in the popup, like `133K↑`. It isn't a limit, so it stays out of the menu bar, panel and tray text. The card shows today, this week, all time, your top three models, and what those tokens would have cost on a hosted API. It needs no setup: it appears once Needle has found some local usage.

Where the numbers come from (all read-only, nothing leaves your computer):

- **Ollama's server log.** On Linux that is the systemd journal (`journalctl -u ollama`); your user needs to be able to read it, which members of the `adm` or `systemd-journal` group can. On macOS it is `~/.ollama/logs/server.log` for the Ollama app, and `/opt/homebrew/var/log/ollama.log` (or `/usr/local/var/log/ollama.log` on Intel Macs) if you run Ollama with `brew services start ollama`. On Windows it is `%LOCALAPPDATA%\Ollama\server.log`. Ollama logs the prompt and generated token counts of each chat or generate request, whatever app sent it. Older versions of Ollama, such as 0.12, don't log token counts; update Ollama if nothing shows up.
- **OpenCode.** Assistant messages sent to a local provider (`ollama`, `lmstudio`, `llamacpp`, `vllm`) in `~/.local/share/opencode`. OpenCode messages to Ollama are only counted from before Ollama's log had token counts, so nothing is counted twice.

What is not counted:

- Embeddings (`/api/embed`). Ollama doesn't log their token counts.
- Requests that Ollama serves without logging token counts, which includes some models on its own engine.
- Ollama started by hand with `ollama serve` in a terminal. It logs to that terminal, not to a file.
- Anything from before the log began recording counts, or older than your journal or log keeps. On Linux the first refresh reads the whole journal once, which can take up to a minute. After that each refresh only reads what's new.
- LM Studio, llama.cpp and vLLM on their own; they are counted only through OpenCode.

Prompt tokens Ollama reuses from its cache aren't counted again, because only newly processed tokens are logged.

**Worth about $X at API prices** is an estimate of what the same tokens would cost on a hosted model. The default is $1 per million input tokens and $5 per million output tokens, about a small hosted model. Change it in `config.json`:

```json
"local": { "price_per_million": { "input": 3.00, "output": 15.00 } }
```

You get one notification each time your all-time total passes 100K, 1M, 10M and 100M tokens. Each one fires once, using the same on/off setting as the limit notifications. Usage already found the first time Needle looks doesn't trigger one. To turn Local AI off, set `"local": { "enabled": false }`. The running total lives in `local.json` next to Needle's cache.

## Reading the gauges

The colored fill is what's left. The thin tick is how much time is left in that window. If the fill sits left of the tick, you're using it up faster than it resets.

When you are using a window faster than it resets, Needle estimates when it will run out at your average rate so far in that window, for example "At this pace it runs out around 3:40 PM, 1h 20m before it resets." It waits until 5% of the window has passed before guessing, so one early burst doesn't produce a wild number. `needle --text` shows the same estimate.

## Notifications

Needle sends one notification when a service first drops to 10% or less, and one more when it's back above 10% (usually because the window reset). It stays quiet in between. The same setting covers the [Local AI](#local-ai) milestones.

- **Linux**: a desktop notification. Turn it off with **Notify when a gauge turns red** in the applet's settings.
- **macOS**: a Notification Center banner. Turn it off with **Settings** > **Notify when a limit runs low**. Banners come from Script Editor, because SwiftBar runs `osascript` to send them, so allow notifications for Script Editor in **System Settings** > **Notifications** if none show up.
- **Windows**: a notification from the tray icon. Turn it off with **Settings** > **Notify when a limit runs low**.

On macOS and Windows the setting is `"notify": false` at the top level of `config.json`, or `needle --set-notify off`.

## Refreshing

- Opening the popup refreshes on its own if the numbers are more than 5 minutes old.
- Auto-refresh runs every 10 minutes by default. Cinnamon users can change it in Needle's **Settings** pane.
- The Windows tray app also refreshes every 10 minutes and shows the compact summary when you hover over its icon. Its **Settings** page can show the 5-hour limit, weekly limit, or both; the default is weekly. Both mode reads like `O 64%/H 71%/W`.
- If a refresh fails, the Windows tooltip marks the service as **stale**. Open the flyout to see the last reading and the error. Once a usage window resets, Needle hides its old percentage. Stale readings do not drive the tray gauge or trigger limit alerts.
- Claude is never asked more than once every 5 minutes, even if you click **Refresh** repeatedly. Anthropic backs off hard on frequent polling, and that backoff can slow Claude Code itself.
- Each service shows when its numbers were last read and, while it is cooling down, when the next refresh will fetch new ones (for example `Updated 3m ago · next refresh in 2m`). On Linux and Windows the **Refresh** buttons gray out until at least one service would return new data; the Mac menu shows the time instead, because SwiftBar only redraws every 5 minutes.

## Themes

The Windows flyout and Cinnamon popup support **Light**, **System**, **Dark**, **Night**, and **Custom** themes. System follows the operating system or Cinnamon theme, while Night uses a deeper blue-black palette. Custom exposes the complete Needle palette, including surfaces, text, status colors, and provider colors.

- On Windows, open **Settings** and use the Theme picker under **Display**. **Edit custom palette** opens color controls for every palette role. Windows theme settings are stored under the `windows` section of `%APPDATA%\Needle\config.json`.
- On Cinnamon, open Needle's **Settings**, choose **Theme**, and select a mode. **Edit custom palette** opens Cinnamon's native applet settings. These appearance settings stay local to the Cinnamon applet.
- The macOS SwiftBar menu continues to follow macOS appearance because SwiftBar owns the menu surface.

## Terminal

```bash
python3 ~/.local/bin/needle --text     # readable summary
python3 ~/.local/bin/needle --debug    # also prints raw API responses
python3 ~/.local/bin/needle --update   # install the latest release
python3 ~/.local/bin/needle --add-account claude Work ~/.claude-work
python3 ~/.local/bin/needle --set-budget anthropic_api 50
```

From the menu, choose **Settings** > **Troubleshooting** > **Debug in Terminal**. On Windows, choose **Settings** > **Debug in terminal** from the tray flyout.

## Updating

Once a day Needle checks GitHub for a new release. When there is one, an **Update to 1.x.x…** item shows up at the top of the menu on the Mac, and an **Update** button appears in the popup on Linux and Windows. Clicking it opens a terminal window that downloads the release and reruns the installer. Your keys and settings stay as they are, and it doesn't ask the setup questions again. From a terminal, `needle --update` does the same thing.

To update the Windows tray app from your local checkout instead of downloading a GitHub release, run this from the repository root:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\windows\update-windows.ps1
```

The script keeps your settings, keys, and start-at-sign-in preference. It launches Needle after updating unless you pass `-NoLaunch`.

To check right away instead of waiting for the daily check, choose **Settings** > **Check for Updates…** on the Mac, click the **Needle** version row in Settings on Linux, or choose **Settings** > **Check for updates** on Windows. Each shows whether you're up to date and when it last checked. From a terminal, `needle --check-updates` does the same.

To turn off the daily check, add `"check_updates": false` at the top level of `config.json`. **Check for updates** still works when you choose it.

## If something looks off

The Claude, ChatGPT/Codex, Gemini, GitHub Copilot and z.ai usage endpoints aren't officially documented and can change. If numbers look wrong or a provider shows an error, run `needle --text --debug` (or use the desktop menu's debug action) and check the raw response. Needle doesn't log OpenCode's credential response, even in debug mode. If OpenCode itself can't renew its sign-in, sign in to OpenAI again in OpenCode; Needle will pick up the new sign-in on its next refresh.

## Install on Windows

Python 3 is required; the included Windows PowerShell is sufficient. From PowerShell in the cloned repository:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\windows\install-windows.ps1
```

Needle appears in the notification area and starts with Windows by default. Once the installer says Needle is running, its PowerShell window can be closed; Needle continues independently and can be opened again from the Start menu. Hover over the gauge icon for the compact summary, then click it for the usage flyout. The flyout keeps usage on its main page and places refresh, service management, startup, debug and exit actions under **Settings**. Windows only allows an icon in the notification area, so the percentages appear in its tooltip and flyout rather than directly on the taskbar.

Settings are stored in `%APPDATA%\Needle\config.json`; cached usage and the installed app live under `%LOCALAPPDATA%\Needle`. Use `-NoStartup` or `-NoLaunch` with the installer when needed.

## Install on macOS

```bash
git clone https://github.com/KGthePM/Needle.git && cd Needle/mac
./install-mac.sh
```

The script installs SwiftBar with Homebrew if it's missing, copies the plugin into your SwiftBar plugin folder, and sets up the same keys file as Linux (you can copy `config.json` over from the PC). If it can't find your plugin folder, open SwiftBar, pick one, and run `./install-mac.sh /path/to/folder`.

On the Mac, Claude Code keeps its sign-in in the Keychain. During install, macOS asks to let `security` read it. Click **Always Allow** so the menu bar can refresh without prompting. That permission covers the `security` tool, so other scripts that use it could read that one item without asking. Click **Allow** instead if you'd rather approve it each time. If a `~/.claude/.credentials.json` file is also on the Mac, Needle reads both and uses whichever sign-in is newer, so a leftover file can't make Claude look signed out.

In the menu, each bar is green, amber or red by how much is left, and the word after the reset time says how you're pacing: **▲ fast** (using it faster than it resets), **● on pace**, or **▼ plenty**. When it's fast and Needle can estimate when it runs out, the word becomes that time, for example **▲ out 3:40 PM**. Hover over a row for the full sentence. Services without a key are grouped on one "Not set up" line. SwiftBar refreshes every 5 minutes (the `.5m.` in the file name).

The installer offers to open SwiftBar at login, so Needle is back in the menu bar after a restart. Needle uses native **Services** and **Settings** submenus on macOS. Hold **Option** while the menu is open and **Refresh** becomes **Refresh ignoring cooldowns**. To change login behavior later, use **System Settings** > **General** > **Login Items**. On Linux the applet loads with the panel, so there's nothing to set.

## Releasing

1. Update the root `VERSION` file and keep the fetcher, Cinnamon metadata, and SwiftBar version references synchronized with it.
2. Commit and push the release changes.
   `tests/test_needle.py` fails if they drift apart.
3. Create a stable `vMAJOR.MINOR.PATCH` GitHub release from the intended release commit (pass `--target` when it is not the default branch). The first non-heading line of its notes becomes the update description.

## Uninstall

```bash
./uninstall.sh                # Linux, keeps your keys
./mac/uninstall-mac.sh        # macOS, keeps your keys
# add --purge to either one to remove the keys too
```

On Windows:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\windows\uninstall-windows.ps1
# add -Purge to remove settings and keys too
```
