"""Public UI preview with clearly labeled sample telemetry, never used in live mode."""

from .model import Metric, Snapshot, ModelRow
import time


def snapshots():
    return {
        "codex": Snapshot(
            "codex",
            "ok",
            "DEMO SAMPLE",
            metrics=(
                Metric.percent("5h window", "codex", 100, time.time() + 3100),
                Metric.percent("7d window", "codex", 32, time.time() + 188000),
            ),
            note="ДЕМО · условные значения / sample telemetry",
        ),
        "claude": Snapshot(
            "claude",
            "ok",
            "DEMO SAMPLE",
            metrics=(
                Metric.percent("5h window", "account", 22, time.time() + 4200),
                Metric("Context window", "current session", "tokens", used=92000, limit=200000, remaining=108000, kind="context"),
                Metric("Current input tokens", "current session", "tokens", used=82000, kind="usage"),
            ),
            note="ДЕМО · не данные подписки / not real subscription data",
            active_model="example-claude-model",
        ),
        "fcc": Snapshot(
            "fcc",
            "ok",
            "DEMO SAMPLE",
            metrics=(
                Metric("Provider A", "provider-a", "models", used=5, kind="catalog"),
                Metric("Provider B", "provider-b", "models", used=2, kind="catalog"),
            ),
            models=tuple(
                ModelRow("Provider A", f"example-model-{i}", "active" if i==0 else "catalog", provider_id="provider-a") for i in range(5)
            ) + tuple(ModelRow("Provider B",f"sample-model-{i}",provider_id="provider-b") for i in range(2)) + (ModelRow("Provider C","Catalog unavailable","configured",provider_id="provider-c"),),
            note="ДЕМО · каталог, остаток квоты неизвестен",
            active_model="provider-a/example-model-0",
        ),
    }
