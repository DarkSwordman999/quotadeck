"""Parallel observation refresh with source-specific failure isolation."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from .model import unavailable
from .providers import (
    collect_codex,
    collect_fcc,
    collect_claude,
    collect_openrouter,
    collect_anthropic_admin,
)
from .storage import Vault
from .http import ProviderError


def collect_all(settings, root, vault=None, on_result=None):
    vault = Vault() if vault is None else vault

    def with_key(name, fn):
        return fn(vault.get(name))

    actions = {
        "codex": collect_codex,
        "claude": lambda: collect_claude(root),
        "fcc": lambda: collect_fcc(settings.fcc_port),
        "openrouter": lambda: with_key("openrouter", collect_openrouter),
        "anthropic-admin": lambda: with_key("anthropic-admin", collect_anthropic_admin),
    }
    names = [name for name in actions if settings.enabled.get(name)]
    results = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(actions[name]): name for name in names}
        for future in as_completed(futures):
            name = futures[future]
            try:
                result = future.result()
            except ProviderError as error:
                result = unavailable(name, "read-only adapter", str(error)[:150])
            except Exception:
                # Do not expose raw exception strings from key vault, request bodies or external SDKs.
                result = unavailable(
                    name,
                    "read-only adapter",
                    "Local adapter unavailable; check configuration",
                )
            results[name] = result
            if on_result is not None:
                on_result(name, result)
    return results
