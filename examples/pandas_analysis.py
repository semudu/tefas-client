"""Export multi-fund TEFAS price history to a Pandas DataFrame."""

from __future__ import annotations

from datetime import date, timedelta

from tefas_client import Tefas


def main() -> None:
    import pandas as pd

    end = date.today()
    start = end - timedelta(days=30)
    codes = ["AFT", "IPB", "TI2"]

    with Tefas() as tefas:
        funds = tefas.fetch(codes, start_date=start, end_date=end, fund_type="YAT")

    rows = [
        {
            "fund_code": code,
            "date": h.date,
            "price": h.price,
            "market_cap": h.market_cap,
            "investors": h.number_of_investors,
        }
        for code, fund in funds.items()
        for h in fund.history
    ]
    df = pd.DataFrame(rows)
    if df.empty:
        print("Veri bulunamadı.")
        return

    pivot = df.pivot(index="date", columns="fund_code", values="price").sort_index()
    returns_pct = (pivot.iloc[-1] / pivot.iloc[0] - 1) * 100
    print("Son 30 günlük getiri (%):")
    print(returns_pct.round(2).to_string())


if __name__ == "__main__":
    main()
