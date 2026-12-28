from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from quotadeck.model import Snapshot,ModelRow
from quotadeck.probe import eligible_scopes,reserve_manual_batch,run_probe,DAILY_LIMIT,record_probe_status,probe_results
from quotadeck.storage import atomic_json,Settings

class ProbeTests(unittest.TestCase):
    def test_only_supported_live_text_models(self):
        rows=tuple(ModelRow("Groq",name,provider_id="groq") for name in
                   ("openai/gpt-oss-20b","whisper-large-v3","meta-llama/llama-prompt-guard","openai/gpt-oss-120b"))
        snap=Snapshot("fcc","ok","fixture",models=rows)
        self.assertEqual(eligible_scopes(snap,"groq"),("groq/openai/gpt-oss-120b","groq/openai/gpt-oss-20b"))
        self.assertEqual(eligible_scopes(snap.as_stale("offline"),"groq"),())
        self.assertFalse(hasattr(Settings(),"fcc_auto_probe_provider"))

    def test_all_providers_and_probe_status_separate(self):
        rows=(ModelRow("Groq","openai/gpt-oss-20b",provider_id="groq"),
              ModelRow("Mistral","mistral-small-latest",provider_id="mistral"),
              ModelRow("Agnes","agnes",provider_id="agnes"))
        snap=Snapshot("fcc","ok","fixture",models=rows)
        self.assertEqual(eligible_scopes(snap,"all"),("groq/openai/gpt-oss-20b","mistral/mistral-small-latest"))
        with TemporaryDirectory() as work:
            root=Path(work)
            record_probe_status(root,"groq/openai/gpt-oss-20b",500)
            self.assertEqual(probe_results(root)["groq/openai/gpt-oss-20b"][0],500)
            self.assertFalse(snap.metrics)

    def test_manual_budget_rotation_persistence_and_corruption(self):
        with TemporaryDirectory() as work:
            root=Path(work)
            now=datetime(2026,1,1,8,tzinfo=timezone.utc).timestamp()
            scopes=("groq/openai/gpt-oss-120b","groq/openai/gpt-oss-20b","mistral/mistral-small-latest","sambanova/gpt-oss-120b")
            self.assertEqual(reserve_manual_batch(root,scopes,now=now),())
            atomic_json(root/"fcc-observer-heartbeat.json",{"time":now})
            a=reserve_manual_batch(root,scopes,now=now)
            self.assertEqual(len(a),3)
            self.assertEqual(reserve_manual_batch(root,scopes,now=now+1),())
            b=reserve_manual_batch(root,scopes,now=now+6)
            self.assertEqual(len(b),3)
            self.assertIn("groq/openai/gpt-oss-20b",b)
            self.assertEqual(len(a)+len(b),DAILY_LIMIT)
            self.assertEqual(reserve_manual_batch(root,scopes,now=now+12),())
            (root/"fcc-manual-budget.json").write_text("bad")
            self.assertEqual(reserve_manual_batch(root,scopes,now=now+18),())

    def test_only_one_http_request_no_network(self):
        with patch("quotadeck.probe.http.client.HTTPConnection") as http:
            conn=http.return_value
            conn.getresponse.return_value.status=429
            self.assertEqual(run_probe(8082,"groq/openai/gpt-oss-20b"),429)
            conn.request.assert_called_once()
            self.assertEqual(conn.request.call_args.args,("POST","/v1/chat/completions"))
            self.assertIn(b'"max_tokens": 4',conn.request.call_args.kwargs["body"])
            http.assert_called_once_with("127.0.0.1",8082,timeout=25)
        with self.assertRaises(ValueError):
            run_probe(8082,"groq/whisper-large-v3")

if __name__=="__main__":
    unittest.main()
