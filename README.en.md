# QuotaDeck

[Русский README](README.md) · [Provider contract](docs/PROVIDERS.md)

**A local Windows desktop monitor for AI usage and quota information.**

![QuotaDeck dashboard in labelled demo mode](docs/assets/preview-demo.png)

<img src="docs/assets/preview-widget-demo.png" width="320" alt="Compact desktop overlay, demo data" />

[All-models dashboard](docs/assets/preview-models-demo.png) · [Interactive FCC catalog](docs/assets/preview-fcc-demo.png) · [What remains](docs/assets/preview-availability-demo.png)

QuotaDeck collects available telemetry into a compact frameless desktop overlay and an independent detailed dashboard: Codex account windows via the documented local app-server, Claude Code subscription windows through its official statusline, Free Claude Code's configured providers and model catalog, optional OpenRouter key-spend information and Claude Console organization token consumption.

**Unknown is not zero or unlimited.** Raw remaining tokens are not inferred from a quota percentage or a plan name. Context window, requests, spend and account rate-limit windows have distinct units and provenance. Claude's reported full context size and current input token count give an exact remaining/total context count when both are available; it is not the subscription token balance. FCC does not expose a universal token balance, so those rows explicitly say that the quota is unavailable. No generation request is sent for monitoring. FCC has a read-only provider/model picker in both modes and a searchable catalog with remaining percentage and token-total columns. Choosing a model changes the display only, not the actual FCC route. Configured providers without a received catalog remain visible, with explicit reasons for unavailable quota values. An understated clickable summary with real percentages and unknown/exhausted counts opens a separate live view with three tabs (remaining, exhausted, unknown), exact reported values and reset times, with direct access to the FCC catalog. A quota-status filter separates reported remaining, exhausted and unknown models. Both views flag exhausted windows and list verified positive quota scopes; a positive quota does not guarantee request success.

## Install / run

Download the Windows release, extract it, run QuotaDeck.exe for the floating widget. Click ↗ or double-click the title to open the full dashboard. Drag the title to move; drag the bottom-right corner to resize. Geometry is remembered and a single local collector serves both modes. The tray opens either mode. For source installation on Windows (Python 3.11–3.13):

```powershell
./scripts/install.ps1 -Launch
```

Or install into a virtual environment using `pip install -e .`, then `python -m quotadeck widget`. Optional API keys are stored in Windows Credential Manager; configuration/caches are local and contain only normalized telemetry, never raw response bodies. Configure the Claude statusline from settings; an existing custom statusline is preserved.

```bash
python -m quotadeck window
python -m quotadeck availability
python -m quotadeck demo
python -m quotadeck demo-widget
python -m unittest discover -s tests -v
```

[Protocol implementation, actual verification, privacy and limitations](docs/PROVIDERS.md).

Author: Vladislav Furaev.


### Optional FCC rate-limit observation

On Windows with FCC installed via uv, stop a running FCC server normally, then select **Start FCC with quota observation** in QuotaDeck settings (or run `python -m quotadeck fcc-observe`). This launches FCC in its existing environment; no files or credentials are changed. Ordinary Groq, SambaNova and Mistral API responses may expose exact rate-limit counts. The local widget picks them up every 3 seconds, and observations expire within 60 seconds or at reported window reset. Shared pools are not separate subscription balances; a model without actual headers remains unknown. No extra inference by default or message/credential storage. Historical observations remain visible, explicitly marked expired and never counted as current quota. There are no automatic inference tests. The prominent **Check quotas** button requests explicit confirmation and runs up to three short tests, one per supported provider, rotating eligible text model IDs between clicks. A shared six-test daily budget prevents accidental excessive use. Tests consume quota and may incur charges.

The full model table exposes status, remaining/total, percentage and measurement time directly, plus a separately confirmed **Check model** action. A test with no published rate-limit headers is explicitly marked as such, never as unlimited.
