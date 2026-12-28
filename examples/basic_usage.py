"""Basic usage: price history, instant snapshot, and fund profile details."""

from __future__ import annotations

from datetime import date, timedelta

from tefas_client import Tefas


def main() -> None:
    end = date.today()
    start = end - timedelta(days=14)

    with Tefas() as tefas:
        # 1. Instant snapshot (price, daily return, category rank, market share)
        overview = tefas.fetch_overview("AFT")
        print(f"{overview.code} — {overview.title}")
        print(
            f"  Fiyat: {overview.price} TL | Günlük: {overview.daily_return}% | "
            f"Kategori Sırası: {overview.category_rank}/{overview.category_fund_count}"
        )

        # 2. Detailed profile (ISIN, SPK risk 1–7, buy/sell valor, TEFAS trading status)
        details = tefas.fetch_details("AFT")
        print(
            f"  ISIN: {details.isin_code} | Risk: {details.risk_value}/7 | "
            f"Alış/Satış Valör: T+{details.buy_valor}/T+{details.sell_valor} | "
            f"Durum: {details.tefas_status}"
        )

        # 3. Historical NAV time-series
        funds = tefas.fetch("AFT", start_date=start, end_date=end, fund_type="YAT")
        for h in funds["AFT"].history[-5:]:
            print(f"  {h.date}: {h.price:.6f} TL (Yatırımcı: {h.number_of_investors})")


if __name__ == "__main__":
    main()
