# QuotaDeck

[Русский README](README.md) · [Provider contract](docs/PROVIDERS.md)

**A local Windows desktop monitor for AI usage and quota information.**

![QuotaDeck interface in explicitly labelled demo mode](docs/assets/preview-demo.png)

QuotaDeck collects available telemetry into a responsive resizable widget: Codex account windows via the documented local app-server, Claude Code subscription windows through its official statusline, Free Claude Code's configured providers and model catalog, optional OpenRouter key-spend information and Claude Console organization token consumption.

**Unknown is not zero or unlimited.** Raw remaining tokens are not inferred from a quota percentage or a plan name. Context window, requests, spend and account rate-limit windows have distinct units and provenance. FCC does not expose a universal token balance, so those rows explicitly say that the quota is unavailable. No generation request is sent for monitoring.

## Install / run

Download the Windows release, extract it, run QuotaDeck.exe. For source installation on Windows (Python 3.11–3.13):

```powershell
./scripts/install.ps1 -Launch
```

Or install into a virtual environment using `pip install -e .`, then `python -m quotadeck widget`. Optional API keys are stored in Windows Credential Manager; configuration/caches are local and contain only normalized telemetry, never raw response bodies. Configure the Claude statusline from settings; an existing custom statusline is preserved.

```bash
python -m quotadeck demo
python -m unittest discover -s tests -v
```

[Protocol implementation, actual verification, privacy and limitations](docs/PROVIDERS.md).

Author: Vladislav Furaev.
