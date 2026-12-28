from pathlib import Path
import tempfile
import unittest
from quotadeck.storage import Settings, Cache, read_json
from quotadeck.claude_hook import process_payload, install_hook, uninstall_hook
from quotadeck.providers import collect_claude, parse_codex
from quotadeck.model import unavailable


class StorageTests(unittest.TestCase):
    def test_settings_no_key(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            s = Settings()
            s.names["fcc"] = "Local FCC"
            s.fcc_display_provider="test"
            s.fcc_display_model="model-1"
            s.save(root)
            loaded = Settings.load(root)
            self.assertEqual(loaded.names["fcc"], "Local FCC")
            self.assertEqual((loaded.fcc_display_provider,loaded.fcc_display_model),("test","model-1"))
            self.assertNotIn("api_key", str(read_json(root / "settings.json")))

    def test_claude_hook_allowlist(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            result = process_payload(
                {
                    "session_id": "SECRET-ID",
                    "transcript_path": "SECRET-PATH",
                    "model": {"id": "test"},
                    "rate_limits": {
                        "five_hour": {"used_percentage": 50, "resets_at": 1900000000}
                    },
                },
                root,
            )
            self.assertIn("50% left", result)
            serialized = (root / "claude-status.json").read_text()
            self.assertNotIn("SECRET", serialized)
            self.assertEqual(collect_claude(root).metrics[0].remaining, 50)

    def test_install_hook_preserves_existing(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            file = root / "settings.json"
            file.write_text('{"theme":"dark"}', encoding="utf-8")
            self.assertIn("installed", install_hook(file, root, "test command"))
            d = read_json(file)
            self.assertEqual(d["theme"], "dark")
            self.assertEqual(d["statusLine"]["command"], "test command")
            self.assertEqual(uninstall_hook(file, root), "removed")
            self.assertEqual(read_json(file), {"theme": "dark"})
            file.write_text(
                '{"statusLine":{"type":"command","command":"old"}}', encoding="utf-8"
            )
            with self.assertRaises(RuntimeError):
                install_hook(file, root, "test command")
            self.assertEqual(read_json(file)["statusLine"]["command"], "old")

    def test_cache_retains_last_observed(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            cache = Cache(root)
            first = parse_codex({"rateLimits": {"primary": {"usedPercent": 33}}})
            cache.update({"codex": first})
            cache.update(
                {"codex": unavailable("codex", "local", "network unavailable")}
            )
            loaded = Cache(root).load()
            self.assertEqual(loaded["codex"].metrics[0].remaining, 67)
            self.assertTrue(loaded["codex"].stale)
