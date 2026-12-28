"""BEFAS (BES/EMK) funds and bulk portfolio allocations in a single request."""

from __future__ import annotations

from datetime import date, timedelta

from tefas_client import Tefas


def main() -> None:
    target = date.today() - timedelta(days=1)

    with Tefas() as tefas:
        # 1. Fetch latest portfolio allocations for ALL YAT funds in one request
        allocs = tefas.fetch_allocations(start_date=target, end_date=target, fund_type="YAT")
        print(f"Toplam dağılım verisi çekilen YAT fonu: {len(allocs)}")

        # Find top 10 funds with highest foreign equity ("yhs") weight
        ranked: list[tuple[str, float]] = []
        for code, items in allocs.items():
            yhs_pct = items[-1].assets.get("yhs", 0.0)
            if yhs_pct > 0:
                ranked.append((code, yhs_pct))
        ranked.sort(key=lambda x: x[1], reverse=True)

        print("\nYabancı hisse (yhs) ağırlığı en yüksek ilk 10 fon:")
        for code, pct in ranked[:10]:
            print(f"  {code:6s}: %{pct:.2f}")

        # 2. Fetch BEFAS / BES pension funds (fund_type="EMK")
        emk_funds = tefas.fetch(start_date=target, end_date=target, fund_type="EMK")
        print(f"\nToplam BEFAS (EMK) fonu: {len(emk_funds)}")


if __name__ == "__main__":
    main()
