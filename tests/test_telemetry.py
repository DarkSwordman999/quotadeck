import asyncio
from pathlib import Path
import tempfile
import subprocess
import sys
import time
from types import SimpleNamespace
import unittest

from quotadeck.availability import scoped_model_quotas, quota_state
from quotadeck.fcc_observer import record_response, install_observer
from quotadeck.model import Snapshot, ModelRow
from quotadeck.telemetry import parse_rate_headers, parse_reset, save_observation, merge_observations

HEADERS={"x-ratelimit-limit-tokens":"6000","x-ratelimit-remaining-tokens":"4200",
         "x-ratelimit-limit-requests":"14400","x-ratelimit-remaining-requests":"12000",
         "x-ratelimit-reset-requests":"2h5m","x-ratelimit-reset-tokens":"20.5s"}

class ObserverTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.now=time.time()
        self.row=ModelRow("Groq","llama-3.1-8b-instant",provider_id="groq")
        self.base=Snapshot("fcc","ok","local",models=(self.row,))

    def test_script_does_not_shadow_stdlib_http(self):
        script=Path(__file__).resolve().parents[1]/"quotadeck"/"fcc_observer.py"
        code=("import sys, runpy; from pathlib import Path; "
              "script=Path(sys.argv[1]); sys.path.insert(0,str(script.parent)); "
              "runpy.run_path(str(script),run_name='observer_test'); import http.client; "
              "assert hasattr(http.client,'HTTPConnection')")
        result=subprocess.run([sys.executable,"-c",code,str(script)],capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr.decode(errors="replace"))

    def test_fcc_cold_start_retains_catalog_not_quotas(self):
        from quotadeck.providers import retain_fcc_catalog
        cold=Snapshot("fcc","ok","local",models=(ModelRow("Groq","Catalog unavailable","configured",provider_id="groq"),))
        previous=Snapshot("fcc","ok","old",models=(self.row,ModelRow("Removed","other",provider_id="removed")),
                          metrics=parse_rate_headers("groq",self.row.model,HEADERS,self.now))
        current=retain_fcc_catalog(cold,previous)
        self.assertEqual(len(current.models),1)
        self.assertEqual(current.models[0].model,self.row.model)
        self.assertIn("Cached",current.models[0].note)
        self.assertFalse(current.metrics)

    def test_exact_counts_reset_and_scope(self):
        metrics=parse_rate_headers("groq",self.row.model,HEADERS,self.now)
        token=next(m for m in metrics if m.unit=="tokens")
        self.assertEqual((token.remaining,token.limit,token.remaining_percent),(4200,6000,70))
        self.assertEqual(token.scope,"groq/"+self.row.model)
        self.assertTrue(token.expired(self.now+21))
        self.assertFalse(token.expired(self.now+5))
        self.assertEqual(parse_reset("2m59.56s"),179.56)

    def test_invalid_missing_and_unknown_never_inferred(self):
        self.assertEqual(parse_rate_headers("agnes","agnes",HEADERS,self.now),())
        self.assertEqual(parse_rate_headers("groq","test",{"x-ratelimit-limit-tokens":"200"},self.now),())
        self.assertEqual(parse_rate_headers("groq","test",{"x-ratelimit-limit-tokens":"200","x-ratelimit-remaining-tokens":"201"},self.now),())
        self.assertIsNone(parse_reset("tomorrow"))

    def test_precise_provider_units(self):
        metrics=parse_rate_headers("sambanova","test",HEADERS,self.now)
        self.assertEqual([(m.title,m.unit) for m in metrics],[("RPM","requests")])
        self.assertEqual(parse_rate_headers("mistral","test",HEADERS,self.now),())
        h={"x-ratelimit-limit-tokens-minute":"200","x-ratelimit-remaining-tokens-minute":"0"}
        m=parse_rate_headers("mistral","test",h,self.now)[0]
        self.assertEqual((m.title,m.remaining,m.reset_at),("TPM",0,None))

    def test_merge_and_expiry_and_stale(self):
        self.assertTrue(save_observation(self.root,"groq",self.row.model,HEADERS,self.now))
        merged=merge_observations(self.base,self.root,self.now)
        self.assertEqual(len(merged.metrics),2)
        self.assertEqual(quota_state(merged,scoped_model_quotas(merged,self.row),self.now),"remaining")
        self.assertEqual(quota_state(merged,scoped_model_quotas(merged,self.row),self.now+61),"unknown")
        self.assertEqual(quota_state(merged.as_stale("offline"),merged.metrics,self.now),"unknown")
        self.assertFalse(scoped_model_quotas(merged,ModelRow("Other",self.row.model,provider_id="other")))
        self.assertEqual(merge_observations(Snapshot("fcc","ok","local"),self.root,self.now).metrics,())

    def test_atomic_record_has_no_extra_data_and_prefers_newest(self):
        extra={**HEADERS,"authorization":"secret-do-not-save","x-prompt":"secret-do-not-save"}
        self.assertTrue(save_observation(self.root,"groq",self.row.model,extra,self.now))
        self.assertFalse(save_observation(self.root,"groq",self.row.model,HEADERS,self.now-1))
        file=next((self.root/"observed-rate-limits").glob("*.json"))
        self.assertNotIn("secret",file.read_text())
        self.assertNotIn("authorization",file.read_text())
        file.write_text('{"headers":"not an object"}')
        self.assertEqual(merge_observations(self.base,self.root,self.now).metrics,())

    def test_response_observer_only_approved_origin_and_normal_route(self):
        url=SimpleNamespace(host="api.groq.com",scheme="https",port=443,path="/openai/v1/chat/completions")
        request=SimpleNamespace(url=url,method="POST",content=b'{"model":"llama-3.1-8b-instant","messages":["private"]}')
        response=SimpleNamespace(status_code=200,headers=HEADERS,request=request)
        self.assertTrue(record_response(request,response,self.root))
        file=next((self.root/"observed-rate-limits").glob("*.json"))
        self.assertNotIn("private",file.read_text())
        response.request=SimpleNamespace(url=SimpleNamespace(host="different.example"))
        self.assertFalse(record_response(request,response,self.root))
        url.host="example.org";response.request=request
        self.assertFalse(record_response(request,response,self.root))

    def test_wrapper_preserves_response_and_errors(self):
        response=object()
        class Client:
            async def send(self,request,*args,**kwargs):
                if request=="fail":
                    raise RuntimeError("transport")
                return response
        install_observer(Client,self.root)
        function=Client.send
        install_observer(Client,self.root)
        self.assertIs(Client.send,function)
        self.assertIs(asyncio.run(Client().send("opaque")),response)
        with self.assertRaisesRegex(RuntimeError,"transport"):
            asyncio.run(Client().send("fail"))

if __name__=="__main__":
    unittest.main()
