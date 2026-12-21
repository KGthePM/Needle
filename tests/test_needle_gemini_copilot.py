"""Tests for the Gemini and GitHub Copilot providers."""

import importlib.util
import io
import json
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("needle_gc", ROOT / "fetcher" / "needle.py")
needle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(needle)


def http_error(code):
    return urllib.error.HTTPError("https://example.test", code, "error", {}, io.BytesIO(b"{}"))


class GeminiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / ".gemini"
        self.home.mkdir()
        patcher = mock.patch.object(needle, "gemini_home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def write_creds(self, expires_in=3600, **extra):
        creds = {"access_token": "saved-token", "refresh_token": "refresh", "expiry_date": int((time.time() + expires_in) * 1000)}
        creds.update(extra)
        (self.home / "oauth_creds.json").write_text(json.dumps(creds))

    def fake_post(self, quota, loaded=None):
        loaded = loaded or {"currentTier": {"id": "standard-tier", "name": "Gemini Code Assist"},
                            "cloudaicompanionProject": "proj-1"}
        calls = []

        def post(token, method, payload):
            calls.append((token, method, payload))
            return loaded if method == "loadCodeAssist" else quota
        return post, calls

    def test_reads_one_window_per_model(self):
        self.write_creds()
        reset = "2026-12-17T08:00:00Z"
        post, calls = self.fake_post({"buckets": [
            {"modelId": "gemini-2.5-flash", "remainingFraction": 0.9, "resetTime": reset, "tokenType": "REQUESTS"},
            {"modelId": "gemini-2.5-pro", "remainingFraction": 0.25, "remainingAmount": "25", "resetTime": reset},
            {"modelId": "gemini-2.5-pro", "remainingFraction": 0.5, "resetTime": reset},
            {"modelId": "gemini-2.5-flash-lite", "remainingFraction": 1, "resetTime": reset},
            {"modelId": "ignored-no-fraction"},
        ]})
        with mock.patch.object(needle, "gemini_post", side_effect=post):
            result = needle.fetch_gemini({})
        self.assertEqual(result["plan"], "Gemini Code Assist")
        labels = [w["label"] for w in result["windows"]]
        self.assertEqual(labels, ["2.5 Pro", "2.5 Flash", "2.5 Flash Lite"])
        pro = result["windows"][0]
        self.assertEqual(pro["used"], 75.0)  # tightest bucket wins
        self.assertEqual(pro["detail"], "25 of 100 left")
        self.assertEqual(pro["window_seconds"], 86400)
        self.assertEqual(pro["resets_at"], needle.parse_ts(reset))
        self.assertEqual(calls[0][0], "saved-token")
        self.assertEqual(calls[1][2], {"project": "proj-1"})

    def test_expired_token_is_refreshed_in_memory_only(self):
        self.write_creds(expires_in=-60)
        before = (self.home / "oauth_creds.json").read_text()
        post, calls = self.fake_post({"buckets": [{"modelId": "gemini-2.5-pro", "remainingFraction": 1}]})
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b'{"access_token": "fresh"}'
        with mock.patch.object(needle, "gemini_oauth_client", return_value=("id", "secret")), \
                mock.patch.object(needle.urllib.request, "urlopen", return_value=response) as urlopen, \
                mock.patch.object(needle, "gemini_post", side_effect=post):
            needle.fetch_gemini({})
        self.assertEqual(calls[0][0], "fresh")
        sent = urlopen.call_args[0][0].data.decode()
        self.assertIn("grant_type=refresh_token", sent)
        self.assertEqual((self.home / "oauth_creds.json").read_text(), before)

    def test_expired_without_cli_asks_to_run_gemini(self):
        self.write_creds(expires_in=-60)
        with mock.patch.object(needle, "gemini_oauth_client", return_value=None):
            with self.assertRaises(needle.SignInExpired) as ctx:
                needle.fetch_gemini({})
        self.assertIn("gemini", str(ctx.exception))

    def test_no_plan_explains_googles_reason(self):
        self.write_creds()
        post, _ = self.fake_post({}, loaded={"ineligibleTiers": [{"reasonMessage":
                                  "This client is no longer supported. Please migrate."}]})
        with mock.patch.object(needle, "gemini_post", side_effect=post):
            with self.assertRaises(needle.ResponseError) as ctx:
                needle.fetch_gemini({})
        self.assertEqual(str(ctx.exception), "Google says this account has no Gemini Code Assist plan. "
                                             "This client is no longer supported.")

    def test_api_key_sign_in_is_explained(self):
        self.write_creds()
        (self.home / "settings.json").write_text(json.dumps({"security": {"auth": {"selectedType": "gemini-api-key"}}}))
        with self.assertRaises(needle.ProviderError) as ctx:
            needle.fetch_gemini({})
        self.assertIn("API key", str(ctx.exception))

    def test_not_signed_in(self):
        with self.assertRaises(needle.ProviderError) as ctx:
            needle.fetch_gemini({})
        self.assertIn("Not signed in", str(ctx.exception))

    def test_reads_oauth_client_from_installed_bundle(self):
        package = Path(self.tmp.name) / "node_modules" / "@google" / "gemini-cli"
        (package / "bundle").mkdir(parents=True)
        (package / "bundle" / "small.js").write_text("nothing here")
        (package / "bundle" / "chunk.js").write_text(
            'x;\n  var OAUTH_CLIENT_ID = "abc.apps.googleusercontent.com";\n  var OAUTH_CLIENT_SECRET = "GOCSPX-test";\n' * 3)
        with mock.patch.object(needle, "gemini_cli_packages", return_value=[package]):
            self.assertEqual(needle.gemini_oauth_client({}), ("abc.apps.googleusercontent.com", "GOCSPX-test"))

    def test_model_labels(self):
        self.assertEqual(needle.gemini_model_label("gemini-2.5-flash-lite"), "2.5 Flash Lite")
        self.assertEqual(needle.gemini_model_label("gemini-3-pro-preview"), "3 Pro Preview")


class CopilotTests(unittest.TestCase):
    PRO = {
        "copilot_plan": "individual", "access_type_sku": "monthly_subscriber",
        "quota_reset_date_utc": "2027-01-01T00:00:00.000Z",
        "quota_snapshots": {
            "premium_interactions": {"entitlement": 300, "remaining": 120, "percent_remaining": 40.0, "unlimited": False},
            "chat": {"entitlement": 0, "remaining": 0, "percent_remaining": 100.0, "unlimited": True},
            "completions": {"entitlement": 0, "remaining": 0, "percent_remaining": 100.0, "unlimited": True},
        },
    }

    def test_pro_plan_shows_premium_requests(self):
        with mock.patch.object(needle, "copilot_credentials", return_value=[("t", "GitHub CLI")]), \
                mock.patch.object(needle, "http_get", return_value=self.PRO) as get:
            result = needle.fetch_copilot({})
        self.assertEqual(result["plan"], "Pro")
        self.assertEqual(result["source"], "GitHub CLI")
        [w] = result["windows"]
        self.assertEqual((w["label"], w["used"], w["detail"]), ("Premium requests", 60.0, "120 of 300 left"))
        self.assertEqual(w["resets_at"], needle.parse_ts("2027-01-01T00:00:00Z"))
        self.assertEqual(w["window_seconds"], 31 * 86400)  # Dec 1 to Jan 1
        self.assertEqual(get.call_args[0][1]["Authorization"], "token t")

    def test_free_plan_skips_quotas_it_does_not_have(self):
        data = {"access_type_sku": "free_limited_copilot", "copilot_plan": "individual",
                "quota_reset_date": "2027-01-01", "quota_snapshots": {
                    "chat": {"entitlement": 200, "remaining": 150, "percent_remaining": 75.0},
                    "completions": {"entitlement": 2000, "remaining": 2000, "percent_remaining": 100.0},
                    "premium_interactions": {"entitlement": 0, "remaining": 0, "percent_remaining": 0.0}}}
        with mock.patch.object(needle, "copilot_credentials", return_value=[("t", "GitHub CLI")]), \
                mock.patch.object(needle, "http_get", return_value=data):
            result = needle.fetch_copilot({})
        self.assertEqual(result["plan"], "Free")
        self.assertEqual([w["label"] for w in result["windows"]], ["Chat", "Completions"])
        self.assertEqual(result["windows"][0]["used"], 25.0)

    def test_older_free_response(self):
        data = {"access_type_sku": "free_limited_copilot", "limited_user_reset_date": "2027-01-01",
                "limited_user_quotas": {"chat": 40, "completions": 1000},
                "monthly_quotas": {"chat": 50, "completions": 2000}}
        with mock.patch.object(needle, "copilot_credentials", return_value=[("t", "GitHub CLI")]), \
                mock.patch.object(needle, "http_get", return_value=data):
            result = needle.fetch_copilot({})
        self.assertEqual([(w["label"], w["used"]) for w in result["windows"]], [("Chat", 20.0), ("Completions", 50.0)])

    def test_stale_editor_sign_in_falls_through_to_gh(self):
        sign_ins = [("old", "Copilot editor sign-in"), ("good", "GitHub CLI")]
        with mock.patch.object(needle, "copilot_credentials", return_value=sign_ins), \
                mock.patch.object(needle, "http_get", side_effect=[http_error(401), self.PRO]):
            self.assertEqual(needle.fetch_copilot({})["source"], "GitHub CLI")

    def test_account_without_copilot(self):
        with mock.patch.object(needle, "copilot_credentials", return_value=[("t", "GitHub CLI")]), \
                mock.patch.object(needle, "http_get", side_effect=http_error(404)):
            with self.assertRaises(needle.ResponseError) as ctx:
                needle.fetch_copilot({})
        self.assertIn("doesn't have Copilot", str(ctx.exception))

    def test_credentials_prefer_editor_then_gh_without_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "github-copilot"
            root.mkdir()
            (root / "apps.json").write_text(json.dumps({"github.com:Iv1.abc": {"oauth_token": "editor"}}))
            (root / "hosts.json").write_text(json.dumps({"github.com": {"oauth_token": "editor"}}))
            with mock.patch.dict(needle.os.environ, {"XDG_CONFIG_HOME": tmp, "LOCALAPPDATA": tmp}), \
                    mock.patch.object(needle, "gh_token", return_value="cli"):
                self.assertEqual(needle.copilot_credentials({}),
                                 [("editor", "Copilot editor sign-in"), ("cli", "GitHub CLI")])
                self.assertEqual(needle.copilot_credentials({"credential_source": "gh"}), [("cli", "GitHub CLI")])

    def test_no_sign_in(self):
        with mock.patch.object(needle, "copilot_editor_tokens", return_value=[]), \
                mock.patch.object(needle, "gh_token", return_value=None):
            with self.assertRaises(needle.ProviderError) as ctx:
                needle.copilot_credentials({})
        self.assertIn("gh auth login", str(ctx.exception))

    def test_month_start_clamps_short_months(self):
        reset = needle.parse_ts("2027-03-31T00:00:00Z")
        self.assertEqual(needle.copilot_month_start(reset), needle.parse_ts("2027-02-28T00:00:00Z"))
        reset = needle.parse_ts("2027-01-01T00:00:00Z")
        self.assertEqual(needle.copilot_month_start(reset), needle.parse_ts("2026-12-01T00:00:00Z"))


class SnapshotTests(unittest.TestCase):
    def test_new_providers_are_known_everywhere_the_fetcher_needs_them(self):
        for pid in ("gemini", "copilot"):
            self.assertIn(pid, needle.PROVIDER_IDS)
            self.assertIn(pid, needle.COOLDOWN)
            self.assertIn(pid, needle.SIGN_IN_PROVIDERS)
            self.assertNotIn(pid, needle.KEY_PROVIDERS)

    def test_monthly_window_gets_a_pace(self):
        now = time.time()
        w = {"label": "Premium requests", "used": 90.0, "resets_at": now + 20 * 86400, "window_seconds": 30 * 86400}
        needle.annotate_pace(w, now)
        self.assertEqual(w["pace"], "fast")
        self.assertIn("runs_out_at", w)


if __name__ == "__main__":
    unittest.main()
