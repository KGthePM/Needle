"""Tests for extra accounts and the Anthropic and OpenAI API spend services."""

import importlib.util
import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("needle_accounts", ROOT / "fetcher" / "needle.py")
needle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(needle)


class ExpandTests(unittest.TestCase):
    def test_extra_accounts_get_ids_names_and_tags(self):
        cfg = {
            "claude": {"enabled": True, "account_name": "Personal", "show_model_windows": True,
                       "accounts": [{"name": "Work", "dir": "~/.claude-work"},
                                    {"name": "Off", "dir": "~/x", "enabled": False},
                                    {"name": "Client A", "dir": "/tmp/a"}]},
            "copilot": {"enabled": True, "accounts": [{"name": "Work", "github_user": "me-work"}]},
            "zai": {"enabled": True, "accounts": [{"name": "Ignored", "dir": "/x"}]},
            "local": {"enabled": False},
        }
        rows = needle.expand_providers(cfg)
        summary = [(pid, name, service, tag) for pid, name, service, _, _, tag in rows]
        self.assertEqual(summary, [
            ("claude", "Claude · Personal", "claude", "C"),
            ("claude:work", "Claude · Work", "claude", "C2"),
            ("claude:client-a", "Claude · Client A", "claude", "C3"),
            ("zai", "z.ai", "zai", "Z"),
            ("copilot", "GitHub Copilot", "copilot", "P"),
            ("copilot:work", "GitHub Copilot · Work", "copilot", "P2"),
        ])
        work = rows[1][4]
        self.assertEqual(work["config_dir"], "~/.claude-work")
        self.assertEqual(work["credentials_path"], str(Path("~/.claude-work").expanduser() / ".credentials.json"))
        self.assertTrue(work["show_model_windows"])  # the service's own settings carry over
        self.assertNotIn("accounts", work)
        self.assertEqual(rows[5][4]["github_user"], "me-work")
        self.assertEqual(rows[5][4]["credential_source"], "gh")

    def test_codex_and_gemini_accounts_point_at_their_folders(self):
        codex = needle.account_config("codex", {"credential_source": "auto", "opencode_auth_path": "x"},
                                      {"dir": "/c"})
        self.assertEqual((codex["credential_source"], codex["auth_path"]), ("codex", str(Path("/c/auth.json"))))
        self.assertNotIn("opencode_auth_path", codex)
        gemini = needle.account_config("gemini", {}, {"dir": "/g"})
        self.assertEqual((gemini["home"], gemini["credentials_path"]), ("/g", str(Path("/g/oauth_creds.json"))))

    def test_snapshot_labels_accounts_and_keeps_cooldown_per_service(self):
        fetch = mock.Mock(return_value={"windows": [needle.window("Chat", 10, None, None)]})
        providers = [("copilot", "GitHub Copilot", fetch)]
        cfg = {"copilot": {"enabled": True, "accounts": [{"name": "Work", "github_user": "w"}]}}
        with mock.patch.object(needle, "PROVIDERS", providers), mock.patch.object(needle.time, "time", return_value=1000):
            data = needle.snapshot(cfg, {})
        main, work = data["providers"]
        self.assertEqual((work["id"], work["service"], work["tag"], work["name"]),
                         ("copilot:work", "copilot", "P2", "GitHub Copilot · Work"))
        self.assertEqual(work["refresh_at"], 1000 + needle.COOLDOWN["copilot"])
        self.assertEqual(fetch.call_args_list[1][0][0]["github_user"], "w")

    def test_claude_refresh_uses_the_accounts_folder(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(needle, "CACHE_PATH", Path(tmp) / "usage.json"), \
                mock.patch.object(needle, "claude_cli", return_value="/bin/claude"), \
                mock.patch.object(needle, "latest_claude_expiry", return_value=None), \
                mock.patch.object(needle.subprocess, "run") as run:
            run.return_value.returncode = 0
            needle.refresh_claude_sign_in({"config_dir": "/w", "account_slug": "claude-work"})
            self.assertEqual(run.call_args.kwargs["env"]["CLAUDE_CONFIG_DIR"], str(Path("/w")))
            self.assertTrue((Path(tmp) / "claude-refresh-claude-work.json").exists())

    def test_gh_token_for_a_named_user(self):
        with mock.patch.object(needle, "gh_cli", return_value="gh"), mock.patch.object(needle.subprocess, "run") as run:
            run.return_value.returncode, run.return_value.stdout = 0, "tok\n"
            self.assertEqual(needle.gh_token("me-work"), "tok")
            self.assertEqual(run.call_args[0][0][-2:], ["--user", "me-work"])

    def test_missing_gh_user_is_explained(self):
        with mock.patch.object(needle, "copilot_editor_tokens", return_value=[]), \
                mock.patch.object(needle, "gh_token", return_value=None):
            with self.assertRaises(needle.ProviderError) as ctx:
                needle.copilot_credentials({"credential_source": "gh", "github_user": "me-work"})
        self.assertIn("me-work", str(ctx.exception))


class ConfigCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "config.json"
        patcher = mock.patch.object(needle, "CONFIG_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def config(self):
        return json.loads(self.path.read_text())

    def test_add_replace_and_remove_accounts(self):
        self.path.write_text(json.dumps({"claude": {"enabled": True, "show_model_windows": True}}))
        folder = self.tmp.name
        self.assertEqual(needle.main(["--add-account", "claude", "Work", folder]), 0)
        self.assertEqual(needle.main(["--add-account", "claude", "work", folder]), 0)  # same name replaces
        self.assertEqual(self.config()["claude"]["accounts"], [{"name": "work", "dir": folder}])
        self.assertTrue(self.config()["claude"]["show_model_windows"])
        self.assertEqual(needle.main(["--remove-account", "claude", "Work"]), 0)
        self.assertNotIn("accounts", self.config()["claude"])

    def test_bad_account_requests(self):
        with mock.patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(needle.main(["--add-account", "zai", "Work", "/tmp"]), 2)
            self.assertEqual(needle.main(["--add-account", "claude", "Work", "/no/such/folder"]), 2)
            self.assertEqual(needle.main(["--remove-account", "claude", "Nobody"]), 2)
            self.assertEqual(needle.main(["--add-account", "claude"]), 2)
        self.assertIn("Usage:", err.getvalue())

    def test_copilot_account_takes_a_github_user(self):
        self.assertEqual(needle.main(["--add-account", "copilot", "Work", "me-work"]), 0)
        self.assertEqual(self.config()["copilot"]["accounts"], [{"name": "Work", "github_user": "me-work"}])

    def test_budget(self):
        self.assertEqual(needle.main(["--set-budget", "anthropic_api", "$1,250"]), 0)
        self.assertEqual(self.config()["anthropic_api"]["monthly_budget"], 1250.0)
        self.assertEqual(needle.main(["--set-budget", "anthropic_api", "off"]), 0)
        self.assertNotIn("monthly_budget", self.config()["anthropic_api"])
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(needle.main(["--set-budget", "claude", "50"]), 2)
            self.assertEqual(needle.main(["--set-budget", "openai_api", "lots"]), 2)

    def test_api_services_take_keys(self):
        with mock.patch("sys.stdin", io.StringIO("sk-ant-admin01-x\n")):
            self.assertEqual(needle.main(["--set-service-key", "anthropic_api"]), 0)
        self.assertEqual(self.config()["anthropic_api"], {"api_key": "sk-ant-admin01-x", "enabled": True})


class ApiSpendTests(unittest.TestCase):
    NOW = 1797465600  # 2026-12-15T00:00:00Z

    def setUp(self):
        patcher = mock.patch.object(needle.time, "time", return_value=self.NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ANTHROPIC_ADMIN_KEY", None)
        os.environ.pop("OPENAI_ADMIN_KEY", None)

    def test_month_bounds(self):
        start, end = needle.month_bounds()
        self.assertEqual(start, needle.parse_ts("2026-12-01T00:00:00Z"))
        self.assertEqual(end, needle.parse_ts("2027-01-01T00:00:00Z"))

    def test_anthropic_adds_cents_across_pages(self):
        pages = [
            {"data": [{"results": [{"amount": "1234.5", "currency": "USD"}]}, {"results": []}],
             "has_more": True, "next_page": "page_2"},
            {"data": [{"results": [{"amount": "765.5", "currency": "USD"}]}], "has_more": False, "next_page": None},
        ]
        with mock.patch.object(needle, "http_get", side_effect=pages) as get:
            result = needle.fetch_anthropic_api({"api_key": "sk-ant-admin01-x", "monthly_budget": 50})
        first, second = (call[0] for call in get.call_args_list)
        self.assertIn("starting_at=2026-12-01T00:00:00Z", first[0])
        self.assertEqual(first[1]["x-api-key"], "sk-ant-admin01-x")
        self.assertTrue(second[0].endswith("&page=page_2"))
        [w] = result["windows"]
        self.assertEqual((w["label"], w["used"], w["detail"]), ("Monthly budget", 40.0, "$20.00 of $50.00"))
        self.assertEqual(w["resets_at"], needle.parse_ts("2027-01-01T00:00:00Z"))
        self.assertEqual(w["window_seconds"], 31 * 86400)

    def test_anthropic_needs_an_admin_key(self):
        with self.assertRaises(needle.MissingKey):
            needle.fetch_anthropic_api({})
        with self.assertRaises(needle.ProviderError) as ctx:
            needle.fetch_anthropic_api({"api_key": "sk-ant-api03-x"})
        self.assertIn("Admin API key", str(ctx.exception))

    def test_openai_adds_dollars_and_shows_spend_without_budget(self):
        body = {"data": [{"results": [{"amount": {"value": 1.25, "currency": "usd"}},
                                      {"amount": {"value": 3.5, "currency": "usd"}}]}],
                "has_more": False}
        with mock.patch.object(needle, "http_get", return_value=body) as get:
            result = needle.fetch_openai_api({"api_key": "admin"})
        url, headers = get.call_args[0]
        self.assertIn(f"start_time={int(needle.parse_ts('2026-12-01T00:00:00Z'))}", url)
        self.assertEqual(headers["Authorization"], "Bearer admin")
        self.assertEqual(result, {"balance": {"label": "Spent this month", "remaining": None, "total": None,
                                              "spent": 4.75}})

    def test_overspent_budget_reads_as_empty(self):
        with mock.patch.object(needle, "http_get", return_value={"data": [{"results": [
                {"amount": {"value": 80, "currency": "usd"}}]}]}):
            [w] = needle.fetch_openai_api({"api_key": "admin", "monthly_budget": 50})["windows"]
        self.assertEqual((w["used"], w["detail"]), (100.0, "$80.00 of $50.00"))

    def test_rejected_key(self):
        err = urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(b"{}"))
        with mock.patch.object(needle, "http_get", side_effect=err):
            with self.assertRaises(needle.ResponseError) as ctx:
                needle.fetch_openai_api({"api_key": "regular"})
        self.assertIn("Admin API key", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
