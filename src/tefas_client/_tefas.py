"""Public facade: ``Tefas`` class.

Typical usage::

    from tefas_client import Tefas

    # Standalone — each fetch opens its own connection
    tefas = Tefas()
    funds = tefas.fetch("AAK", start_date=date(2024, 1, 1), end_date=date(2024, 3, 31))
    print(funds["AAK"].latest().price)

    # Multiple codes at once
    funds = tefas.fetch(["AAK", "TLY"], start_date=date(2024, 1, 1))

    # Allocations only (no INFO_URL request)
    allocs = tefas.fetch_allocations(start_date=date(2024, 2, 1), end_date=date(2024, 2, 1))

    # Context manager — connection shared across calls
    with Tefas() as tefas:
        aak = tefas.fetch("AAK", start_date=date(2024, 2, 1))
        hhy = tefas.fetch("HHY", start_date=date(2024, 2, 1))
"""

from __future__ import annotations

import logging
import threading
import warnings
from collections.abc import Callable
from datetime import date
from typing import Any, Literal

from ._client import TefasHttpClient
from ._endpoints import (
    ALLOCATION_URL,
    DEFAULT_PAGE_SIZE,
    FUND_FOUNDERS_URL,
    FUND_OVERVIEW_URL,
    FUND_PROFILE_URL,
    FUND_TYPES_URL,
    INFO_URL,
    AllocationRow,
    FounderRow,
    FundOverviewRow,
    FundProfileRow,
    FundTypeRow,
    InfoRow,
    RequestBody,
)
from ._models import (
    Allocation,
    Founder,
    Fund,
    FundDetails,
    FundOverview,
    History,
    UmbrellaFundType,
)
from ._utils import chunk_date_range, dedupe, nearest_weekday

logger = logging.getLogger(__name__)

FundType = Literal["YAT", "EMK", "BYF"]

# Auto-detect probe order when fund_type is not specified
_AUTO_DETECT_ORDER: list[FundType] = ["YAT", "EMK", "BYF"]

# Pagination defaults (patchable in unit tests)
_PAGE_SIZE: int = DEFAULT_PAGE_SIZE
_MAX_PAGES: int = 20


class Tefas:
    """High-level client for the TEFAS fund data API.

    Can be used standalone or as a context manager for connection sharing::

        with Tefas() as tefas:
            aak = tefas.fetch("AAK", ...)
            hhy = tefas.fetch("HHY", ...)   # reuses same connection

    Parameters
    ----------
    timeout:
        Per-request timeout in seconds.
    lang:
        Response language. ``"TR"`` (default) or ``"EN"``. Applied to all
        requests made by this instance.
    max_retries:
        Maximum HTTP attempts per request (default ``3``).
    sleep_on_rate_limit:
        When ``True`` (default), sleeps and retries on HTTP 429. When
        ``False``, raises :class:`RateLimitError` immediately so external
        schedulers/rate-limiters can handle back-off.
    before_request:
        Optional callback invoked immediately before each HTTP POST attempt
        (e.g. to plug in an external priority rate-limiter).
    jitter:
        Optional ``(min_s, max_s)`` pre-request jitter override. Pass
        ``(0.0, 0.0)`` when using an external rate-limiter.
    """

    def __init__(
        self,
        timeout: float = 30.0,
        lang: str = "TR",
        *,
        max_retries: int = 3,
        sleep_on_rate_limit: bool = True,
        before_request: Callable[[], None] | None = None,
        jitter: tuple[float, float] | None = None,
    ) -> None:
        self._timeout = timeout
        self._lang = lang.upper()
        self._max_retries = max_retries
        self._sleep_on_rate_limit = sleep_on_rate_limit
        self._before_request = before_request
        self._jitter = jitter
        self._client: TefasHttpClient | None = None
        self._cache_lock = threading.RLock()
        self._fund_types_cache: dict[str, list[UmbrellaFundType]] = {}
        self._founders_cache: dict[str, list[Founder]] = {}

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def _make_client(self) -> TefasHttpClient:
        return TefasHttpClient(
            timeout=self._timeout,
            max_retries=self._max_retries,
            sleep_on_rate_limit=self._sleep_on_rate_limit,
            before_request=self._before_request,
            jitter=self._jitter,
        )

    def __enter__(self) -> Tefas:
        self._client = self._make_client()
        self._client.__enter__()
        return self

    def __exit__(self, *args: object) -> None:
        if self._client is not None:
            self._client.__exit__(*args)
            self._client = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def fetch(
        self,
        fund_code: str | list[str] = "",
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        include_allocation: bool = False,
        fund_type: FundType | None = None,
        umbrella_type: int | None = None,
        founder_code: str | None = None,
    ) -> dict[str, Fund]:
        """Fetch fund history for *fund_code* (or all funds when empty).

        Large date ranges are transparently split into ≤28-day chunks and
        paginated via ``basSira``/``bitSira`` so bulk queries never silently
        truncate results.  Duplicate rows across chunks/pages are deduplicated
        by ``(fund_code, date)``.
        """
        start, end = self._resolve_dates(start_date, end_date)
        codes: list[str] = [fund_code] if isinstance(fund_code, str) else list(fund_code)

        if self._client is not None:
            return self._fetch_all(
                self._client,
                codes,
                start,
                end,
                include_allocation,
                fund_type,
                umbrella_type,
                founder_code,
            )
        with self._make_client() as client:
            return self._fetch_all(
                client,
                codes,
                start,
                end,
                include_allocation,
                fund_type,
                umbrella_type,
                founder_code,
            )

    def fetch_allocations(
        self,
        fund_code: str | list[str] = "",
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        fund_type: FundType | None = None,
        umbrella_type: int | None = None,
        founder_code: str | None = None,
    ) -> dict[str, list[Allocation]]:
        """Fetch portfolio allocations only (without requesting INFO_URL).

        Returns a mapping of uppercase fund code → chronologically sorted
        ``list[Allocation]``.  Uses automatic chunking and pagination.
        """
        start, end = self._resolve_dates(start_date, end_date)
        codes: list[str] = [fund_code] if isinstance(fund_code, str) else list(fund_code)

        if self._client is not None:
            return self._fetch_allocations_all(
                self._client,
                codes,
                start,
                end,
                fund_type,
                umbrella_type,
                founder_code,
            )
        with self._make_client() as client:
            return self._fetch_allocations_all(
                client,
                codes,
                start,
                end,
                fund_type,
                umbrella_type,
                founder_code,
            )

    def fetch_overview(self, fund_code: str) -> FundOverview:
        """Fetch an instant snapshot of a single fund (fonBilgiGetir)."""
        body = RequestBody(fonKodu=fund_code.strip().upper(), dil=self._lang)
        if self._client is not None:
            rows = self._client.post(FUND_OVERVIEW_URL, body, raise_on_empty=True)
        else:
            with self._make_client() as client:
                rows = client.post(FUND_OVERVIEW_URL, body, raise_on_empty=True)

        row = FundOverviewRow.model_validate(rows[0])
        return FundOverview.from_row(row)

    def fetch_details(self, fund_code: str) -> FundDetails:
        """Fetch detailed fund profile (ISIN, valor periods, risk value) (fonProfilBilgiGetir)."""
        body = RequestBody(fonKodu=fund_code.strip().upper(), dil=self._lang)
        if self._client is not None:
            rows = self._client.post(FUND_PROFILE_URL, body, raise_on_empty=True)
        else:
            with self._make_client() as client:
                rows = client.post(FUND_PROFILE_URL, body, raise_on_empty=True)

        row = FundProfileRow.model_validate(rows[0])
        return FundDetails.from_row(row)

    def fetch_fund_types(
        self, fund_type: FundType = "YAT", *, refresh: bool = False
    ) -> list[UmbrellaFundType]:
        """List umbrella fund types (fonTurGetir), cached per instance."""
        if not refresh:
            with self._cache_lock:
                cached = self._fund_types_cache.get(fund_type)
                if cached is not None:
                    return cached

        body = RequestBody(fonTipi=fund_type, dil=self._lang)
        if self._client is not None:
            rows = self._client.post(FUND_TYPES_URL, body)
        else:
            with self._make_client() as client:
                rows = client.post(FUND_TYPES_URL, body)

        result: list[UmbrellaFundType] = []
        for raw in rows:
            try:
                result.append(UmbrellaFundType.from_row(FundTypeRow.model_validate(raw)))
            except Exception:
                logger.debug("Skipping malformed fund type row: %s", raw)
        with self._cache_lock:
            self._fund_types_cache[fund_type] = result
        return result

    def fetch_founders(
        self, fund_type: FundType = "YAT", *, refresh: bool = False
    ) -> list[Founder]:
        """List founder institutions (fonKurucuGetir), cached per instance."""
        if not refresh:
            with self._cache_lock:
                cached = self._founders_cache.get(fund_type)
                if cached is not None:
                    return cached

        body = RequestBody(fonTipi=fund_type, dil=self._lang)
        if self._client is not None:
            rows = self._client.post(FUND_FOUNDERS_URL, body)
        else:
            with self._make_client() as client:
                rows = client.post(FUND_FOUNDERS_URL, body)

        result: list[Founder] = []
        for raw in rows:
            try:
                result.append(Founder.from_row(FounderRow.model_validate(raw)))
            except Exception:
                logger.debug("Skipping malformed founder row: %s", raw)
        with self._cache_lock:
            self._founders_cache[fund_type] = result
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_dates(start_date: date | None, end_date: date | None) -> tuple[date, date]:
        end_raw = end_date or date.today()
        start_raw = start_date or end_raw

        end = nearest_weekday(end_raw)
        start = nearest_weekday(start_raw)

        if end_date is not None and end != end_raw:
            warnings.warn(
                f"end_date {end_raw} is a weekend; adjusted to {end}",
                UserWarning,
                stacklevel=3,
            )
        if start_date is not None and start != start_raw:
            warnings.warn(
                f"start_date {start_raw} is a weekend; adjusted to {start}",
                UserWarning,
                stacklevel=3,
            )
        return start, end

    def _post_paginated(
        self, client: TefasHttpClient, url: str, body: RequestBody
    ) -> list[dict[str, Any]]:
        """POST with automatic basSira/bitSira pagination so bulk queries never truncate."""
        page_size = _PAGE_SIZE
        bas = 1
        all_rows: list[dict[str, Any]] = []
        for _ in range(_MAX_PAGES):
            page_body = body.model_copy(update={"basSira": bas, "bitSira": bas + page_size - 1})
            batch = client.post(url, page_body)
            all_rows.extend(batch)
            if len(batch) < page_size:
                break
            bas += page_size
        return all_rows

    def _fetch_all(
        self,
        client: TefasHttpClient,
        codes: list[str],
        start: date,
        end: date,
        include_allocation: bool,
        fund_type: FundType | None,
        umbrella_type: int | None,
        founder_code: str | None,
    ) -> dict[str, Fund]:
        result: dict[str, Fund] = {}
        for code in codes:
            result.update(
                self._fetch_one(
                    client,
                    code,
                    start,
                    end,
                    include_allocation,
                    fund_type,
                    umbrella_type,
                    founder_code,
                )
            )
        return result

    def _fetch_one(
        self,
        client: TefasHttpClient,
        fund_code: str,
        start: date,
        end: date,
        include_allocation: bool,
        fund_type: FundType | None,
        umbrella_type: int | None,
        founder_code: str | None,
    ) -> dict[str, Fund]:
        normalized = fund_code.strip().upper() or None
        chunks = chunk_date_range(start, end)

        if fund_type is not None:
            info_rows, alloc_rows = self._fetch_chunks_list(
                client,
                normalized,
                fund_type,
                chunks,
                include_allocation,
                umbrella_type,
                founder_code,
            )
            return self._build_funds(info_rows, alloc_rows)

        if normalized is None:
            # All-funds query without explicit type → default to YAT
            info_rows, alloc_rows = self._fetch_chunks_list(
                client,
                None,
                "YAT",
                chunks,
                include_allocation,
                umbrella_type,
                founder_code,
            )
            return self._build_funds(info_rows, alloc_rows)

        # Single-chunk auto-detect
        if len(chunks) <= 1:
            for candidate in _AUTO_DETECT_ORDER:
                info_rows, alloc_rows = self._fetch_chunks_list(
                    client,
                    normalized,
                    candidate,
                    chunks,
                    include_allocation,
                    umbrella_type,
                    founder_code,
                )
                if info_rows:
                    logger.debug("Auto-detected fund type %s for %s", candidate, normalized)
                    return self._build_funds(info_rows, alloc_rows)
                logger.debug("No %s results for %s; trying next type", candidate, normalized)
            return {}

        # Multi-chunk auto-detect: probe only the latest chunk first
        for candidate in _AUTO_DETECT_ORDER:
            probe_info, probe_alloc = self._fetch_chunks_list(
                client,
                normalized,
                candidate,
                [chunks[-1]],
                include_allocation,
                umbrella_type,
                founder_code,
            )
            if probe_info:
                logger.debug("Auto-detected fund type %s for %s", candidate, normalized)
                rest_info, rest_alloc = self._fetch_chunks_list(
                    client,
                    normalized,
                    candidate,
                    chunks[:-1],
                    include_allocation,
                    umbrella_type,
                    founder_code,
                )
                return self._build_funds(
                    dedupe(probe_info + rest_info, key=lambda r: (r.fonKodu, r.tarih)),
                    dedupe(probe_alloc + rest_alloc, key=lambda r: (r.fonKodu, r.tarih)),
                )

        # Fallback for liquidated funds present at start of range but not end
        for candidate in _AUTO_DETECT_ORDER:
            probe_info, probe_alloc = self._fetch_chunks_list(
                client,
                normalized,
                candidate,
                [chunks[0]],
                include_allocation,
                umbrella_type,
                founder_code,
            )
            if probe_info:
                logger.debug("Auto-detected liquidated fund type %s for %s", candidate, normalized)
                mid_chunks = chunks[1:-1]
                if mid_chunks:
                    mid_info, mid_alloc = self._fetch_chunks_list(
                        client,
                        normalized,
                        candidate,
                        mid_chunks,
                        include_allocation,
                        umbrella_type,
                        founder_code,
                    )
                else:
                    mid_info, mid_alloc = [], []
                return self._build_funds(
                    dedupe(probe_info + mid_info, key=lambda r: (r.fonKodu, r.tarih)),
                    dedupe(probe_alloc + mid_alloc, key=lambda r: (r.fonKodu, r.tarih)),
                )

        return {}

    def _fetch_chunks_list(
        self,
        client: TefasHttpClient,
        fund_code: str | None,
        fund_type: FundType,
        chunks: list[tuple[date, date]],
        include_allocation: bool,
        umbrella_type: int | None,
        founder_code: str | None,
    ) -> tuple[list[InfoRow], list[AllocationRow]]:
        info_rows: list[InfoRow] = []
        alloc_rows: list[AllocationRow] = []

        for chunk_start, chunk_end in chunks:
            body = RequestBody(
                fonTipi=fund_type,
                fonKodu=fund_code,
                basTarih=RequestBody.format_date(chunk_start),
                bitTarih=RequestBody.format_date(chunk_end),
                sfonTurKod=umbrella_type,
                kurucuKod=founder_code,
                dil=self._lang,
            )
            raw_info = self._post_paginated(client, INFO_URL, body)
            for row in raw_info:
                try:
                    info_rows.append(InfoRow.model_validate(row))
                except Exception:
                    logger.debug("Skipping malformed info row: %s", row)

            if include_allocation:
                raw_alloc = self._post_paginated(client, ALLOCATION_URL, body)
                for row in raw_alloc:
                    try:
                        alloc_rows.append(AllocationRow.model_validate(row))
                    except Exception:
                        logger.debug("Skipping malformed allocation row: %s", row)

        return (
            dedupe(info_rows, key=lambda r: (r.fonKodu, r.tarih)),
            dedupe(alloc_rows, key=lambda r: (r.fonKodu, r.tarih)),
        )

    def _fetch_allocations_all(
        self,
        client: TefasHttpClient,
        codes: list[str],
        start: date,
        end: date,
        fund_type: FundType | None,
        umbrella_type: int | None,
        founder_code: str | None,
    ) -> dict[str, list[Allocation]]:
        result: dict[str, list[Allocation]] = {}
        for code in codes:
            result.update(
                self._fetch_allocations_one(
                    client, code, start, end, fund_type, umbrella_type, founder_code
                )
            )
        return result

    def _fetch_allocations_one(
        self,
        client: TefasHttpClient,
        fund_code: str,
        start: date,
        end: date,
        fund_type: FundType | None,
        umbrella_type: int | None,
        founder_code: str | None,
    ) -> dict[str, list[Allocation]]:
        normalized = fund_code.strip().upper() or None
        chunks = chunk_date_range(start, end)

        if fund_type is not None:
            rows = self._fetch_alloc_chunks_list(
                client, normalized, fund_type, chunks, umbrella_type, founder_code
            )
            return self._build_allocations(rows)

        if normalized is None:
            rows = self._fetch_alloc_chunks_list(
                client, None, "YAT", chunks, umbrella_type, founder_code
            )
            return self._build_allocations(rows)

        if len(chunks) <= 1:
            for candidate in _AUTO_DETECT_ORDER:
                rows = self._fetch_alloc_chunks_list(
                    client, normalized, candidate, chunks, umbrella_type, founder_code
                )
                if rows:
                    return self._build_allocations(rows)
            return {}

        for candidate in _AUTO_DETECT_ORDER:
            probe_rows = self._fetch_alloc_chunks_list(
                client, normalized, candidate, [chunks[-1]], umbrella_type, founder_code
            )
            if probe_rows:
                rest_rows = self._fetch_alloc_chunks_list(
                    client, normalized, candidate, chunks[:-1], umbrella_type, founder_code
                )
                return self._build_allocations(
                    dedupe(probe_rows + rest_rows, key=lambda r: (r.fonKodu, r.tarih))
                )

        for candidate in _AUTO_DETECT_ORDER:
            probe_rows = self._fetch_alloc_chunks_list(
                client, normalized, candidate, [chunks[0]], umbrella_type, founder_code
            )
            if probe_rows:
                mid_chunks = chunks[1:-1]
                mid_rows = (
                    self._fetch_alloc_chunks_list(
                        client, normalized, candidate, mid_chunks, umbrella_type, founder_code
                    )
                    if mid_chunks
                    else []
                )
                return self._build_allocations(
                    dedupe(probe_rows + mid_rows, key=lambda r: (r.fonKodu, r.tarih))
                )

        return {}

    def _fetch_alloc_chunks_list(
        self,
        client: TefasHttpClient,
        fund_code: str | None,
        fund_type: FundType,
        chunks: list[tuple[date, date]],
        umbrella_type: int | None,
        founder_code: str | None,
    ) -> list[AllocationRow]:
        alloc_rows: list[AllocationRow] = []
        for chunk_start, chunk_end in chunks:
            body = RequestBody(
                fonTipi=fund_type,
                fonKodu=fund_code,
                basTarih=RequestBody.format_date(chunk_start),
                bitTarih=RequestBody.format_date(chunk_end),
                sfonTurKod=umbrella_type,
                kurucuKod=founder_code,
                dil=self._lang,
            )
            raw_alloc = self._post_paginated(client, ALLOCATION_URL, body)
            for row in raw_alloc:
                try:
                    alloc_rows.append(AllocationRow.model_validate(row))
                except Exception:
                    logger.debug("Skipping malformed allocation row: %s", row)
        return dedupe(alloc_rows, key=lambda r: (r.fonKodu, r.tarih))

    @staticmethod
    def _build_funds(
        info_rows: list[InfoRow],
        alloc_rows: list[AllocationRow],
    ) -> dict[str, Fund]:
        alloc_map: dict[tuple[str, str], AllocationRow] = {
            (r.fonKodu, r.tarih): r for r in alloc_rows
        }
        grouped: dict[str, list[InfoRow]] = {}
        for row in info_rows:
            grouped.setdefault(row.fonKodu, []).append(row)

        return {
            code: Fund(
                code=code,
                title=rows[0].fonUnvan,
                history=[
                    History.from_row(r, alloc_map.get((r.fonKodu, r.tarih)))
                    for r in sorted(rows, key=lambda r: r.tarih)
                ],
            )
            for code, rows in grouped.items()
        }

    @staticmethod
    def _build_allocations(alloc_rows: list[AllocationRow]) -> dict[str, list[Allocation]]:
        grouped: dict[str, list[Allocation]] = {}
        for row in alloc_rows:
            code = row.fonKodu.strip().upper()
            grouped.setdefault(code, []).append(Allocation.from_row(row))
        return {code: sorted(items, key=lambda a: a.date) for code, items in grouped.items()}
