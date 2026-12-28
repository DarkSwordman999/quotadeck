from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from quotadeck.model import Snapshot,ModelRow
from quotadeck.probe import eligible_scopes,schedule_next,run_probe,INTERVAL,DAILY_LIMIT
from quotadeck.storage import atomic_json,Settings

class ProbeTests(unittest.TestCase):
    def test_only_supported_live_text_models(self):
        rows=tuple(ModelRow("Groq",name,provider_id="groq") for name in
                   ("openai/gpt-oss-20b","whisper-large-v3","meta-llama/llama-prompt-guard","openai/gpt-oss-120b"))
        snap=Snapshot("fcc","ok","fixture",models=rows)
        self.assertEqual(eligible_scopes(snap,"groq"),("groq/openai/gpt-oss-120b","groq/openai/gpt-oss-20b"))
        self.assertEqual(eligible_scopes(snap.as_stale("offline"),"groq"),())
        self.assertEqual(Settings().fcc_auto_probe_provider,"")

    def test_budget_rotation_persistence_and_corruption(self):
        with TemporaryDirectory() as work:
            root=Path(work)
            now=datetime(2026,1,1,8,tzinfo=timezone.utc).timestamp()
            scopes=("groq/openai/gpt-oss-120b","groq/openai/gpt-oss-20b")
            self.assertIsNone(schedule_next(root,scopes,now))
            for i in range(DAILY_LIMIT):
                at=now+i*INTERVAL
                atomic_json(root/"fcc-observer-heartbeat.json",{"time":at})
                self.assertEqual(schedule_next(root,scopes,at),scopes[i%2])
                self.assertIsNone(schedule_next(root,scopes,at+1))
            end=now+DAILY_LIMIT*INTERVAL
            atomic_json(root/"fcc-observer-heartbeat.json",{"time":end})
            self.assertIsNone(schedule_next(root,scopes,end))
            (root/"fcc-probe-state.json").write_text("bad")
            self.assertIsNone(schedule_next(root,scopes,end))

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
