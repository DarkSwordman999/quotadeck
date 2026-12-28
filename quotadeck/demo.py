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
                Metric.percent("5h window", "codex", 68, time.time() + 3100),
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
                Metric.percent("Context window", "current session", 46, kind="context"),
            ),
            note="ДЕМО · не данные подписки / not real subscription data",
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
                ModelRow("Provider A", f"example-model-{i}") for i in range(5)
            ),
            note="ДЕМО · каталог, остаток квоты неизвестен",
        ),
    }
