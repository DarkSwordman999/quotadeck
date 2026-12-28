"""Regression tests for real, unknown, expired and exhausted quota scopes."""
import unittest
from quotadeck.availability import quota_state,summarize,scoped_model_quotas
from quotadeck.model import Metric,Snapshot,ModelRow


class AvailabilityTests(unittest.TestCase):
    def test_all_known_limits_exhausted(self):
        snap=Snapshot("codex","ok","fixture",metrics=(
            Metric.percent("5h","account",100),
            Metric.percent("7d","account",100),
        ))
        a=summarize({"codex":snap},{"codex":True},{"codex":"Codex"})
        self.assertTrue(a.fully_exhausted)
        self.assertFalse(a.remaining)
        self.assertEqual(a.exhausted_windows,2)

    def test_unknown_does_not_mean_exhausted(self):
        zero=Snapshot("codex","ok","fixture",metrics=(Metric.percent("5h","account",100),))
        fcc=Snapshot("fcc","ok","fixture",models=(ModelRow("A","m",provider_id="a"),))
        a=summarize({"codex":zero,"fcc":fcc},{"codex":True,"fcc":True},{"codex":"Codex","fcc":"FCC"})
        self.assertTrue(a.all_confirmed_exhausted)
        self.assertFalse(a.fully_exhausted)
        self.assertEqual(a.unknown_model_count,1)
        self.assertEqual(a.unknown,("FCC",))

    def test_one_window_blocks_but_not_all_windows_exhausted(self):
        snap=Snapshot("codex","ok","fixture",metrics=(Metric.percent("5h","account",100),
                                                      Metric.percent("7d","account",20)))
        a=summarize({"codex":snap},{"codex":True},{"codex":"Codex"})
        self.assertEqual(a.exhausted,("Codex",))
        self.assertFalse(a.remaining)
        self.assertFalse(a.all_confirmed_exhausted)

    def test_models_and_shared_scope(self):
        row1=ModelRow("A","m1",provider_id="a")
        row2=ModelRow("A","m2",provider_id="a")
        row3=ModelRow("A","m3",provider_id="a")
        snap=Snapshot("fcc","ok","fixture",models=(row1,row2,row3),metrics=(
            Metric.percent("Shared","account",10),
            Metric("Known","a/m1","tokens",used=20,limit=100,remaining=80,kind="quota"),
            Metric("Known","a/m2","tokens",used=100,limit=100,remaining=0,kind="quota"),
        ))
        a=summarize({"fcc":snap},{"fcc":True},{"fcc":"FCC"})
        self.assertEqual(a.remaining_models,("A / m1",))
        self.assertEqual(a.exhausted_models,("A / m2",))
        self.assertEqual(a.unknown_model_count,1)
        self.assertEqual(scoped_model_quotas(snap,row3),[])

    def test_stale_expired_and_context_not_available(self):
        q=Metric.percent("5h","account",100,1900000000)
        snap=Snapshot("x","ok","fixture",metrics=(q,))
        self.assertEqual(quota_state(snap,[q],now=1900000001),"unknown")
        self.assertEqual(quota_state(snap.as_stale("cache"),[q],now=1899999999),"unknown")
        context=Metric.percent("Context","session",20,kind="context")
        self.assertEqual(quota_state(snap,[context]),"unknown")
        a=summarize({"x":snap},{"x":True},{"x":"X"},now=1900000001)
        self.assertEqual(a.unknown_windows,1)
        self.assertFalse(a.all_confirmed_exhausted)
