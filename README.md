# tefas-client

[![PyPI - Version](https://img.shields.io/pypi/v/tefas-client.svg)](https://pypi.org/project/tefas-client/)
[![PyPI - Python Version](https://img.shields.io/pypi/pyversions/tefas-client.svg)](https://pypi.org/project/tefas-client/)
[![PyPI - License](https://img.shields.io/pypi/l/tefas-client.svg)](LICENSE)
[![CI](https://github.com/semudu/tefas-client/actions/workflows/ci.yml/badge.svg)](https://github.com/semudu/tefas-client/actions/workflows/ci.yml)
[![Typing](https://img.shields.io/badge/typing-strict%20mypy%20%7C%20PEP%20561-blue.svg)](https://github.com/semudu/tefas-client)

> 🇬🇧 **English** | 🇹🇷 **[Türkçe Dokümantasyon (README.tr.md)](README.tr.md)** | 🤖 **[LLM Usage Guide (LLM_USAGE.md)](LLM_USAGE.md)**

**tefas-client** is a modern, type-safe Python client for [TEFAS](https://www.tefas.gov.tr) & **BEFAS** (Türkiye Elektronik Fon Alım Satım Platformu) — covering **Yatırım Fonları (`YAT`)**, **BES / Emeklilik Fonları (`EMK`)**, and **Borsa Yatırım Fonları (`BYF`)**.

Built specifically for the **post-2024 TEFAS JSON API** with Pydantic v2 models, automatic 28-day date chunking, automatic pagination (no silent truncation on bulk queries), and zero runtime bloat (`httpx` + `pydantic` only).

---

## Why `tefas-client`?

- **Post-2024 TEFAS JSON API:** Works cleanly against the current `tefas.gov.tr/api/funds/` endpoints (not legacy broken HTML scrapers).
- **Full Fund Universe (`YAT` + `BEFAS/EMK` + `BYF`):** Investment funds, pension (BES) funds, and ETFs with automatic fund-type detection (`YAT → EMK → BYF`).
- **Zero Silent Truncation:** Automatically chunks ranges into ≤28-day windows and paginates `basSira`/`bitSira` (default page size `50,000`) so all-fund queries never drop rows.
- **Rich Endpoints Beyond Prices:** Instant snapshots (`fetch_overview`), detailed SPK risk/valor/commission/ISIN profiles (`fetch_details`), standalone portfolio allocations (`fetch_allocations`), umbrella fund types (`fetch_fund_types`), and founder lists (`fetch_founders`).
- **Production & Daemon Ready:** Configurable `max_retries`, `sleep_on_rate_limit`, `before_request` hook for external rate-limiters, and thread-safe discovery caching.
- **Strictly Typed & LLM-Ready:** Frozen Pydantic v2 models, `mypy --strict`, PEP 561 `py.typed`, plus a dedicated [LLM_USAGE.md](LLM_USAGE.md) for AI coding assistants.

---

## Installation

```bash
pip install tefas-client
```

Or with `uv` / `poetry`:

```bash
uv add tefas-client
# or
poetry add tefas-client
```

Requires **Python 3.10+**.

---

## Quick Start

```python
from datetime import date, timedelta
from tefas_client import Tefas

end = date.today()
start = end - timedelta(days=7)

with Tefas() as tefas:
    # 1. Historical NAV, AUM, and investor count
    funds = tefas.fetch("AFT", start_date=start, end_date=end)
    latest = funds["AFT"].latest()
    print(f"{funds['AFT'].title}: {latest.price} TL ({latest.date})")

    # 2. Instant snapshot (daily return, category rank, market share)
    ov = tefas.fetch_overview("IPB")
    print(f"{ov.code}: {ov.price} TL | Rank {ov.category_rank}/{ov.category_fund_count}")

    # 3. Detailed fund profile (SPK risk 1–7, buy/sell valor, TEFAS status, ISIN)
    details = tefas.fetch_details("TLY")
    print(f"Risk: {details.risk_value}/7 | Valor: T+{details.buy_valor}/T+{details.sell_valor}")
```

More runnable scripts live in [`examples/`](examples/):
- [`examples/basic_usage.py`](examples/basic_usage.py) — prices, snapshot, and risk/valor profile
- [`examples/befas_and_allocations.py`](examples/befas_and_allocations.py) — BEFAS (`EMK`) funds & single-request bulk allocations
- [`examples/pandas_analysis.py`](examples/pandas_analysis.py) — multi-fund Pandas DataFrame & return table

---

## Common Recipes

### Portfolio Allocations Only (All Funds in 1 Request)

Use `fetch_allocations()` when you only need asset-class breakdowns (`hs`, `yhs`, `km`, `dt`, `r`, …) without issuing price (`INFO_URL`) requests:

```python
from datetime import date, timedelta
from tefas_client import Tefas

target = date.today() - timedelta(days=1)

with Tefas() as tefas:
    # Latest allocation for ALL ~1,900+ YAT funds in a single request
    allocs = tefas.fetch_allocations(start_date=target, end_date=target, fund_type="YAT")
    aft_alloc = allocs["AFT"][-1]
    for code, pct in sorted(aft_alloc.assets.items(), key=lambda x: x[1], reverse=True)[:5]:
        print(f"{aft_alloc.asset_names[code]} ({code}): %{pct:.2f}")
```

### BEFAS (BES / Pension) & Filtered Discovery

```python
from datetime import date
from tefas_client import Tefas

with Tefas() as tefas:
    types = tefas.fetch_fund_types("YAT")      # e.g. 104 = Hisse Senedi Şemsiye Fonu
    founders = tefas.fetch_founders("YAT")     # e.g. "IPO" = İş Portföy

    # Filter by umbrella type and founder
    equity_funds = tefas.fetch(
        fund_type="YAT",
        umbrella_type=104,
        founder_code="IPO",
        start_date=date(2025, 2, 1),
        end_date=date(2025, 2, 28),
    )

    # All BEFAS / BES pension funds
    bes_funds = tefas.fetch(fund_type="EMK", start_date=date(2025, 2, 28), end_date=date(2025, 2, 28))
```

### English Responses (`lang="EN"`)

```python
from tefas_client import Tefas

with Tefas(lang="EN") as tefas:
    ov = tefas.fetch_overview("IPB")
    print(ov.category)  # English category name
```

### Using with an External Rate-Limiter / Daemon

```python
from tefas_client import Tefas, RateLimitError

def my_rate_gate() -> None:
    ...  # acquire token from your central rate-limiter

with Tefas(
    max_retries=2,
    sleep_on_rate_limit=False,   # raise RateLimitError immediately instead of sleeping 48s
    before_request=my_rate_gate, # invoked before every HTTP POST
    jitter=(0.0, 0.0),           # disable built-in jitter when using an external gate
) as tefas:
    try:
        funds = tefas.fetch("AFT", fund_type="YAT")
    except RateLimitError as exc:
        print(f"Retry after {exc.retry_after}s")
```

---

## API Reference

### `Tefas(timeout=30.0, lang="TR", *, max_retries=3, sleep_on_rate_limit=True, before_request=None, jitter=None)`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `timeout` | `float` | `30.0` | Per-request HTTP timeout in seconds |
| `lang` | `str` | `"TR"` | Response language: `"TR"` or `"EN"` |
| `max_retries` | `int` | `3` | Maximum HTTP attempts per request |
| `sleep_on_rate_limit` | `bool` | `True` | When `False`, raises `RateLimitError` immediately on HTTP 429 |
| `before_request` | `Callable[[], None] \| None` | `None` | Callback invoked immediately before each HTTP POST |
| `jitter` | `tuple[float, float] \| None` | `None` | Optional pre-request `(min_s, max_s)` jitter override |

### Methods

| Method | Returns | Description |
|--------|---------|-------------|
| `fetch(fund_code="", *, start_date=None, end_date=None, include_allocation=False, fund_type=None, umbrella_type=None, founder_code=None)` | `dict[str, Fund]` | Historical NAV, AUM, shares, investor count (and optional allocations). Auto-chunks (≤28d), auto-paginates (`basSira`/`bitSira`), and smart-probes multi-chunk auto-detect. |
| `fetch_allocations(fund_code="", *, start_date=None, end_date=None, fund_type=None, umbrella_type=None, founder_code=None)` | `dict[str, list[Allocation]]` | Portfolio asset-class breakdowns only (no `INFO_URL` price request). |
| `fetch_overview(fund_code)` | `FundOverview` | Instant snapshot: latest price, daily return, category rank, market share, investor count. |
| `fetch_details(fund_code)` | `FundDetails` | Detailed profile: `isin_code`, `risk_value` (1–7), `buy_valor`/`sell_valor`, `tefas_status`, `entry_commission`/`exit_commission`, `interest_content`, `start_time`/`end_time`, `kap_link`. |
| `fetch_fund_types(fund_type="YAT", *, refresh=False)` | `list[UmbrellaFundType]` | Umbrella fund category codes & names (cached per instance, thread-safe). |
| `fetch_founders(fund_type="YAT", *, refresh=False)` | `list[Founder]` | Founder institution codes & names (cached per instance, thread-safe). |

### Core Data Models

- **`Fund`**: `code`, `title`, `history: list[History]`, `latest() -> History`
- **`History`**: `date`, `price`, `market_cap`, `number_of_shares`, `number_of_investors`, `exchange_bulletin_price`, `allocation: Allocation | None`
- **`Allocation`**: `date`, `assets: dict[str, float]` (e.g. `{"yhs": 94.5, "r": 5.5}`), `asset_names: dict[str, str]` (e.g. `{"yhs": "Yabanci Hisse Senedi"}`)
- **`FundOverview`**: `code`, `title`, `price`, `daily_return`, `shares`, `market_cap`, `category`, `category_rank`, `category_fund_count`, `number_of_investors`, `market_share`
- **`FundDetails`**: `code`, `title`, `isin_code`, `risk_value`, `buy_valor`, `sell_valor`, `tefas_status`, `min_buy_amount`, `max_buy_amount`, `min_sell_amount`, `max_sell_amount`, `entry_commission`, `exit_commission`, `interest_content`, `start_time`, `end_time`, `kap_link`

### Exceptions

All exceptions inherit from `TefasError`:
- `RateLimitError` (with `.retry_after: float | None`)
- `EmptyResponseError`
- `TefasError`

---

## Using with AI / LLMs & Ecosystem

- **LLM Coding Guide:** Point Cursor, Claude, or Copilot to [`LLM_USAGE.md`](LLM_USAGE.md) for canonical snippets, exact field names, and TEFAS rate-limit rules.
- **Turkish Capital Markets Ecosystem:**
  - [`kap-client`](https://github.com/semudu/kap-client) — Type-safe Python client for KAP (Kamuyu Aydınlatma Platformu) company & fund disclosures.
  - [`fon-mcp`](https://github.com/semudu/fon-mcp) — Local MCP server combining `tefas-client` + `kap-client` + DuckDB analytics so LLMs can directly query Turkish funds.

---

## Known TEFAS API Constraints

| Constraint | Behavior in `tefas-client` |
|---|---|
| **Rate limit (~6 req/min)** | Built-in jitter + exponential backoff on 429 (or `sleep_on_rate_limit=False` for custom control). Prefer `fund_code=""` bulk queries over per-fund loops. |
| **~28-day window** | Automatically split into ≤28-day chunks. |
| **Row pagination (`bitSira`)** | Automatically paginated with `50,000` page size so bulk queries never truncate. |
| **Weekends & holidays** | Weekend dates snap back to Friday automatically. |
| **WAF / datacenter IPs** | Datacenter IPs (AWS/GCP/Azure) may receive HTTP 403/503 from TEFAS WAF; use a residential IP. |

---

## Contributing & License

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for local setup (`uv`, `pytest`, `ruff`, `mypy --strict`).

Licensed under the [MIT License](LICENSE).
