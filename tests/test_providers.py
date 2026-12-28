import unittest
from quotadeck.providers import (
    parse_fcc,
    parse_codex,
    parse_claude_status,
    parse_openrouter,
    parse_anthropic_usage,
)
from quotadeck.model import Metric, num, Snapshot
from quotadeck.http import get_json, ProviderError


class ProviderTests(unittest.TestCase):
    def test_codex_shared_windows(self):
        fixture = {
            "rateLimitsByLimitId": {
                "codex": {
                    "planType": "plus",
                    "limitId": "codex",
                    "primary": {
                        "usedPercent": 100,
                        "windowDurationMins": 300,
                        "resetsAt": 1900000000,
                    },
                    "secondary": {
                        "usedPercent": 31,
                        "windowDurationMins": 10080,
                        "resetsAt": 1900300000,
                    },
                }
            },
            "accountId": "private-account",
        }
        result = parse_codex(fixture)
        self.assertEqual([x.remaining_percent for x in result.metrics], [0, 69])
        self.assertEqual(result.metrics[0].scope, "codex")
        self.assertNotIn("private-account", str(result.to_dict()))

    def test_codex_missing_is_not_zero(self):
        self.assertEqual(parse_codex({"rateLimits": {}}).status, "unavailable")
        result = parse_codex(
            {
                "rateLimitsByLimitId": {
                    "model-a": {"limitName": "model A", "primary": {"usedPercent": 20}}
                }
            }
        )
        self.assertEqual(result.metrics[0].scope, "model A")
        self.assertEqual(result.metrics[0].remaining, 80)

    def test_claude_missing_windows_and_context(self):
        result = parse_claude_status(
            {
                "model": {"id": "claude-test"},
                "context_window": {"used_percentage": 42},
                "transcript_path": "secret-path",
            }
        )
        self.assertEqual(result.metrics[0].kind, "context")
        self.assertEqual(result.metrics[0].remaining, 58)
        self.assertNotIn("secret-path", str(result.to_dict()))
        self.assertEqual(parse_claude_status({}).status, "unavailable")

    def test_claude_exact_context_and_shared_quota_are_separate(self):
        result = parse_claude_status({
            "model":{"id":"real-model"},
            "rate_limits":{"five_hour":{"used_percentage":25}},
            "context_window":{"context_window_size":200000,
                "total_input_tokens":32000,"used_percentage":20,
                "current_usage":{"input_tokens":10000,"cache_creation_input_tokens":2000,
                                 "cache_read_input_tokens":20000,"output_tokens":500}},
        })
        quota,context,*usage=result.metrics
        self.assertEqual(quota.unit,"%")
        self.assertEqual(quota.remaining_percent,75)
        self.assertEqual((context.unit,context.used,context.limit,context.remaining),
                         ("tokens",32000,200000,168000))
        self.assertEqual(context.remaining_percent,84)
        self.assertEqual(result.active_model,"real-model")
        self.assertEqual(len(usage),4)
        self.assertEqual(Snapshot.from_dict(result.to_dict()).active_model,"real-model")

    def test_claude_no_fake_token_count_from_percent(self):
        result=parse_claude_status({"context_window":{
            "context_window_size":200000,"used_percentage":10,
            "total_input_tokens":0,"current_usage":None}})
        self.assertEqual(result.metrics[0].unit,"%")
        self.assertEqual(result.metrics[0].remaining,90)

    def test_claude_subscriber(self):
        result = parse_claude_status(
            {
                "rate_limits": {
                    "five_hour": {"used_percentage": 23.5, "resets_at": 1900000000},
                    "seven_day": {"used_percentage": 40},
                }
            }
        )
        self.assertEqual([m.remaining for m in result.metrics], [76.5, 60])
        self.assertEqual(result.metrics[0].reset_at, 1900000000)

    def test_fcc_catalog_without_quotas(self):
        result = parse_fcc(
            {
                "status": "running",
                "model": "a/model-x",
                "provider_status": [
                    {"provider_id": "a", "display_name": "A", "status": "configured"},
                    {"provider_id": "b", "status": "missing_key"},
                ],
                "cached_models": {"a": ["model-x", "model-y"]},
            }
        )
        self.assertEqual(result.metrics[0].kind, "catalog")
        self.assertIsNone(result.metrics[0].remaining)
        self.assertEqual(result.metrics[0].used, 2)
        self.assertEqual(result.models[0].status, "active")
        self.assertEqual(len(result.models), 2)
        self.assertEqual(result.active_model,"a/model-x")
        self.assertEqual(result.models[0].provider_id,"a")

    def test_openrouter_units(self):
        result = parse_openrouter(
            {
                "data": {
                    "limit": 5,
                    "limit_remaining": 2,
                    "usage": 9,
                    "limit_reset": "weekly",
                    "free_model_daily_requests": {
                        "limit": 50,
                        "used": 12,
                        "remaining": 38,
                    },
                }
            }
        )
        self.assertEqual(result.metrics[0].unit, "USD")
        self.assertEqual(result.metrics[0].used, 3)
        self.assertEqual(result.metrics[0].remaining_percent, 40)
        self.assertEqual(result.metrics[-1].unit, "requests")
        uncapped = parse_openrouter({"data": {"limit": None, "usage": 1}})
        self.assertEqual(uncapped.metrics[0].kind, "unlimited")
        self.assertIsNone(uncapped.metrics[0].remaining_percent)

    def test_anthropic_usage_is_not_quota(self):
        result = parse_anthropic_usage(
            [
                {
                    "data": [
                        {
                            "results": [
                                {
                                    "model": "test-a",
                                    "uncached_input_tokens": 10,
                                    "cache_read_input_tokens": 2,
                                    "cache_creation": {"ephemeral_5m_input_tokens": 3},
                                    "output_tokens": 4,
                                }
                            ]
                        }
                    ]
                }
            ]
        )
        self.assertEqual(result.metrics[0].unit, "tokens")
        self.assertEqual(result.metrics[0].used, 19)
        self.assertIsNone(result.metrics[0].remaining_percent)

    def test_validation_and_expiry(self):
        self.assertIsNone(num(float("nan")))
        self.assertIsNone(num(True))
        self.assertTrue(
            Metric.percent("window", "account", 100, 1700000000).expired(now=1800000000)
        )
        self.assertFalse(
            Metric.percent("window", "account", 0, 1900000000).expired(now=1800000000)
        )
        with self.assertRaises(ProviderError):
            get_json("http://example.invalid/", "not-used")
        self.assertEqual(
            Snapshot.from_dict(
                parse_codex({"rateLimits": {"primary": {"usedPercent": 20}}}).to_dict()
            )
            .metrics[0]
            .remaining,
            80,
        )
