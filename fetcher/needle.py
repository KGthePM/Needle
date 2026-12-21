#!/usr/bin/env python3
"""
needle: one JSON snapshot of your Claude, ChatGPT/Codex, Gemini, GitHub Copilot, z.ai and
OpenRouter limits, plus a running count of the tokens you run on local models.

  needle            refresh (respects per-provider cooldowns), print JSON
  needle --text     same, but a readable table for the terminal
  needle --cached   print the last snapshot without touching the network
  needle --force    skip cooldowns for z.ai / OpenRouter (Claude and Codex keep a floor)
  needle --debug    also dump raw API responses to stderr
  needle --update   download the latest release and rerun the installer
  needle --check-updates  look for a new release now instead of waiting for the daily check
  needle --set-notify on|off  low-limit notifications on the Mac and Windows front ends
  needle --set-mac-menu-bar-window MODE  tightest, 5-hour, weekly, both, alternate or icon
  needle --add-account SERVICE NAME WHERE  another claude, codex or gemini sign-in folder,
                                           or a GitHub user for copilot
  needle --remove-account SERVICE NAME
  needle --set-budget SERVICE DOLLARS      monthly budget for anthropic_api or openai_api (or off)

Standard library only. Works on Linux, macOS and Windows.
"""
import base64
import binascii
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

VERSION = "1.27.0"
TIMEOUT = 10


def default_paths(platform=None, environ=None, home=None):
    """Return platform-native config and cache paths."""
    platform = platform or sys.platform
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    if platform == "win32":
        config_root = Path(environ.get("APPDATA") or home / "AppData" / "Roaming")
        cache_root = Path(environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        return config_root / "Needle" / "config.json", cache_root / "Needle" / "cache" / "usage.json"
    config_root = Path(environ.get("XDG_CONFIG_HOME") or home / ".config")
    cache_root = Path(environ.get("XDG_CACHE_HOME") or home / ".cache")
    return config_root / "needle" / "config.json", cache_root / "needle" / "usage.json"


_DEFAULT_CONFIG, _DEFAULT_CACHE = default_paths()
CONFIG_PATH = Path(os.environ.get("NEEDLE_CONFIG") or _DEFAULT_CONFIG).expanduser()
CACHE_PATH = Path(os.environ.get("NEEDLE_CACHE") or _DEFAULT_CACHE).expanduser()

# Seconds between real API calls per provider. Anthropic's usage endpoint backs off
# hard if polled too often (and that backoff can hit Claude Code itself), so Claude
# has a 5-minute floor that --force does not bypass. Codex's endpoint is ChatGPT's own
# backend, so it gets a short floor too.
COOLDOWN = {"claude": 300, "codex": 300, "zai": 60, "openrouter": 60, "gemini": 300, "copilot": 120,
            "anthropic_api": 300, "openai_api": 300, "local": 60}
HARD_FLOOR = {"claude": 300, "codex": 60, "gemini": 60, "copilot": 60}

FIVE_HOURS = 5 * 3600
ONE_WEEK = 7 * 86400
DEBUG = False


class ProviderError(Exception):
    pass


class SignInExpired(ProviderError):
    """Every sign-in Needle found has expired."""


class SignInNeeded(ProviderError):
    """No plan sign-in is available. This can also happen during initial setup."""


class ResponseError(ProviderError):
    """The provider answered, but its response could not produce usage data."""


class MissingKey(ProviderError):
    """No key configured yet. Front ends can show this as 'not set up' rather than an error."""


# ----------------------------------------------------------------- helpers

def log(*parts):
    if DEBUG:
        print(*parts, file=sys.stderr)


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    """Atomically write private JSON configuration or cache data."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
        if os.name != "nt":
            os.chmod(path, 0o600)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def http_get(url, headers):
    req = urllib.request.Request(url, headers={"Accept": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        body = resp.read().decode("utf-8", "replace")
    log(f"--- GET {url}\n{body}\n")
    return json.loads(body)


def parse_ts(value):
    """ISO string or epoch (s or ms) -> epoch seconds, or None."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else float(value)
    text = str(value).strip().replace("Z", "+00:00")
    for candidate in (text, text.split(".")[0] + text[-6:] if "." in text else text):
        try:
            dt = datetime.fromisoformat(candidate)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            continue
    return None


def window(label, used, resets_at=None, length=None, detail=None):
    used = max(0.0, min(100.0, float(used)))
    w = {"label": label, "used": round(used, 1), "resets_at": resets_at, "window_seconds": length}
    if detail:
        w["detail"] = detail
    return w


def friendly(err, provider):
    if isinstance(err, ProviderError):
        return str(err)
    if isinstance(err, urllib.error.HTTPError):
        if err.code == 401:
            if provider == "claude":
                return "Sign-in expired. Run `claude` in a terminal once to refresh it."
            if provider == "codex":
                return "Sign-in expired. Open OpenCode or Codex once to refresh it."
            if provider == "gemini":
                return "Sign-in expired. Run `gemini` in a terminal once to refresh it."
            if provider == "copilot":
                return "GitHub sign-in was rejected. Run `gh auth login` again."
            return "API key was rejected. Change it in Settings."
        if err.code == 403:
            return "This key isn't allowed to read usage."
        if err.code == 429:
            return "Rate-limited. Showing the last values."
        return f"Server returned HTTP {err.code}."
    if isinstance(err, urllib.error.URLError):
        return "Couldn't reach the server. Check your connection."
    return f"Unexpected response ({type(err).__name__})."


# ----------------------------------------------------------------- Claude

def claude_keychain():
    """Claude Code's sign-in from the macOS login Keychain, or None."""
    try:
        out = subprocess.run(
            ["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
            capture_output=True, text=True, timeout=60,
        )
        if out.returncode == 0:
            return json.loads(out.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def claude_oauths(cfg):
    """Every Claude plan sign-in Needle can find, expired or not."""
    path = Path(cfg.get("credentials_path", "~/.claude/.credentials.json")).expanduser()
    found = [load_json(path, None) if path.exists() else None]
    if sys.platform == "darwin" and not cfg.get("config_dir"):
        # On macOS Claude Code keeps its live sign-in in the login Keychain. A
        # credentials file can also linger there without being refreshed, so
        # read both and prefer whichever expires later.
        found.append(claude_keychain())
    found = [data for data in found if isinstance(data, dict)]
    if not found and cfg.get("config_dir") and sys.platform == "darwin":
        # Claude Code on the Mac keeps sign-ins in the Keychain, not in the account's folder.
        raise ProviderError("Extra Claude accounts need a .credentials.json in their folder, "
                            "which Claude Code on the Mac doesn't write.")
    if not found:
        raise SignInNeeded("Not signed in. Run `claude` and log in with your plan.")
    oauths = [data.get("claudeAiOauth") or {} for data in found]
    oauths = [oauth for oauth in oauths if isinstance(oauth, dict) and oauth.get("accessToken")]
    if not oauths:
        raise SignInNeeded("No plan sign-in found. Run `claude` to log in with your plan (it may be using an API key).")
    return oauths


def claude_expiry(oauth):
    expires = parse_ts(oauth.get("expiresAt"))
    return float("inf") if expires is None else expires


def latest_claude_expiry(cfg):
    try:
        return max(claude_expiry(oauth) for oauth in claude_oauths(cfg))
    except ProviderError:
        return None


def claude_credentials(cfg):
    """Unexpired Claude sign-ins as (token, plan) pairs, latest expiry first."""
    live = sorted((o for o in claude_oauths(cfg) if claude_expiry(o) >= time.time()),
                  key=claude_expiry, reverse=True)
    if not live:
        raise SignInExpired("Sign-in expired. Run `claude` in a terminal once to refresh it.")
    pairs = []
    for oauth in live:
        pair = (oauth["accessToken"], oauth.get("subscriptionType"))
        if pair[0] not in (token for token, _ in pairs):
            pairs.append(pair)
    return pairs


RETRY_EXPIRED = "Sign-in expired. Needle will try again shortly, or run `claude` in a terminal."
CLAUDE_BIN_DIRS = ("~/.local/bin", "~/.claude/local", "/opt/homebrew/bin", "/usr/local/bin")


def claude_cli():
    """Path to the claude command. Menu bar apps get a short PATH, so check the usual spots."""
    found = shutil.which("claude")
    if found:
        return found
    for directory in CLAUDE_BIN_DIRS:
        path = Path(directory).expanduser() / "claude"
        if os.access(path, os.X_OK):
            return str(path)
    return None


def claude_refresh_path(cfg=None):
    slug = (cfg or {}).get("account_slug")
    return CACHE_PATH.with_name(f"claude-refresh-{slug}.json" if slug else "claude-refresh.json")


def refresh_claude_sign_in(cfg):
    """Have Claude Code refresh its own sign-in. Needle itself never refreshes or writes it.

    Each attempt is recorded in claude-refresh.json next to the cache, so a failed
    refresh can be explained later without --debug.
    """
    cli = claude_cli()
    if not cli:
        return False
    # Drop sign-ins handed down by a parent app so claude checks its own stored one.
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    if cfg.get("config_dir"):  # an extra account keeps its sign-in in its own folder
        env["CLAUDE_CONFIG_DIR"] = str(Path(cfg["config_dir"]).expanduser())
    # Claude Code finds its Keychain item by user name and reports signed out without it.
    if not env.get("USER"):
        try:
            env["USER"] = getpass.getuser()
        except (KeyError, OSError):
            pass
    before = latest_claude_expiry(cfg)
    try:
        exit_code = subprocess.run([cli, "auth", "status"], capture_output=True, text=True,
                                   timeout=30, env=env, stdin=subprocess.DEVNULL).returncode
    except (OSError, subprocess.SubprocessError) as err:
        exit_code = type(err).__name__
    after = latest_claude_expiry(cfg)
    renewed = after is not None and (before is None or after > before)
    record = {"at": time.time(), "exit_code": exit_code, "renewed": renewed,
              # A sign-in with no expiry counts as never expiring; JSON has no infinity.
              "expires_before": None if before == float("inf") else before,
              "expires_after": None if after == float("inf") else after}
    try:
        write_json(claude_refresh_path(cfg), record)
    except OSError:
        pass
    log(f"--- ran claude auth status to refresh the sign-in: {record}")
    return True


def claude_usage(cfg, sign_ins):
    for i, (token, plan) in enumerate(sign_ins):
        try:
            return http_get("https://api.anthropic.com/api/oauth/usage", {
                "Authorization": f"Bearer {token}",
                "anthropic-beta": "oauth-2025-04-20",
                "User-Agent": cfg.get("user_agent", f"needle/{VERSION}"),
            }), plan
        except urllib.error.HTTPError as err:
            # A rejected sign-in may just be stale; try the next one before giving up.
            if err.code != 401 or i == len(sign_ins) - 1:
                raise


def fetch_claude(cfg):
    try:
        data, plan = claude_usage(cfg, claude_credentials(cfg))
    except (SignInExpired, urllib.error.HTTPError) as err:
        if isinstance(err, urllib.error.HTTPError) and err.code != 401:
            raise
        if not refresh_claude_sign_in(cfg):
            raise
        try:
            data, plan = claude_usage(cfg, claude_credentials(cfg))
        except (SignInExpired, urllib.error.HTTPError) as retry_err:
            if isinstance(retry_err, urllib.error.HTTPError) and retry_err.code != 401:
                raise
            # Claude Code ran but couldn't refresh, often because the network isn't up
            # yet after waking. The next refresh asks it again.
            raise SignInExpired(RETRY_EXPIRED) from retry_err
    spec = [("five_hour", "5-hour", FIVE_HOURS), ("seven_day", "Weekly", ONE_WEEK)]
    if cfg.get("show_model_windows"):
        spec += [("seven_day_opus", "Weekly Opus", ONE_WEEK), ("seven_day_sonnet", "Weekly Sonnet", ONE_WEEK)]
    windows = []
    for key, label, length in spec:
        w = data.get(key)
        if isinstance(w, dict) and w.get("utilization") is not None:
            windows.append(window(label, w["utilization"], parse_ts(w.get("resets_at")), length))
    if not windows:
        raise ResponseError("No usage windows returned for this account.")
    return {"plan": plan.title() if isinstance(plan, str) else None, "windows": windows}


# --------------------------------------------------------- ChatGPT / Codex

def jwt_claims(token):
    """Payload of a JWT, unverified. Only used to read expiry and account id."""
    try:
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return claims if isinstance(claims, dict) else {}
    except (AttributeError, binascii.Error, IndexError, UnicodeDecodeError, ValueError):
        return {}


def account_from_claims(claims):
    if not isinstance(claims, dict):
        return None
    auth = claims.get("https://api.openai.com/auth") or {}
    if not isinstance(auth, dict):
        auth = {}
    organizations = claims.get("organizations") or []
    organization = organizations[0] if organizations and isinstance(organizations[0], dict) else {}
    return claims.get("chatgpt_account_id") or auth.get("chatgpt_account_id") or organization.get("id")


def opencode_cli():
    """Find OpenCode even when a desktop launcher inherits a short PATH."""
    home = Path.home()
    extra = [home / ".opencode" / "bin", home / ".local" / "bin"]
    if os.name == "nt":
        names = ("opencode.exe", "opencode.cmd", "opencode.bat")
        extra.append(Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "npm")
    else:
        names = ("opencode",)
        extra.extend((Path("/opt/homebrew/bin"), Path("/usr/local/bin")))
    for directory in [*(Path(p.strip('"')) for p in os.get_exec_path()), *extra]:
        # Do not pick up an executable from the working directory or a relative PATH entry.
        if directory.is_absolute():
            for name in names:
                found = shutil.which(str(directory / name))
                if found:
                    return found
    return None


def opencode_service_entries():
    """Read OpenCode 2 credentials via its authenticated local CLI, or None if unavailable."""
    cli = opencode_cli()
    if not cli:
        return None
    options = dict(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                   encoding="utf-8", errors="replace", cwd=Path.home(), timeout=TIMEOUT,
                   check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        version = subprocess.run([cli, "--version"], **options).stdout.strip()
        match = re.fullmatch(r"(?:opencode\s+)?v?(\d+)\.\d+\.\d+(?:[-+]\S+)?", version)
        if not match or int(match[1]) < 2:
            return None
        # Let the CLI discover and authenticate to its own service. The response
        # contains secrets, so don't use the HTTP debug logger or print CLI output.
        reply = subprocess.run([cli, "api", "get", "/api/credential"], **options)
        data = json.loads(reply.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        log("OpenCode: local sign-in service unavailable.")
        return None
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        log("OpenCode: unrecognized local sign-in response.")
        return None
    return data["data"]


def opencode_oauth_credentials(auth, live=False):
    if auth.get("type") != "oauth":
        raise SignInNeeded("OpenCode is not using a ChatGPT plan sign-in (it may be using an API key).")
    token = auth.get("access")
    if not isinstance(token, str) or not token:
        raise ProviderError("OpenCode's ChatGPT sign-in has no access token. Reconnect OpenAI in OpenCode.")
    claims = jwt_claims(token)
    expires = parse_ts(auth.get("expires"))
    if expires is None:
        expires = parse_ts(claims.get("exp"))
    if expires is not None and expires <= time.time():
        if live:
            raise ProviderError("OpenCode's active ChatGPT sign-in expired. If it doesn't renew, sign in again in OpenCode.")
        raise ProviderError("OpenCode's ChatGPT sign-in expired. Open OpenCode once to refresh it.")
    metadata = auth.get("metadata") if live else auth
    account = metadata.get("accountId") if isinstance(metadata, dict) else None
    return token, account or account_from_claims(claims), "OpenCode"


def opencode_credentials(cfg):
    if "opencode_auth_path" not in cfg:
        entries = opencode_service_entries()
        if entries is not None:
            active = [entry for entry in entries if isinstance(entry, dict)
                      and entry.get("integrationID") == "openai" and entry.get("active") is True]
            # A live service with no active sign-in is authoritative; don't use an old V1 account.
            if not active:
                return None
            auth = active[0].get("value")
            if len(active) != 1 or not isinstance(auth, dict):
                raise ProviderError("Couldn't read OpenCode's active sign-in.")
            return opencode_oauth_credentials(auth, live=True)

    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    path = Path(cfg.get("opencode_auth_path", data_home / "opencode" / "auth.json")).expanduser()
    if not path.exists():
        return None
    data = load_json(path, None)
    if not isinstance(data, dict):
        raise ProviderError("Couldn't read OpenCode's sign-in file.")
    auth = data.get("openai")
    if not isinstance(auth, dict):
        return None
    return opencode_oauth_credentials(auth)


def codex_cli_credentials(cfg):
    home = Path(os.environ.get("CODEX_HOME") or "~/.codex").expanduser()
    path = Path(cfg.get("auth_path", home / "auth.json")).expanduser()
    if not path.exists():
        return None
    data = load_json(path, None)
    if not isinstance(data, dict):
        raise ProviderError("Couldn't read Codex's sign-in file.")
    tokens = data.get("tokens") or {}
    token = tokens.get("access_token")
    if not token:
        raise ProviderError("No plan sign-in found. Codex may be using an API key.")
    claims = jwt_claims(token)
    expires = parse_ts(claims.get("exp"))
    if expires is not None and expires < time.time():
        raise ProviderError("Sign-in expired. Open Codex once to refresh it.")
    account = tokens.get("account_id") or account_from_claims(jwt_claims(tokens.get("id_token"))) \
        or account_from_claims(claims)
    return token, account, "Codex CLI"


def codex_credentials(cfg):
    source = str(cfg.get("credential_source", "auto")).lower()
    if source not in ("auto", "opencode", "codex"):
        raise ProviderError("credential_source must be auto, opencode or codex.")
    readers = {
        "opencode": opencode_credentials,
        "codex": codex_cli_credentials,
    }
    order = ("opencode", "codex") if source == "auto" else (source,)
    problems = []
    for name in order:
        try:
            credentials = readers[name](cfg)
            if credentials:
                return credentials
        except ProviderError as err:
            problems.append(str(err))
    if problems:
        raise ProviderError(problems[0])
    if source == "opencode":
        raise ProviderError("Not signed in. Connect OpenAI to your ChatGPT plan in OpenCode.")
    if source == "codex":
        raise ProviderError("Not signed in. Run `codex` and log in with your ChatGPT plan.")
    raise ProviderError("Not signed in. Connect OpenAI in OpenCode or log in with Codex CLI.")


CODEX_PLANS = {"prolite": "Pro Lite", "promax": "Pro Max"}


def codex_usage(cfg, credentials):
    token, account, _ = credentials
    headers = {
        "Authorization": f"Bearer {token}",
        # chatgpt.com sits behind bot protection, so present the same agent Codex does.
        "User-Agent": cfg.get("user_agent", "codex-cli"),
    }
    if account:
        headers["ChatGPT-Account-Id"] = account
    return http_get("https://chatgpt.com/backend-api/wham/usage", headers)


def fetch_codex(cfg):
    credentials = codex_credentials(cfg)
    source = credentials[2]
    while True:
        try:
            data = codex_usage(cfg, credentials)
            break
        except urllib.error.HTTPError as err:
            if err.code != 401:
                raise
        # An unexpired OpenCode sign-in can still be rejected by the usage API.
        # Only auto mode may switch accounts, and only to a different token.
        if source == "OpenCode" and str(cfg.get("credential_source", "auto")).lower() == "auto":
            try:
                fallback = codex_cli_credentials(cfg)
            except ProviderError:
                fallback = None
            if fallback and fallback[0] != credentials[0]:
                credentials = fallback
                source = credentials[2]
                continue
        action = "Reconnect OpenAI in OpenCode" if source == "OpenCode" else "Sign in again in Codex CLI"
        raise ResponseError(f"{source} sign-in was rejected. {action} if it persists.")
    limits = data.get("rate_limit") or {}
    windows = []
    for key, fallback in (("primary_window", "5-hour"), ("secondary_window", "Weekly")):
        w = limits.get(key)
        if not isinstance(w, dict) or w.get("used_percent") is None:
            continue
        # Label by length when given (a plan could have only a weekly window), else by position.
        secs = w.get("limit_window_seconds")
        label = fallback if not secs else "5-hour" if secs <= 86400 else "Weekly"
        windows.append(window(label, w["used_percent"], parse_ts(w.get("reset_at")),
                              FIVE_HOURS if label == "5-hour" else ONE_WEEK))
    if not windows:
        raise ResponseError("No usage windows returned for this account.")
    windows.sort(key=lambda w: w["label"] != "5-hour")
    plan = data.get("plan_type")
    plan = CODEX_PLANS.get(plan, plan.replace("_", " ").title()) if isinstance(plan, str) else None
    return {"plan": plan, "source": source, "windows": windows}


# ----------------------------------------------------------------- z.ai

ZAI_UNITS = {3: ("5-hour", FIVE_HOURS), 6: ("Weekly", ONE_WEEK)}  # TOKENS_LIMIT.unit


def fetch_zai(cfg):
    key = os.environ.get("ZAI_API_KEY") or cfg.get("api_key")
    if not key:
        raise MissingKey("Add your z.ai API key in Settings.")
    base = cfg.get("base_url", "https://api.z.ai/api/monitor").rstrip("/")
    body = http_get(f"{base}/usage/quota/limit", {"Authorization": f"Bearer {key}", "Accept-Language": "en-US,en"})
    if body.get("success") is False or body.get("code") not in (None, 0, 200):
        raise ResponseError(f"z.ai said: {body.get('msg') or 'unknown error'}")
    data = body.get("data") if isinstance(body.get("data"), dict) else body
    limits = data.get("limits") or []

    token_windows, extra = [], []
    for lim in limits:
        kind = lim.get("type")
        reset = parse_ts(lim.get("nextResetTime"))
        pct = lim.get("percentage")
        cap, used_n = lim.get("usage"), lim.get("currentValue")
        if pct is None and cap:
            pct = 100.0 * (used_n or 0) / cap
        if pct is None:
            continue
        if kind == "TOKENS_LIMIT":
            label, length = ZAI_UNITS.get(lim.get("unit"), (None, None))
            token_windows.append((label, length, pct, reset))
        elif kind == "TIME_LIMIT" and cfg.get("show_tool_calls", True):
            detail = f"{used_n:,} of {cap:,}" if isinstance(cap, int) and isinstance(used_n, int) else None
            extra.append(window("Tool calls", pct, reset, None, detail))

    # Unknown units: fall back to "the one resetting soonest is the 5-hour window".
    if any(label is None for label, *_ in token_windows):
        token_windows.sort(key=lambda t: t[3] or float("inf"))
        fallback = [("5-hour", FIVE_HOURS), ("Weekly", ONE_WEEK)]
        token_windows = [
            (lbl or fallback[min(i, 1)][0], ln or fallback[min(i, 1)][1], p, r)
            for i, (lbl, ln, p, r) in enumerate(token_windows)
        ]
    order = {"5-hour": 0, "Weekly": 1}
    token_windows.sort(key=lambda t: order.get(t[0], 9))
    windows = [window(lbl, p, r, ln) for lbl, ln, p, r in token_windows] + extra
    if not windows:
        raise ResponseError("No quota windows returned. Is this a Coding Plan key?")
    level = data.get("level")
    return {"plan": str(level).title() if level else None, "windows": windows}


# ----------------------------------------------------------------- OpenRouter

def fetch_openrouter(cfg):
    key = os.environ.get("OPENROUTER_API_KEY") or cfg.get("api_key")
    if not key:
        raise MissingKey("Add an OpenRouter key in Settings.")
    auth = {"Authorization": f"Bearer {key}"}
    try:  # account balance (needs a management key)
        d = http_get("https://openrouter.ai/api/v1/credits", auth)["data"]
        total, spent = float(d["total_credits"]), float(d["total_usage"])
        return {"balance": {"label": "Credits", "remaining": round(total - spent, 2), "total": round(total, 2)}}
    except urllib.error.HTTPError as e:
        if e.code not in (401, 403):
            raise
        log(f"/credits returned {e.code}; falling back to /key")
    d = http_get("https://openrouter.ai/api/v1/key", auth)["data"]  # per-key limit, any key
    limit, spent = d.get("limit"), float(d.get("usage") or 0)
    if limit is None:
        return {"balance": {"label": "Key spend", "remaining": None, "total": None, "spent": round(spent, 2)}}
    remaining = d.get("limit_remaining")
    remaining = float(remaining) if remaining is not None else float(limit) - spent
    return {"balance": {"label": "Key limit", "remaining": round(remaining, 2), "total": round(float(limit), 2)}}


# ----------------------------------------------------------------- Gemini
#
# Reads the Gemini CLI's own sign-in (~/.gemini/oauth_creds.json) and asks Google's
# Code Assist service, the one the CLI itself talks to, how much of each model's quota
# is left. Needle never writes the sign-in file. When its access token has expired,
# Needle swaps the stored refresh token for a short-lived token in memory, using the
# OAuth client the installed Gemini CLI ships with, the same way the CLI would.

GEMINI_API = "https://cloudcode-pa.googleapis.com/v1internal"
GEMINI_DAY = 86400  # Code Assist quotas reset daily
GEMINI_CLIENT = re.compile(rb"""OAUTH_CLIENT_(ID|SECRET)\s*=\s*["']([^"']+)["']""")


def gemini_home():
    return Path(os.environ.get("GEMINI_CLI_HOME") or Path.home()).expanduser() / ".gemini"


def gemini_cli_packages():
    """Folders where the Gemini CLI package may be installed, most likely first."""
    home = Path.home()
    found = []
    cli = shutil.which("gemini") or next(
        (str(p) for p in (home / ".local" / "bin" / "gemini", Path("/opt/homebrew/bin/gemini"),
                          Path("/usr/local/bin/gemini")) if p.exists()), None)
    if cli:
        # The command is normally a symlink into .../node_modules/@google/gemini-cli/.
        real = Path(os.path.realpath(cli))
        for parent in real.parents:
            if parent.name == "gemini-cli" and parent.parent.name == "@google":
                found.append(parent)
                break
        # Windows npm shims sit next to their node_modules folder.
        found.append(Path(cli).parent / "node_modules" / "@google" / "gemini-cli")
    roots = [home / ".local" / "share" / "gemini-cli" / "node_modules",
             home / ".npm-global" / "lib" / "node_modules",
             Path("/opt/homebrew/lib/node_modules"), Path("/usr/local/lib/node_modules"),
             Path("/usr/lib/node_modules")]
    if os.name == "nt":
        roots.insert(0, Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "npm" / "node_modules")
    found += [root / "@google" / "gemini-cli" for root in roots]
    return [p for p in dict.fromkeys(found) if p.is_dir()]


def gemini_oauth_client(cfg):
    """The Gemini CLI's public OAuth client id and secret, read from its installed files."""
    if cfg.get("oauth_client_id") and cfg.get("oauth_client_secret"):
        return cfg["oauth_client_id"], cfg["oauth_client_secret"]
    import mmap
    for package in gemini_cli_packages():
        files = [package / "node_modules" / "@google" / "gemini-cli-core" / "dist" / "src" / "code_assist" / "oauth2.js",
                 package.parent / "gemini-cli-core" / "dist" / "src" / "code_assist" / "oauth2.js"]
        # Bundled releases put it in one big chunk; look in the largest files first.
        bundle = package / "bundle"
        if bundle.is_dir():
            files += sorted(bundle.glob("*.js"), key=lambda p: p.stat().st_size, reverse=True)
        for path in files:
            try:
                with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
                    at = data.find(b"OAUTH_CLIENT_SECRET")
                    if at < 0:
                        continue
                    values = dict(m.groups() for m in GEMINI_CLIENT.finditer(data[max(0, at - 2000):at + 2000]))
            except (OSError, ValueError):
                continue
            if values.get(b"ID") and values.get(b"SECRET"):
                return values[b"ID"].decode(), values[b"SECRET"].decode()
    return None


def gemini_access_token(cfg, creds, force_refresh=False):
    token = creds.get("access_token")
    expires = parse_ts(creds.get("expiry_date"))
    if token and not force_refresh and (expires is None or expires > time.time() + 60):
        return token
    refresh = creds.get("refresh_token")
    client = gemini_oauth_client(cfg) if refresh else None
    if not client:
        raise SignInExpired("Sign-in expired. Run `gemini` in a terminal once to refresh it.")
    import urllib.parse
    body = urllib.parse.urlencode({"client_id": client[0], "client_secret": client[1],
                                   "refresh_token": refresh, "grant_type": "refresh_token"}).encode()
    req = urllib.request.Request("https://oauth2.googleapis.com/token", data=body,
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as err:
        if err.code in (400, 401):
            raise SignInExpired("Google ended the Gemini CLI sign-in. Run `gemini` and sign in again.") from None
        raise
    log("--- refreshed the Gemini access token in memory (not saved)")
    if not isinstance(data, dict) or not data.get("access_token"):
        raise ResponseError("Google didn't return a Gemini access token.")
    return data["access_token"]


def gemini_post(token, method, payload):
    req = urllib.request.Request(f"{GEMINI_API}:{method}", data=json.dumps(payload).encode(), headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "Accept": "application/json", "User-Agent": f"needle/{VERSION}"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        body = resp.read().decode("utf-8", "replace")
    log(f"--- POST {GEMINI_API}:{method}\n{body}\n")
    return json.loads(body)


def gemini_model_label(model_id):
    """gemini-2.5-pro -> 2.5 Pro, gemini-2.5-flash-lite -> 2.5 Flash Lite."""
    name = str(model_id).removeprefix("models/").removeprefix("gemini-")
    words = [w if w[:1].isdigit() else w.title() for w in name.replace("_", "-").split("-") if w]
    return " ".join(words) or str(model_id)


def gemini_order(w):
    """Pro first, then Flash, then Flash Lite and the rest; newest version first within each."""
    label = w["label"]
    family = 0 if "Pro" in label else 1 if "Flash" in label and "Lite" not in label else 2
    version = re.match(r"\d+(?:\.\d+)?", label)
    return family, -float(version.group()) if version else 0, label


def gemini_project(response):
    project = response.get("cloudaicompanionProject")
    if isinstance(project, dict):
        project = project.get("id") or project.get("name")
    return project if isinstance(project, str) and project else None


def fetch_gemini(cfg):
    home = Path(cfg["home"]).expanduser() if cfg.get("home") else gemini_home()
    path = Path(cfg.get("credentials_path", home / "oauth_creds.json")).expanduser()
    settings = load_json(home / "settings.json", {})
    selected = ((settings.get("security") or {}).get("auth") or {}).get("selectedType") \
        if isinstance(settings, dict) else None
    selected = selected or (settings.get("selectedAuthType") if isinstance(settings, dict) else None)
    if selected in ("gemini-api-key", "vertex-ai"):
        raise ProviderError("Gemini CLI uses an API key, and Google doesn't report quota for API keys.")
    creds = load_json(path, None) if path.exists() else None
    if not isinstance(creds, dict) or not (creds.get("access_token") or creds.get("refresh_token")):
        raise ProviderError("Not signed in. Run `gemini` and choose Sign in with Google.")

    token = gemini_access_token(cfg, creds)
    meta = {"ideType": "IDE_UNSPECIFIED", "platform": "PLATFORM_UNSPECIFIED", "pluginType": "GEMINI"}
    project = cfg.get("project") or os.environ.get("GOOGLE_CLOUD_PROJECT") or os.environ.get("GOOGLE_CLOUD_PROJECT_ID")
    load_req = {"metadata": {**meta, "duetProject": project} if project else meta}
    if project:
        load_req["cloudaicompanionProject"] = project
    try:
        loaded = gemini_post(token, "loadCodeAssist", load_req)
    except urllib.error.HTTPError as err:
        if err.code != 401:
            raise
        # The saved token can be revoked early; a fresh one from the refresh token may still work.
        token = gemini_access_token(cfg, creds, force_refresh=True)
        loaded = gemini_post(token, "loadCodeAssist", load_req)

    tier = loaded.get("paidTier") or loaded.get("currentTier") or {}
    if not tier:
        reasons = [t.get("reasonMessage") for t in loaded.get("ineligibleTiers") or [] if isinstance(t, dict)]
        reason = next((r for r in reasons if r), None)
        reason = reason.split(". ")[0].rstrip(".") + "." if reason else None  # first sentence is enough
        raise ResponseError(f"Google says this account has no Gemini Code Assist plan. {reason}" if reason
                            else "Google says this account has no Gemini Code Assist plan.")
    project = gemini_project(loaded) or project
    if not project:
        raise ResponseError("Google didn't name a Gemini project for this account. Set GOOGLE_CLOUD_PROJECT.")
    try:
        quota = gemini_post(token, "retrieveUserQuota", {"project": project})
    except urllib.error.HTTPError as err:
        if err.code == 403:
            raise ResponseError("Google won't share Gemini quota for this account (it needs a Code Assist "
                                "or Google AI plan).") from None
        raise

    best = {}  # one window per model, keeping its tightest bucket
    for bucket in quota.get("buckets") or []:
        if not isinstance(bucket, dict) or not bucket.get("modelId") or bucket.get("remainingFraction") is None:
            continue
        try:
            left = float(bucket["remainingFraction"])
        except (TypeError, ValueError):
            continue
        model = bucket["modelId"]
        if model in best and best[model][0] <= left:
            continue
        detail = None
        amount = bucket.get("remainingAmount")
        if amount not in (None, "") and left > 0:
            try:
                remaining = int(amount)
                detail = f"{remaining:,} of {round(remaining / left):,} left"
            except (TypeError, ValueError):
                pass
        best[model] = (left, parse_ts(bucket.get("resetTime")), detail)
    if not best:
        raise ResponseError("Google returned no Gemini quota for this account.")
    windows = [window(gemini_model_label(model), 100 * (1 - left), reset, GEMINI_DAY, detail)
               for model, (left, reset, detail) in best.items()]
    windows.sort(key=gemini_order)
    return {"plan": tier.get("name") or None, "windows": windows}


# ----------------------------------------------------------------- GitHub Copilot
#
# Copilot's own editors read the signed-in account's quota from GitHub's
# copilot_internal/user endpoint. Needle asks the same endpoint with a sign-in it
# already has: a Copilot editor plugin's saved sign-in, or the GitHub CLI's.

COPILOT_QUOTAS = (("premium_interactions", "Premium requests"), ("chat", "Chat"), ("completions", "Completions"))


def copilot_editor_tokens():
    """oauth_token values saved by Copilot editor plugins (VS Code, JetBrains, Vim, Xcode)."""
    if os.name == "nt":
        roots = [Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "github-copilot"]
    else:
        roots = [Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "github-copilot"]
    tokens = []
    for root in roots:
        for name in ("apps.json", "hosts.json"):
            data = load_json(root / name, None)
            if not isinstance(data, dict):
                continue
            for key, entry in data.items():
                if str(key).split(":")[0] == "github.com" and isinstance(entry, dict) and entry.get("oauth_token"):
                    tokens.append(entry["oauth_token"])
    return tokens


def gh_cli():
    found = shutil.which("gh")
    if found:
        return found
    extra = [Path("/opt/homebrew/bin/gh"), Path("/usr/local/bin/gh"), Path("/usr/bin/gh")]
    if os.name == "nt":
        extra = [Path(os.environ.get("ProgramFiles") or "C:/Program Files") / "GitHub CLI" / "gh.exe"]
    return next((str(p) for p in extra if p.exists()), None)


def gh_token(user=None):
    cli = gh_cli()
    if not cli:
        return None
    args = [cli, "auth", "token", "--hostname", "github.com"] + (["--user", user] if user else [])
    try:
        out = subprocess.run(args, stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=TIMEOUT,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    token = out.stdout.strip()
    return token if out.returncode == 0 and token else None


def copilot_credentials(cfg):
    """(token, source) pairs to try, in order."""
    source = str(cfg.get("credential_source", "auto")).lower()
    if source not in ("auto", "editor", "gh"):
        raise ProviderError("credential_source must be auto, editor or gh.")
    found = []
    if source in ("auto", "editor"):
        found += [(token, "Copilot editor sign-in") for token in copilot_editor_tokens()]
    if source in ("auto", "gh"):
        user = cfg.get("github_user")
        token = gh_token(user)
        if token:
            found.append((token, f"GitHub CLI ({user})" if user else "GitHub CLI"))
        elif user:
            raise ProviderError(f"The GitHub CLI has no sign-in for {user}. Run `gh auth login` as {user}.")
    unique = []
    for token, name in found:
        if token not in (t for t, _ in unique):
            unique.append((token, name))
    if not unique:
        raise ProviderError("Not signed in. Run `gh auth login`, or sign in to Copilot in your editor.")
    return unique


def copilot_month_start(reset):
    """Start of the monthly window that ends at reset (the same day one month earlier)."""
    end = datetime.fromtimestamp(reset, timezone.utc)
    year, month = (end.year, end.month - 1) if end.month > 1 else (end.year - 1, 12)
    for day in range(end.day, 0, -1):
        try:
            return end.replace(year=year, month=month, day=day).timestamp()
        except ValueError:
            continue
    return reset - 30 * 86400


def copilot_plan(data):
    sku = str(data.get("access_type_sku") or "")
    if "free" in sku:
        return "Free"
    plan = data.get("copilot_plan")
    if not isinstance(plan, str) or not plan:
        return None
    return {"individual": "Pro", "individual_pro": "Pro+", "business": "Business",
            "enterprise": "Enterprise"}.get(plan, plan.replace("_", " ").title())


def fetch_copilot(cfg):
    sign_ins = copilot_credentials(cfg)
    data, source = None, None
    for i, (token, source) in enumerate(sign_ins):
        try:
            data = http_get("https://api.github.com/copilot_internal/user", {
                "Authorization": f"token {token}", "User-Agent": f"needle/{VERSION}",
                "X-GitHub-Api-Version": "2025-04-01"})
            break
        except urllib.error.HTTPError as err:
            last = i == len(sign_ins) - 1
            if err.code in (401, 403, 404) and not last:
                continue  # an old editor sign-in; try the next one
            if err.code == 404:
                raise ResponseError("This GitHub account doesn't have Copilot.") from None
            if err.code == 401:
                raise ResponseError(f"{source} sign-in was rejected. Sign in to GitHub again.") from None
            raise
    reset = parse_ts(data.get("quota_reset_date_utc") or data.get("quota_reset_date")
                     or data.get("limited_user_reset_date"))
    length = reset - copilot_month_start(reset) if reset else None
    windows = []
    snapshots = data.get("quota_snapshots") if isinstance(data.get("quota_snapshots"), dict) else {}
    for key, label in COPILOT_QUOTAS:
        q = snapshots.get(key)
        if not isinstance(q, dict) or q.get("unlimited"):
            continue
        entitlement, remaining = q.get("entitlement"), q.get("remaining", q.get("quota_remaining"))
        if not isinstance(entitlement, (int, float)) or entitlement <= 0:
            continue  # not part of this plan (premium requests on Copilot Free)
        pct = q.get("percent_remaining")
        if pct is None and isinstance(remaining, (int, float)):
            pct = 100.0 * remaining / entitlement
        if pct is None:
            continue
        detail = f"{max(0, round(remaining)):,} of {round(entitlement):,} left" \
            if isinstance(remaining, (int, float)) else None
        windows.append(window(label, 100 - float(pct), reset, length, detail))
    if not windows and isinstance(data.get("limited_user_quotas"), dict):
        # Older Copilot Free responses: what's left now, and the monthly allowance.
        totals = data.get("monthly_quotas") or {}
        for key, label in COPILOT_QUOTAS[1:]:
            remaining, total = data["limited_user_quotas"].get(key), totals.get(key)
            if isinstance(remaining, (int, float)) and isinstance(total, (int, float)) and total > 0:
                windows.append(window(label, 100 - 100.0 * remaining / total, reset, length,
                                      f"{round(remaining):,} of {round(total):,} left"))
    if not windows:
        raise ResponseError("Copilot reports no limited quotas for this account.")
    return {"plan": copilot_plan(data), "source": source, "windows": windows}


# ----------------------------------------------------------------- API spend
#
# Anthropic and OpenAI don't report how much prepaid API credit is left, only what was
# spent, and only to an Admin API key. Needle adds up this calendar month's spend (UTC)
# and, when a monthly budget is set, shows it as a gauge that empties as you spend.

def month_bounds(now=None):
    """Start of this UTC month and start of the next one, as epoch seconds."""
    now = datetime.fromtimestamp(time.time() if now is None else now, timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    return start.timestamp(), end.timestamp()


def spend_result(spent, cfg):
    spent = round(spent, 2)
    budget = cfg.get("monthly_budget")
    if isinstance(budget, bool) or not isinstance(budget, (int, float)) or budget <= 0:
        return {"balance": {"label": "Spent this month", "remaining": None, "total": None, "spent": spent}}
    start, end = month_bounds()
    return {"windows": [window("Monthly budget", 100 * spent / budget, end, end - start,
                               f"${spent:,.2f} of ${budget:,.2f}")]}


def paged(url, headers, cursor_param="page"):
    """Every page of a cost report that pages with has_more and next_page."""
    pages, page = [], None
    for _ in range(20):
        sep = "&" if "?" in url else "?"
        body = http_get(f"{url}{sep}{cursor_param}={page}" if page else url, headers)
        pages.append(body)
        page = body.get("next_page")
        if not body.get("has_more") or not page:
            break
    return pages


def fetch_anthropic_api(cfg):
    key = os.environ.get("ANTHROPIC_ADMIN_KEY") or cfg.get("api_key")
    if not key:
        raise MissingKey("Add an Anthropic Admin API key in Settings.")
    if not key.startswith("sk-ant-admin"):
        raise ProviderError("This needs an Admin API key (it starts with sk-ant-admin). Regular keys can't read spending.")
    start, _ = month_bounds()
    since = datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        pages = paged(f"https://api.anthropic.com/v1/organizations/cost_report?starting_at={since}&bucket_width=1d&limit=31",
                      {"x-api-key": key, "anthropic-version": "2023-06-01", "User-Agent": f"needle/{VERSION}"})
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise ResponseError("Anthropic rejected this Admin API key. Check it in Settings.") from None
        raise
    cents = 0.0
    for body in pages:
        for bucket in body.get("data") or []:
            for row in bucket.get("results") or []:
                if str(row.get("currency", "USD")).upper() == "USD":
                    cents += float(row.get("amount") or 0)  # a decimal string in cents
    return spend_result(cents / 100, cfg)


def fetch_openai_api(cfg):
    key = os.environ.get("OPENAI_ADMIN_KEY") or cfg.get("api_key")
    if not key:
        raise MissingKey("Add an OpenAI Admin API key in Settings.")
    start, _ = month_bounds()
    try:
        pages = paged(f"https://api.openai.com/v1/organization/costs?start_time={int(start)}&bucket_width=1d&limit=31",
                      {"Authorization": f"Bearer {key}", "User-Agent": f"needle/{VERSION}"})
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise ResponseError("OpenAI rejected this key. Spending needs an Admin API key.") from None
        raise
    dollars = 0.0
    for body in pages:
        for bucket in body.get("data") or []:
            for row in bucket.get("results") or []:
                amount = row.get("amount") or {}
                if str(amount.get("currency", "usd")).lower() == "usd":
                    dollars += float(amount.get("value") or 0)
    return spend_result(dollars, cfg)


# ----------------------------------------------------------------- local AI
#
# Counts tokens run on local models instead of a limit that runs down. Sources are
# read-only: Ollama's own server log (the systemd journal on Linux, server.log on Mac
# and Windows) and OpenCode's message store for local providers. A running tally lives
# in local.json next to the cache, with a bookmark per source so each fetch only adds
# what is new. Callers hold cache_lock, so two fetches never count the same line.

LOCAL_MILESTONES = (100_000, 1_000_000, 10_000_000, 100_000_000)
LOCAL_PRICE = {"input": 1.00, "output": 5.00}  # USD per million tokens, about a small hosted model
LOCAL_PROVIDER_IDS = {"ollama", "lmstudio", "llamacpp", "llama.cpp", "llama-cpp", "vllm"}
JOURNAL_TIMEOUT = 100       # the first read scans the whole journal; later reads resume from a cursor
OPENCODE_SETTLE_MS = 3600 * 1000  # an unfinished message newer than this is read again next time

PROMPT_EVAL = re.compile(r"prompt eval time =\s*[\d.]+ ms /\s*(\d+) tokens")
GEN_EVAL = re.compile(r"(?<!prompt )\beval time =\s*[\d.]+ ms /\s*(\d+) tokens")
MODEL_LINE = re.compile(r'template selection"? model=(\S+)')
LOG_TIME = re.compile(r"time=(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)?)")
GIN_TIME = re.compile(r"\[GIN\] (\d{4})/(\d\d)/(\d\d) - (\d\d):(\d\d):(\d\d)")


def local_path():
    return CACHE_PATH.with_name("local.json")


def local_day(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def short_model(name):
    for prefix in ("registry.ollama.ai/library/", "registry.ollama.ai/"):
        if name.startswith(prefix):
            return name[len(prefix):]
    return name


def tally_add(store, ts, model, tokens_in, tokens_out):
    if not (tokens_in or tokens_out):
        return
    day = store.setdefault("days", {}).setdefault(local_day(ts), {})
    row = day.setdefault(model or "unknown", {"in": 0, "out": 0})
    row["in"] += int(tokens_in or 0)
    row["out"] += int(tokens_out or 0)


def parse_ollama_lines(lines, store, state, stamp):
    """Add token counts from Ollama log lines. `stamp(line)` returns the line's time or None.

    The model comes from the last "template selection" line before a request, which is
    exact with one model loaded at a time and close enough otherwise. It is kept in
    `state` so a request read in a later fetch still knows its model.
    """
    for line in lines:
        ts = stamp(line)
        if ts is not None:
            state["last_ts"] = ts
        ts = state.get("last_ts") or time.time()
        m = MODEL_LINE.search(line)
        if m:
            state["model"] = short_model(m.group(1))
            continue
        m = PROMPT_EVAL.search(line)
        if m:
            tally_add(store, ts, state.get("model"), int(m.group(1)), 0)
        else:
            m = GEN_EVAL.search(line)
            if not m:
                continue
            tally_add(store, ts, state.get("model"), 0, int(m.group(1)))
        sources = store.setdefault("sources", {})
        if not sources.get("ollama_since"):
            sources["ollama_since"] = ts


def journal_stamp(line):
    try:
        return datetime.fromisoformat(line.split(" ", 1)[0]).timestamp()
    except ValueError:
        return None


def read_ollama_journal(store):
    """Read new Ollama lines from the systemd journal. Returns False when there is no journal."""
    state = store.setdefault("sources", {}).setdefault("journal", {})
    cmd = ["journalctl", "-u", "ollama", "-o", "short-iso", "--no-pager", "--show-cursor",
           "-g", "eval time =|template selection"]
    if state.get("cursor"):
        cmd.append(f"--after-cursor={state['cursor']}")
    elif state.get("scanned_at"):
        # An earlier scan found nothing to count; don't scan the whole journal again.
        cmd.append(f"--since=@{int(state['scanned_at'])}")
    started = time.time()
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                             timeout=JOURNAL_TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as err:
        log(f"local: journalctl: {err!r}")
        return bool(state.get("cursor"))
    if out.returncode not in (0, 1):  # 1 just means nothing matched
        log(f"local: journalctl exited {out.returncode}: {out.stderr.strip()}")
        return bool(state.get("cursor"))
    lines = []
    for line in out.stdout.splitlines():
        if line.startswith("-- cursor: "):
            state["cursor"] = line[len("-- cursor: "):].strip()
        elif not line.startswith("-- "):
            lines.append(line)
    if not state.get("cursor"):
        state["scanned_at"] = started
    parse_ollama_lines(lines, store, state, journal_stamp)
    return bool(state.get("cursor"))


def ollama_log_paths(platform=None, environ=None, home=None):
    """Where Ollama may write its log: the desktop app's server.log, and on the Mac also
    the log of the Homebrew service (`brew services start ollama`)."""
    platform = platform or sys.platform
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    if platform == "win32":
        return [Path(environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / "Ollama" / "server.log"]
    paths = [home / ".ollama" / "logs" / "server.log"]
    if platform == "darwin":
        prefixes = [environ.get("HOMEBREW_PREFIX"), "/opt/homebrew", "/usr/local"]
        for prefix in dict.fromkeys(filter(None, prefixes)):
            paths.append(Path(prefix) / "var" / "log" / "ollama.log")
    return paths


def file_stamp(line):
    m = LOG_TIME.search(line)
    if m:
        try:
            return datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    m = GIN_TIME.search(line)
    if m:
        return datetime(*map(int, m.groups())).timestamp()
    return None


def read_ollama_log(store, path):
    """Read what Ollama appended to a log since last time. A shrunk or replaced file
    (rotation) is read again from the start. Each log keeps its own bookmark."""
    sources = store.setdefault("sources", {})
    logs = sources.setdefault("ollama_logs", {})
    old = sources.pop("ollama_log", None)  # 1.7.0 kept a single bookmark
    if isinstance(old, dict) and old.get("path"):
        logs.setdefault(old["path"], old)
    state = logs.setdefault(str(path), {})
    try:
        with open(path, "rb") as handle:
            head = handle.read(64).hex()
            offset = state.get("offset", 0)
            size = os.fstat(handle.fileno()).st_size
            old_head = state.get("head", "")
            if state.get("path") != str(path) or size < offset or not head.startswith(old_head):
                offset = 0
            handle.seek(offset)
            chunk = handle.read()
    except OSError as err:
        log(f"local: {path}: {err!r}")
        return False
    end = chunk.rfind(b"\n") + 1  # leave a half-written last line for next time
    text = chunk[:end].decode("utf-8", "replace")
    parse_ollama_lines(text.splitlines(), store, state, file_stamp)
    state.update({"path": str(path), "offset": offset + end, "head": head})
    return True


def opencode_dir(environ=None, home=None):
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    return Path(environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "opencode"


def opencode_rows(root, since_ms):
    """Yield (id, created_ms, message) for OpenCode messages created at or after since_ms."""
    db = root / "opencode.db"
    if db.exists():
        import sqlite3
        uri = db.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=2)
        try:
            rows = conn.execute(
                "SELECT id, time_created, data FROM message WHERE time_created >= ? ORDER BY time_created, id",
                (since_ms,),
            ).fetchall()
        finally:
            conn.close()
        for mid, created, data in rows:
            try:
                yield mid, int(created), json.loads(data)
            except (TypeError, ValueError):
                continue
        return
    found = []
    for path in (root / "storage" / "message").glob("*/*.json"):
        msg = load_json(path, None)
        if not isinstance(msg, dict):
            continue
        created = (msg.get("time") or {}).get("created") or 0
        if created >= since_ms:
            found.append((msg.get("id") or path.stem, int(created), msg))
    found.sort(key=lambda row: (row[1], row[0]))
    yield from found


def read_opencode(store, root, now_ms=None):
    """Add tokens from OpenCode messages that went to a local provider.

    Messages to Ollama after its log started recording token counts are skipped: the
    log already counted them.
    """
    state = store.setdefault("sources", {}).setdefault("opencode", {})
    since = state.get("last_created", 0)
    seen = set(state.get("ids_at_last", []))
    now_ms = now_ms if now_ms is not None else time.time() * 1000
    ollama_since = store["sources"].get("ollama_since")
    try:
        rows = list(opencode_rows(root, since))
    except Exception as err:  # noqa: BLE001 - a locked or odd database just means "not now"
        log(f"local: opencode: {err!r}")
        return False
    if not rows and not (root / "opencode.db").exists() and not (root / "storage" / "message").is_dir():
        return False
    for mid, created, msg in rows:
        if created == since and mid in seen:
            continue
        local = msg.get("role") == "assistant" and str(msg.get("providerID", "")).lower() in LOCAL_PROVIDER_IDS
        if local and not (msg.get("time") or {}).get("completed") and now_ms - created < OPENCODE_SETTLE_MS:
            break  # still streaming; its token counts are not final yet
        if created != since:
            since, seen = created, set()
        seen.add(mid)
        if not local:
            continue
        if msg.get("providerID") == "ollama" and ollama_since and created / 1000 >= ollama_since:
            continue
        tokens = msg.get("tokens") or {}
        tally_add(store, created / 1000, msg.get("modelID"),
                  tokens.get("input", 0) or 0, (tokens.get("output", 0) or 0) + (tokens.get("reasoning", 0) or 0))
    state["last_created"], state["ids_at_last"] = since, sorted(seen)
    return True


def local_price(cfg):
    price = dict(LOCAL_PRICE)
    custom = cfg.get("price_per_million") if isinstance(cfg, dict) else None
    if isinstance(custom, dict):
        for kind in price:
            value = custom.get(kind)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
                price[kind] = float(value)
    return price


def local_summary(store, cfg, now=None):
    now = now if now is not None else time.time()
    today = local_day(now)
    week = {local_day(now - d * 86400) for d in range(7)}
    totals = {"today": 0, "week": 0, "all_time": 0}
    tokens_in = tokens_out = 0
    models = {}
    for day, rows in store.get("days", {}).items():
        for model, row in rows.items():
            n = row.get("in", 0) + row.get("out", 0)
            tokens_in += row.get("in", 0)
            tokens_out += row.get("out", 0)
            totals["all_time"] += n
            totals["week"] += n if day in week else 0
            totals["today"] += n if day == today else 0
            models[model] = models.get(model, 0) + n
    price = local_price(cfg)
    top = sorted(models.items(), key=lambda item: (-item[1], item[0]))[:3]
    return {
        **totals,
        "input": tokens_in,
        "output": tokens_out,
        "top_models": [{"model": m, "tokens": n} for m, n in top],
        "est_cost": round(tokens_in / 1e6 * price["input"] + tokens_out / 1e6 * price["output"], 2),
        "price": price,
    }


def check_milestones(store, all_time, now):
    """Return the newest milestone crossed since last time, or None. Each fires once.
    On the very first count, milestones already passed are recorded without firing."""
    first = "milestones" not in store
    reached = store.setdefault("milestones", [])
    new = [m for m in LOCAL_MILESTONES if all_time >= m and m not in reached]
    reached.extend(new)
    if first or not new:
        return None
    return {"value": max(new), "at": now}


def fetch_local(cfg):
    store = load_json(local_path(), {})
    if not isinstance(store, dict):
        store = {}
    found = []
    log_paths = [Path(cfg["ollama_log"]).expanduser()] if cfg.get("ollama_log") else ollama_log_paths()
    if sys.platform.startswith("linux") and read_ollama_journal(store):
        found.append("ollama")
    elif any([read_ollama_log(store, path) for path in log_paths if path.exists()]):
        found.append("ollama")
    if read_opencode(store, Path(cfg.get("opencode_dir") or opencode_dir()).expanduser()):
        found.append("opencode")
    now = time.time()
    tally = local_summary(store, cfg, now)
    tally["sources"] = found
    milestone = check_milestones(store, tally["all_time"], now)
    write_json(local_path(), store)
    result = {"tally": tally}
    if milestone:
        result["milestone"] = milestone
    return result


PROVIDERS = [
    ("claude", "Claude", fetch_claude),
    ("codex", "ChatGPT / Codex", fetch_codex),
    ("zai", "z.ai", fetch_zai),
    ("openrouter", "OpenRouter", fetch_openrouter),
    ("gemini", "Gemini", fetch_gemini),
    ("copilot", "GitHub Copilot", fetch_copilot),
    ("anthropic_api", "Anthropic API", fetch_anthropic_api),
    ("openai_api", "OpenAI API", fetch_openai_api),
    ("local", "Local AI", fetch_local),
]
SIGN_IN_PROVIDERS = {"claude", "codex", "gemini", "copilot", "local"}  # need no key from the config file
PROVIDER_IDS = {provider[0] for provider in PROVIDERS}
KEY_PROVIDERS = {"zai", "openrouter", "anthropic_api", "openai_api"}
BUDGET_PROVIDERS = {"anthropic_api", "openai_api"}
# The compact display's letter for each service. Extra accounts add a number: C2, C3.
TAGS = {"claude": "C", "codex": "O", "zai": "Z", "gemini": "G", "copilot": "P",
        "anthropic_api": "C$", "openai_api": "O$"}
# Services that can read more than one sign-in, and the account setting that says where.
ACCOUNT_FIELDS = {"claude": "dir", "codex": "dir", "gemini": "dir", "copilot": "github_user"}
DEFAULT_ON = {"local"}  # reads local files only, so it needs no setup
TRAY_HOVER_PERCENTAGE_MODES = {"hourly", "weekly", "both"}
MAC_MENU_BAR_WINDOWS = {"tightest", "5-hour", "weekly", "both", "alternate", "icon"}
WINDOWS_THEME_MODES = {"light", "system", "dark", "night", "custom"}
WINDOWS_THEME_COLOR_ROLES = {
    "background",
    "surface",
    "text",
    "muted",
    "border",
    "accent",
    "hover",
    "track",
    "success",
    "warning",
    "critical",
    "claude",
    "codex",
    "zai",
    "openrouter",
}
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def account_slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "account"


def account_config(service, section, account):
    """Settings for one extra account: the service's own settings, pointed at that
    account's sign-in folder (or GitHub user) instead of the default one."""
    cfg = {k: v for k, v in section.items() if k not in ("accounts", "account_name")}
    where = str(account[ACCOUNT_FIELDS[service]])
    folder = Path(where).expanduser()
    if service == "claude":
        cfg.update(config_dir=where, credentials_path=str(folder / ".credentials.json"))
    elif service == "codex":
        cfg.update(credential_source="codex", auth_path=str(folder / "auth.json"))
        cfg.pop("opencode_auth_path", None)
    elif service == "gemini":
        cfg.update(home=where, credentials_path=str(folder / "oauth_creds.json"))
    elif service == "copilot":
        cfg.update(credential_source="gh", github_user=where)
    return cfg


def expand_providers(cfg):
    """One (id, name, service, fetch, settings, tag) entry for every account to read.

    A service's own section is its first account. Extra accounts listed under
    "accounts" get ids like claude:work, a name like "Claude · Work" and a tag like C2.
    """
    out = []
    for pid, name, fetch in PROVIDERS:
        pcfg = cfg.get(pid, {} if pid in DEFAULT_ON else None)
        if not isinstance(pcfg, dict) or not pcfg.get("enabled", True):
            continue
        own = pcfg.get("account_name")
        out.append((pid, f"{name} · {own}" if own else name, pid, fetch, pcfg, TAGS.get(pid)))
        accounts = pcfg.get("accounts") if pid in ACCOUNT_FIELDS else None
        if not isinstance(accounts, list):
            continue
        used, number = {pid}, 1
        for account in accounts:
            if not isinstance(account, dict) or not account.get(ACCOUNT_FIELDS[pid]) \
                    or account.get("enabled") is False:
                continue
            number += 1
            label = str(account.get("name") or f"Account {number}")
            aid = base = f"{pid}:{account_slug(label)}"
            while aid in used:
                aid = f"{base}-{len(used)}"
            used.add(aid)
            acfg = account_config(pid, pcfg, account)
            acfg["account_slug"] = aid.replace(":", "-")
            out.append((aid, f"{name} · {label}", pid, fetch, acfg, f"{TAGS[pid]}{number}"))
    return out


def load_config_for_update():
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as err:
            raise ValueError("The settings file could not be read; fix it before changing settings.") from err
    else:
        cfg = {}
    if not isinstance(cfg, dict):
        raise ValueError("The settings file does not contain a JSON object.")
    return cfg


def configure_service(provider, enabled=None, api_key=None, clear_key=False):
    """Update one service without making front ends rewrite the config file."""
    if provider not in PROVIDER_IDS:
        raise ValueError(f"Unknown service: {provider}")
    if api_key is not None and provider not in KEY_PROVIDERS:
        raise ValueError(f"{provider} does not use an API key")
    cfg = load_config_for_update()
    section = cfg.get(provider)
    if not isinstance(section, dict):
        section = {}
        cfg[provider] = section
    if enabled is not None:
        section["enabled"] = bool(enabled)
        if not enabled:
            # Removing and later adding a service should bring it back to the tray.
            windows = cfg.get("windows")
            if isinstance(windows, dict) and isinstance(windows.get("hidden_services"), list):
                windows["hidden_services"] = [s for s in windows["hidden_services"] if s != provider]
    if api_key is not None:
        section["api_key"] = api_key
        section["enabled"] = True
    if clear_key:
        section.pop("api_key", None)
    write_json(CONFIG_PATH, cfg)


def configure_account(service, name, where=None):
    """Add (where given) or remove (where None) an extra account of a sign-in service."""
    if service not in ACCOUNT_FIELDS:
        raise ValueError(f"{service} doesn't support extra accounts. Use one of: {', '.join(sorted(ACCOUNT_FIELDS))}.")
    name = str(name).strip()
    if not name:
        raise ValueError("The account needs a name.")
    cfg = load_config_for_update()
    section = cfg.get(service)
    if not isinstance(section, dict):
        section = {"enabled": True}
        cfg[service] = section
    accounts = [a for a in section.get("accounts") or [] if isinstance(a, dict)]
    same = [a for a in accounts if account_slug(a.get("name", "")) == account_slug(name)]
    if where is None:
        if not same:
            raise ValueError(f"No {service} account named {name}.")
        accounts = [a for a in accounts if a not in same]
    else:
        field = ACCOUNT_FIELDS[service]
        if field == "dir" and not Path(where).expanduser().is_dir():
            raise ValueError(f"{where} is not a folder.")
        entry = {"name": name, field: where}
        accounts = [entry if a in same else a for a in accounts] if same else accounts + [entry]
    if accounts:
        section["accounts"] = accounts
    else:
        section.pop("accounts", None)
    write_json(CONFIG_PATH, cfg)


def configure_budget(service, amount):
    """Monthly budget in USD for an API spend service; 0 or off removes it."""
    if service not in BUDGET_PROVIDERS:
        raise ValueError(f"Budgets apply to {' and '.join(sorted(BUDGET_PROVIDERS))}.")
    try:
        value = 0.0 if str(amount).lower() == "off" else float(str(amount).lstrip("$").replace(",", ""))
    except ValueError:
        raise ValueError("The budget must be an amount in dollars, like 50, or off.") from None
    if value < 0:
        raise ValueError("The budget can't be negative.")
    cfg = load_config_for_update()
    section = cfg.get(service)
    if not isinstance(section, dict):
        section = {}
        cfg[service] = section
    if value:
        section["monthly_budget"] = value
    else:
        section.pop("monthly_budget", None)
    write_json(CONFIG_PATH, cfg)


def configure_tray_visibility(service, hidden):
    """Hide a service and its accounts without changing the fetcher's settings."""
    if service not in PROVIDER_IDS:
        raise ValueError(f"Unknown service: {service}")
    cfg = load_config_for_update()
    if not isinstance(cfg.get("windows"), dict):
        cfg["windows"] = {}
    windows = cfg["windows"]
    ids = windows.get("hidden_services", [])
    if not isinstance(ids, list):
        raise ValueError("windows.hidden_services must be a list.")
    if hidden and service not in ids:
        ids.append(service)
    windows["hidden_services"] = ids if hidden else [s for s in ids if s != service]
    write_json(CONFIG_PATH, cfg)


def configure_tray_hover_percentage_mode(mode):
    if mode not in TRAY_HOVER_PERCENTAGE_MODES:
        raise ValueError(f"Unknown tray hover percentage mode: {mode}")
    cfg = load_config_for_update()
    section = cfg.get("windows")
    if not isinstance(section, dict):
        section = {}
        cfg["windows"] = section
    section["tray_hover_percentage_mode"] = mode
    write_json(CONFIG_PATH, cfg)


def configure_notify(value):
    """Turn the low-limit and back-again notifications on or off (Mac and Windows)."""
    if value not in ("on", "off"):
        raise ValueError("--set-notify takes on or off.")
    cfg = load_config_for_update()
    cfg["notify"] = value == "on"
    write_json(CONFIG_PATH, cfg)


def configure_routing_hints(value):
    """Turn the burn-rate routing hints on or off (default on)."""
    if value not in ("on", "off"):
        raise ValueError("--set-routing-hints takes on or off.")
    cfg = load_config_for_update()
    cfg["routing_hints"] = value == "on"
    write_json(CONFIG_PATH, cfg)


def configure_mac_menu_bar_window(mode):
    """Which limit the Mac menu bar shows for each service."""
    if mode not in MAC_MENU_BAR_WINDOWS:
        raise ValueError(f"Unknown menu bar window: {mode}")
    cfg = load_config_for_update()
    section = cfg.get("mac")
    if not isinstance(section, dict):
        section = {}
        cfg["mac"] = section
    section["menu_bar_window"] = mode
    write_json(CONFIG_PATH, cfg)


def configure_windows_theme(mode):
    if mode not in WINDOWS_THEME_MODES:
        raise ValueError(f"Unknown Windows theme: {mode}")
    cfg = load_config_for_update()
    section = cfg.get("windows")
    if not isinstance(section, dict):
        section = {}
        cfg["windows"] = section
    section["theme"] = mode
    write_json(CONFIG_PATH, cfg)


def configure_windows_custom_theme(palette):
    if not isinstance(palette, dict):
        raise ValueError("The custom theme must be a JSON object.")
    roles = set(palette)
    missing = sorted(WINDOWS_THEME_COLOR_ROLES - roles)
    unknown = sorted(roles - WINDOWS_THEME_COLOR_ROLES)
    if missing:
        raise ValueError(f"The custom theme is missing colors: {', '.join(missing)}")
    if unknown:
        raise ValueError(f"The custom theme has unknown colors: {', '.join(unknown)}")
    invalid = sorted(
        role for role, color in palette.items()
        if not isinstance(color, str) or not HEX_COLOR.fullmatch(color)
    )
    if invalid:
        raise ValueError(f"The custom theme has invalid colors: {', '.join(invalid)}")
    cfg = load_config_for_update()
    section = cfg.get("windows")
    if not isinstance(section, dict):
        section = {}
        cfg["windows"] = section
    section["custom_theme"] = {role: palette[role].lower() for role in sorted(palette)}
    section["theme"] = "custom"
    write_json(CONFIG_PATH, cfg)


def run_config_command(argv):
    """Handle service mutations. Return None when argv is a normal fetch command."""
    usage = {"--add-account": (3, "--add-account SERVICE NAME FOLDER-or-GITHUB-USER"),
             "--remove-account": (2, "--remove-account SERVICE NAME"),
             "--set-budget": (2, "--set-budget SERVICE DOLLARS-or-off")}
    for flag, (count, text) in usage.items():
        if flag in argv:
            args = argv[argv.index(flag) + 1:][:count]
            if len(args) != count:
                print(f"Usage: needle {text}", file=sys.stderr)
                return 2
            try:
                if flag == "--add-account":
                    configure_account(*args)
                elif flag == "--remove-account":
                    configure_account(*args, where=None)
                else:
                    configure_budget(*args)
            except (OSError, ValueError) as err:
                print(str(err), file=sys.stderr)
                return 2
            return 0
    commands = {
        "--enable-service": "enable",
        "--disable-service": "disable",
        "--set-service-key": "set-key",
        "--clear-service-key": "clear-key",
        "--hide-tray-service": "hide-tray",
        "--show-tray-service": "show-tray",
        "--set-tray-hover-percentage-mode": "tray-hover-percentage-mode",
        "--set-windows-theme": "windows-theme",
        "--set-windows-custom-theme": "windows-custom-theme",
        "--set-notify": "notify",
        "--set-routing-hints": "routing-hints",
        "--set-mac-menu-bar-window": "mac-menu-bar-window",
    }
    selected = [(flag, action) for flag, action in commands.items() if flag in argv]
    if not selected:
        return None
    if len(selected) != 1:
        print("Choose one service configuration action at a time.", file=sys.stderr)
        return 2
    flag, action = selected[0]
    value = None
    if action != "windows-custom-theme":
        try:
            index = argv.index(flag)
            value = argv[index + 1]
        except IndexError:
            argument = "a mode" if action in {"tray-hover-percentage-mode", "windows-theme", "mac-menu-bar-window"} \
                else "on or off" if action == "notify" else "a service id"
            print(f"{flag} requires {argument}.", file=sys.stderr)
            return 2
    try:
        if action == "enable":
            configure_service(value, enabled=True)
        elif action == "disable":
            configure_service(value, enabled=False)
        elif action == "clear-key":
            configure_service(value, clear_key=True)
        elif action in ("hide-tray", "show-tray"):
            configure_tray_visibility(value, hidden=action == "hide-tray")
        elif action == "tray-hover-percentage-mode":
            configure_tray_hover_percentage_mode(value)
        elif action == "windows-theme":
            configure_windows_theme(value)
        elif action == "notify":
            configure_notify(value)
        elif action == "routing-hints":
            configure_routing_hints(value)
        elif action == "mac-menu-bar-window":
            configure_mac_menu_bar_window(value)
        elif action == "windows-custom-theme":
            try:
                palette = json.loads(sys.stdin.read())
            except ValueError as err:
                raise ValueError("The custom theme is not valid JSON.") from err
            configure_windows_custom_theme(palette)
        else:
            key = sys.stdin.read().strip()
            if not key:
                raise ValueError("No API key was provided.")
            configure_service(value, api_key=key)
    except (OSError, ValueError) as err:
        print(str(err), file=sys.stderr)
        return 2
    return 0


# ----------------------------------------------------------------- updates

RELEASES_URL = "https://api.github.com/repos/KGthePM/Needle/releases/latest"
UPDATE_EVERY = 86400


def version_tuple(text):
    try:
        return tuple(int(part) for part in str(text).lstrip("vV").split("."))
    except ValueError:
        return ()


def latest_release():
    data = http_get(RELEASES_URL, {"User-Agent": f"needle/{VERSION}"})
    # One-line summary: the first line of the notes that isn't a heading.
    lines = [l.strip() for l in (data.get("body") or "").splitlines()]
    notes = next((l.lstrip("*- ").strip() for l in lines if l and not l.startswith("#")), "")
    return {
        "latest": str(data.get("tag_name", "")).lstrip("vV"),
        "url": data.get("html_url"),
        "notes": notes,
        "zipball": data.get("zipball_url"),
    }


def check_update(cfg, cache, cached_only=False, now=False):
    """Last known release, refreshed at most once a day. Failures are quiet: try again tomorrow.

    `now` is someone pressing Check for updates, so it ignores the daily limit and the
    check_updates setting, which only turns off the automatic check.
    """
    info = cache.get("update_check") or {}
    due = cfg.get("check_updates", True) and time.time() - info.get("checked_at", 0) > UPDATE_EVERY
    if not cached_only and (now or due):
        info = {"checked_at": time.time()}
        try:
            info.update(latest_release())
        except Exception as err:  # noqa: BLE001 - no release yet, offline, rate-limited
            log(f"update check: {err!r}")
    return info


def update_available(info):
    if version_tuple(info.get("latest")) > version_tuple(VERSION):
        return {k: info.get(k) for k in ("latest", "url", "notes")}
    return None


def self_update():
    import shutil
    import tempfile
    import zipfile

    try:
        release = latest_release()
    except Exception as err:  # noqa: BLE001
        print(f"Couldn't check for updates: {friendly(err, 'github')}")
        return 1
    if not update_available(release):
        print(f"Needle {VERSION} is up to date.")
        return 0
    print(f"Updating Needle {VERSION} to {release['latest']}...")
    tmp = Path(tempfile.mkdtemp(prefix="needle-update-"))
    try:
        archive = tmp / "needle.zip"
        req = urllib.request.Request(release["zipball"], headers={"User-Agent": f"needle/{VERSION}"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            archive.write_bytes(resp.read())
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        root = next(p for p in tmp.iterdir() if p.is_dir())
        if sys.platform == "win32":
            cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                   "-File", str(root / "windows" / "install-windows.ps1"), "-Update"]
        elif sys.platform == "darwin":
            cmd = ["bash", str(root / "mac" / "install-mac.sh"), "--update"]
        else:
            cmd = ["bash", str(root / "install.sh"), "--update"]
        code = subprocess.run(cmd).returncode
    except Exception as err:  # noqa: BLE001
        print(f"Update failed: {friendly(err, 'github')}")
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if code == 0:
        try:
            with cache_lock():
                cache = load_json(CACHE_PATH, {})
                cache.pop("update_check", None)
                write_cache(cache)
        except (OSError, TimeoutError):
            pass  # the stale check only says the installed version is current
        print(f"Needle is now {release['latest']}.")
    return code


# ----------------------------------------------------------------- pace

PACE_MARGIN = 0.10          # how far usage may drift from the clock before it counts as fast or slow
PROJECT_AFTER = 0.05        # share of a window that must have passed before projecting a run-out time


def annotate_pace(w, measured_at):
    """Add pace ("fast", "even" or "slow") and, when it is fast, runs_out_at to one window.

    Both are worked out at the moment the usage was read, not now, so cached numbers
    keep the same answer. runs_out_at assumes the rest of the window goes at the
    window's average rate so far, and is only set when that runs out before the reset.
    """
    w.pop("pace", None)
    w.pop("runs_out_at", None)
    length, reset, used = w.get("window_seconds"), w.get("resets_at"), w.get("used")
    if not (length and reset and measured_at) or used is None:
        return
    time_left = max(0.0, min(1.0, (reset - measured_at) / length))
    left = (100 - used) / 100
    if left < time_left - PACE_MARGIN:
        w["pace"] = "fast"
    elif left > time_left + PACE_MARGIN:
        w["pace"] = "slow"
    else:
        w["pace"] = "even"
        return
    elapsed = length - (reset - measured_at)
    if w["pace"] == "fast" and 0 < used < 100 and elapsed >= PROJECT_AFTER * length:
        runs_out = measured_at + (100 - used) * elapsed / used
        if runs_out < reset:
            w["runs_out_at"] = round(runs_out)


# ----------------------------------------------------------------- routing hint

def routing_hint(providers):
    """One quiet sentence about where heavy work should go, or None.

    Only when some provider is fast (outpacing its clock): name the alternative
    with room for the longest stretch, and never a provider that is itself fast.
    With no alternative, say when the tightest window frees up. Room-until uses
    each window's flat average rate so far, the same assumption runs_out_at pins.
    """
    with_windows = [p for p in providers if p.get("windows")]
    fast = [p for p in with_windows
            if any(w.get("pace") == "fast" for w in p["windows"])]
    if not fast or any(p.get("error") and not p.get("windows") for p in providers):
        return None
    tightest = min((w for p in fast for w in p["windows"] if w.get("runs_out_at")),
                   key=lambda w: w["runs_out_at"], default=None)
    if tightest is None:
        return None
    roomiest = None
    for p in with_windows:
        if p in fast:
            continue
        until = None
        for w in p["windows"]:
            if not w.get("resets_at"):
                continue
            w_until = w.get("runs_out_at") or w["resets_at"]
            until = w_until if until is None else min(until, w_until)
        if until is not None and (roomiest is None or until > roomiest[1]):
            roomiest = (p["name"], until)
    if roomiest:
        return {"type": "route", "from": tightest_provider_name(fast, tightest), "to": roomiest[0],
                "until": roomiest[1]}
    if len(with_windows) > 1:
        return None  # several services are all burning fast; no honest alternative to name
    return {"type": "frees", "from": tightest_provider_name(fast, tightest), "until": tightest["runs_out_at"]}


def tightest_provider_name(fast, tightest):
    for p in fast:
        if tightest in p["windows"]:
            return p["name"]
    return ""


# ----------------------------------------------------------------- main

def next_refresh_at(provider, force=False):
    """When a refresh (forced or not) will next call this provider's API instead of reusing it.

    Cooldown counts from the last attempt, successful or not, so a 429 is never retried
    right away. Errors with no data (e.g. a missing key) only wait the hard floor.
    """
    pid = provider.get("service") or provider["id"]
    last_try = max(provider.get("fetched_at", 0), provider.get("attempted_at", 0))
    floor = HARD_FLOOR.get(pid, 0) if (force or not provider.get("ok")) else COOLDOWN.get(pid, 60)
    return last_try + floor


def snapshot(cfg, cache, cached_only=False, force=False):
    previous = {p["id"]: p for p in cache.get("providers", [])}
    now = time.time()
    out = []
    announced_milestones = set()
    meta = {}
    for pid, name, service, fetch, pcfg, tag in expand_providers(cfg):
        meta[pid] = {"name": name, "service": service, **({"tag": tag} if tag else {})}
        prev = previous.get(pid)
        if cached_only:
            out.append(prev or {"id": pid, "name": name, "ok": False, "error": "No data yet. Press Refresh."})
            continue

        if prev and now < next_refresh_at(prev, force):
            out.append(prev)
            continue
        try:
            result = {"id": pid, "name": name, "ok": True, "fetched_at": now, **fetch(pcfg)}
            if result.get("milestone"):
                announced_milestones.add(pid)
        except Exception as err:  # noqa: BLE001 - every failure becomes a readable message
            log(f"{pid}: {err!r}")
            msg = friendly(err, pid)
            if prev and (prev.get("windows") or prev.get("balance") or prev.get("tally")):
                result = {**prev, "ok": True, "stale": True, "error": msg}
                # Only this account's own usage is evidence of a previous connection.
                result.pop("needs_signin", None)
                if isinstance(err, (SignInNeeded, SignInExpired)):
                    result["needs_signin"] = True
            else:
                result = {"id": pid, "name": name, "ok": False, "error": msg}
                if isinstance(err, MissingKey):
                    result["needs_key"] = True
            # A request that never connected (no network yet after waking, DNS down)
            # didn't reach the provider, so it doesn't start the cooldown either.
            reached = not isinstance(err, urllib.error.URLError) or isinstance(err, urllib.error.HTTPError)
            if reached and (isinstance(err, ResponseError) or not isinstance(err, ProviderError)):
                result["attempted_at"] = now
        out.append(result)
    for provider in out:
        provider.update(meta.get(provider["id"], {}))  # cached entries may predate a rename
        # A service belongs in the usage view once it has produced usable data.
        # Cached data keeps it connected during temporary refresh failures.
        provider["connected"] = bool(provider.get("windows") or provider.get("balance")
                                     or (provider.get("tally") or {}).get("all_time"))
        if not provider["connected"]:
            # Older caches also marked first-time setup failures as lost sign-ins.
            provider.pop("needs_signin", None)
        # Front ends show these so people know whether Refresh would change anything yet.
        provider["refresh_at"] = next_refresh_at(provider)
        provider["force_refresh_at"] = next_refresh_at(provider, force=True)
        if provider["id"] not in announced_milestones:
            provider.pop("milestone", None)  # only the fetch that crossed it announces it
        for w in provider.get("windows", []):
            annotate_pace(w, provider.get("fetched_at"))
    out = {"version": VERSION, "updated": now, "providers": out}
    if cfg.get("routing_hints", True):
        hint = routing_hint(out["providers"])
        if hint:
            out["hint"] = hint
    return out


@contextmanager
def cache_lock(timeout=120):
    """Serialize refreshes so every process sees the latest cooldown state."""
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    path = CACHE_PATH.with_suffix(CACHE_PATH.suffix + ".lock")
    handle = open(path, "a+b")  # noqa: SIM115 - held for the context lifetime
    if os.name == "nt":
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
    deadline = time.monotonic() + timeout
    acquired = False
    try:
        while not acquired:
            try:
                handle.seek(0)
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Another Needle refresh is still running.") from None
                time.sleep(0.1)
        yield
    finally:
        if acquired:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def write_cache(data):
    write_json(CACHE_PATH, data)


def human(secs):
    if secs is None:
        return ""
    secs = max(0, int(secs))
    d, h, m = secs // 86400, secs % 86400 // 3600, secs % 3600 // 60
    return f"{d}d {h}h" if d else f"{h}h {m}m" if h else f"{max(m, 1)}m"


def compact(n):
    """1234 -> 1.2K, 133000 -> 133K, 1200000 -> 1.2M."""
    n = int(n or 0)
    for size, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= size:
            value = n / size
            text = f"{value:.1f}" if value < 10 else f"{value:.0f}"
            return text.removesuffix(".0") + suffix
    return str(n)


def print_text(data):
    now = time.time()
    for p in data["providers"]:
        if p["id"] == "local" and not p.get("connected"):
            continue  # shows up once some local usage has been found
        head = p["name"] + (f"  ({p['plan']})" if p.get("plan") else "")
        print(head)
        t = p.get("tally")
        if t:
            print(f"  Today {compact(t['today'])}   Week {compact(t['week'])}   All time {compact(t['all_time'])}")
            if t.get("top_models"):
                print("  Top: " + ", ".join(f"{m['model']} {compact(m['tokens'])}" for m in t["top_models"]))
            print(f"  Worth about ${t['est_cost']:.2f} at API prices (estimate)")
        for w in p.get("windows", []):
            reset = f"resets in {human(w['resets_at'] - now)}" if w.get("resets_at") else ""
            if w.get("runs_out_at"):
                reset += f", runs out in about {human(w['runs_out_at'] - now)} at this pace"
            print(f"  {w['label']:<14}{100 - w['used']:>5.0f}% left   {reset}")
        b = p.get("balance")
        if b:
            if b.get("remaining") is None:
                print(f"  {b['label']:<14} ${b.get('spent', 0):.2f} spent, no limit")
            else:
                print(f"  {b['label']:<14} ${b['remaining']:.2f} left of ${b['total']:.2f}")
        if p.get("error"):
            print(f"  ! {p['error']}")
        print()
    hint = data.get("hint")
    if hint:
        stamp = time.strftime("%a %I:%M %p", time.localtime(hint["until"]))
        if hint["type"] == "route":
            print(f"{hint['to']} has room until {stamp} — heavy jobs there until then\n")
        else:
            print(f"{hint['from']} frees up around {stamp}\n")
    if data.get("update"):
        print(f"Update available: {data['update']['latest']} (run needle --update)")


def main(argv):
    global DEBUG
    if "--version" in argv:
        print(VERSION)
        return 0
    config_result = run_config_command(argv)
    if config_result is not None:
        return config_result
    DEBUG = "--debug" in argv
    if "--update" in argv:
        return self_update()
    cfg, config_error = {}, None
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        except ValueError as e:
            config_error = f"Keys file has a formatting error near line {getattr(e, 'lineno', '?')}."
        except OSError:
            config_error = "Couldn't read the keys file."
    cached_only = "--cached" in argv

    def collect(cache, cache_only=cached_only):
        result = snapshot(cfg, cache, cached_only=cache_only, force="--force" in argv)
        if config_error:
            for provider in result["providers"]:
                if provider.get("service", provider["id"]) not in SIGN_IN_PROVIDERS and not provider.get("windows") \
                        and not provider.get("balance"):
                    provider["error"] = config_error
        result["update_check"] = check_update(cfg, cache, cached_only=cache_only,
                                              now="--check-updates" in argv)
        update = update_available(result["update_check"])
        if update:
            result["update"] = update
        return result

    if cached_only:
        data = collect(load_json(CACHE_PATH, {}))
    else:
        try:
            with cache_lock():
                data = collect(load_json(CACHE_PATH, {}))
                write_cache(data)
        except TimeoutError as err:
            data = collect(load_json(CACHE_PATH, {}), cache_only=True)
            for provider in data["providers"]:
                if not provider.get("error"):
                    provider["error"] = str(err)
    if "--text" in argv:
        print_text(data)
    else:
        print(json.dumps(data))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
