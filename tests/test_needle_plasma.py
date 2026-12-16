"""Tests for the Plasma plasmoid package and its shared JS helpers."""

import json
import os
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLASMA = os.path.join(ROOT, "plasma", "plasmoid", "com.pinecompute.needle")
LIB = os.path.join(PLASMA, "contents", "ui", "NeedleLib.js")
QML = os.path.join(PLASMA, "contents", "ui", "main.qml")
METADATA = os.path.join(PLASMA, "metadata.json")
SCHEMA = os.path.join(PLASMA, "contents", "config", "main.xml")
INSTALLER = os.path.join(ROOT, "plasma", "install-plasma.sh")
VERSION_FILE = os.path.join(ROOT, "VERSION")

NODE = shutil.which("node")


class NeedleLibTests(unittest.TestCase):
    """NeedleLib.js has no Qt imports, so node can run it directly."""

    @classmethod
    def setUpClass(cls):
        with open(LIB, encoding="utf-8") as f:
            source = f.read()
        cls.source = source.replace(".pragma library", "")

    @unittest.skipUnless(NODE, "node is not installed")
    def call(self, expr):
        program = self.source + "\nconsole.log(JSON.stringify(" + expr + "));"
        out = subprocess.run([NODE, "-e", program], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_level(self):
        self.assertEqual(self.call("level(5)"), "crit")
        self.assertEqual(self.call("level(20)"), "warn")
        self.assertEqual(self.call("level(80)"), "ok")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_compact(self):
        self.assertEqual(self.call("compact(1234)"), "1.2K")
        self.assertEqual(self.call("compact(133000)"), "133K")
        self.assertEqual(self.call("compact(1200000)"), "1.2M")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_duration(self):
        self.assertEqual(self.call("duration(3600)"), "1h 0m")
        self.assertEqual(self.call("duration(59)"), "1m")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_panel_text_daily_and_monthly_limits(self):
        # Gemini's daily and Copilot's monthly windows show their tightest one in every mode.
        providers = [
            {"id": "gemini", "name": "Gemini", "windows": [
                {"label": "2.5 Pro", "used": 40.0, "window_seconds": 86400},
                {"label": "2.5 Flash", "used": 10.0, "window_seconds": 86400}]},
            {"id": "copilot", "name": "GitHub Copilot", "windows": [
                {"label": "Premium requests", "used": 95.0, "window_seconds": 2678400}]},
        ]
        for mode in ("tightest", "5-hour", "weekly", "both"):
            r = self.call("panelText(" + json.dumps(providers) + ", '" + mode + "', true)")
            self.assertEqual(r["text"], "G 60%   P 5%")
            self.assertEqual(r["worst"], "crit")
        self.assertEqual(self.call("bindingLeft(" + json.dumps(providers[1]) + ")"), 5)
        self.assertFalse(self.call("hasPaceWindow(" + json.dumps(providers[0]) + ")"))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_extra_accounts_and_api_budgets_in_panel(self):
        providers = [
            {"id": "claude", "service": "claude", "tag": "C", "name": "Claude", "windows": [
                {"label": "5-hour", "used": 42.0}, {"label": "Weekly", "used": 10.0}]},
            {"id": "claude:work", "service": "claude", "tag": "C2", "name": "Claude · Work", "windows": [
                {"label": "5-hour", "used": 60.0}, {"label": "Weekly", "used": 20.0}]},
            {"id": "anthropic_api", "service": "anthropic_api", "tag": "C$", "name": "Anthropic API", "windows": [
                {"label": "Monthly budget", "used": 16.0, "window_seconds": 2678400}]},
            {"id": "openai_api", "name": "OpenAI API", "balance": {"label": "Spent this month",
                                                                  "remaining": None, "spent": 4.0}},
        ]
        r = self.call("panelText(" + json.dumps(providers) + ", 'tightest', true)")
        self.assertEqual(r["text"], "C 58%   C2 40%   C$ 84%")
        self.assertEqual(self.call("serviceOf(" + json.dumps(providers[1]) + ")"), "claude")
        self.assertEqual(self.call("tagOf({id: 'openai_api', name: 'OpenAI API'})"), "O$")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_windows_without_length_stay_out_of_the_panel(self):
        # z.ai's tool-call count has no window length and never decided the panel number.
        p = {"id": "x", "name": "X", "windows": [{"label": "Tool calls", "used": 99.0, "window_seconds": None}]}
        self.assertEqual(self.call("panelText(" + json.dumps([p]) + ", 'tightest', true)")["text"], "")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_panel_text_tightest(self):
        providers = [{"id": "claude", "name": "Claude", "windows": [
            {"label": "5-hour", "used": 42.0},
            {"label": "Weekly", "used": 29.0},
        ]}]
        r = self.call("panelText(" + json.dumps(providers) + ", 'tightest', true)")
        self.assertEqual(r["text"], "C 58%")
        self.assertEqual(r["worst"], "ok")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_panel_text_both_windows(self):
        providers = [{"id": "claude", "name": "Claude", "windows": [
            {"label": "5-hour", "used": 8.0},
            {"label": "Weekly", "used": 41.0},
        ]}]
        r = self.call("panelText(" + json.dumps(providers) + ", 'both', true)")
        self.assertEqual(r["text"], "C 92/59%")
        r = self.call("panelText(" + json.dumps(providers) + ", 'weekly', true)")
        self.assertEqual(r["text"], "C 59%")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_panel_text_balance(self):
        providers = [{"id": "openrouter", "name": "OpenRouter",
                      "balance": {"remaining": 4.4, "total": 20.0}}]
        r = self.call("panelText(" + json.dumps(providers) + ", 'tightest', true)")
        self.assertEqual(r["text"], "$4")
        self.assertEqual(r["worst"], "warn")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_binding_left_ignores_non_pace_windows(self):
        p = {"windows": [{"label": "Tool calls", "used": 99.0}, {"label": "Weekly", "used": 30.0}]}
        self.assertEqual(self.call("bindingLeft(" + json.dumps(p) + ")"), 70)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_shell_quote(self):
        self.assertEqual(self.call("shellQuote(\"it's\")"), "'it'\\''s'")


class PlasmaPackageTests(unittest.TestCase):
    def test_metadata_matches_version_file(self):
        version = open(VERSION_FILE, encoding="utf-8").read().strip()
        meta = json.load(open(METADATA, encoding="utf-8"))
        self.assertEqual(meta["KPlugin"]["Version"], version)
        self.assertEqual(meta["KPlugin"]["Id"], "com.pinecompute.needle")
        self.assertEqual(meta["KPackageStructure"], "Plasma/Applet")
        self.assertEqual(meta["X-Plasma-API-Minimum-Version"], "6.0")

    def test_qml_references_versioned_bits(self):
        qml = open(QML, encoding="utf-8").read()
        self.assertIn("Plasma5Support.DataSource", qml)
        self.assertIn("engine: \"executable\"", qml)
        self.assertIn("NeedleLib.js", qml)
        # Settings shows a version even before the first fetch returns (Dave, 10/9/26).
        self.assertIn("plasmoid.metaData", qml)
        # no leftover corruption markers from writing
        for marker in ("-> No.", "QML    }", "read } catch"):
            self.assertNotIn(marker, qml)

    def test_config_schema_lists_every_configuration_key(self):
        schema = open(SCHEMA, encoding="utf-8").read()
        qml = open(QML, encoding="utf-8").read()
        for key in ("refreshMinutes", "panelStyle", "panelWindow", "showRemaining",
                    "themeMode", "notify", "milestoneAnnounced"):
            self.assertIn(key, schema)
            self.assertIn("configuration." + key, qml)

    def test_installer_copies_package(self):
        script = open(INSTALLER, encoding="utf-8").read()
        self.assertIn("com.pinecompute.needle", script)
        self.assertIn("fetcher/needle.py", script)


if __name__ == "__main__":
    unittest.main()
