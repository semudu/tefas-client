# tefas-client 🇹🇷

> 🇬🇧 **[English Documentation (README.md)](README.md)** | 🇹🇷 **Türkçe** | 🤖 **[LLM Kullanım Rehberi (LLM_USAGE.md)](LLM_USAGE.md)**

**tefas-client**, [TEFAS](https://www.tefas.gov.tr) ve **BEFAS** (Türkiye Elektronik Fon Alım Satım Platformu) verilerini çekmek için geliştirilmiş, modern ve tip güvenli bir Python istemcisidir.

**Yatırım Fonları (`YAT`)**, **BES / Emeklilik Fonları (`EMK`)** ve **Borsa Yatırım Fonları (`BYF`)** için **2024 sonrası yeni TEFAS JSON API** yapısına tam uyumludur.

---

## Neden `tefas-client`?

- **Yeni TEFAS API Uyumlu:** Eski kırık HTML scraper'lar yerine doğrudan güncel `tefas.gov.tr/api/funds/` JSON uçlarına bağlanır.
- **TEFAS + BEFAS + BYF Tam Destek:** Fon tipi belirtilmeden tek fon sorgulandığında `YAT → EMK → BYF` otomatik tespit eder (çoklu tarih aralığında önce son parçayı deneyerek gereksiz istekleri önler).
- **Sıfır Sessiz Veri Kaybı:** Uzun tarih aralıklarını otomatik ≤28 günlük parçalara böler ve `basSira`/`bitSira` sayfalamasıyla (varsayılan sayfa boyutu `50.000`) toplu sorgularda satır kesilmesini engeller.
- **Sadece Fiyat Değil, Zengin Fon Verisi:**
  - `fetch()` — NAV fiyat geçmişi, portföy büyüklüğü (AUM), pay adedi, yatırımcı sayısı
  - `fetch_allocations()` — Fiyat isteği atmadan doğrudan portföy varlık dağılımı (tüm ~1.900 YAT fonu **tek istekte ~1.5 sn**)
  - `fetch_overview()` — Güncel anlık görünüm (günlük getiri, kategori sırası, pazar payı)
  - `fetch_details()` — **SPK risk değeri (1–7)**, alış/satış **valörü**, **TEFAS'ta işlem durumu**, ISIN, komisyon, **katılım/faiz içeriği**, işlem saatleri ve KAP linki
  - `fetch_fund_types()` & `fetch_founders()` — Şemsiye fon türleri ve kurucu kurumlar
- **Servis & Daemon Dostu:** `sleep_on_rate_limit=False`, `max_retries`, `before_request` callback'i ve `jitter` ayarlarıyla harici rate-limiter ve uzun ömürlü arka plan servislerine doğrudan entegre olur.
- **Tip Güvenli & LLM-Ready:** Pydantic v2 modelleri, `mypy --strict`, PEP 561 `py.typed` ve AI asistanları için [LLM_USAGE.md](LLM_USAGE.md).

---

## Kurulum

```bash
pip install tefas-client
```

veya `uv` / `poetry` ile:

```bash
uv add tefas-client
# veya
poetry add tefas-client
```

Gereksinim: **Python 3.10+** (yalnızca `httpx` ve `pydantic` bağımlılığı).

---

## Hızlı Başlangıç

```python
from datetime import date, timedelta
from tefas_client import Tefas

bitis = date.today()
baslangic = bitis - timedelta(days=14)

with Tefas() as tefas:
    # 1. Fiyat geçmişi
    fonlar = tefas.fetch("AFT", start_date=baslangic, end_date=bitis)
    son = fonlar["AFT"].latest()
    print(f"{fonlar['AFT'].title}: {son.price:.6f} TL ({son.date})")

    # 2. Anlık görünüm (günlük getiri, kategori sıralaması, pazar payı)
    ozet = tefas.fetch_overview("IPB")
    print(f"{ozet.code}: {ozet.price} TL | Sıra: {ozet.category_rank}/{ozet.category_fund_count}")

    # 3. Detaylı fon profili (risk değeri, valör, TEFAS durumu, ISIN)
    detay = tefas.fetch_details("TLY")
    print(
        f"ISIN: {detay.isin_code} | Risk: {detay.risk_value}/7 | "
        f"Valör: T+{detay.buy_valor}/T+{detay.sell_valor} | {detay.tefas_status}"
    )
```

Çalıştırılabilir tüm örnekler [`examples/`](examples/) klasöründe:
- [`examples/basic_usage.py`](examples/basic_usage.py) — Fiyat, snapshot ve risk/valör profili
- [`examples/befas_and_allocations.py`](examples/befas_and_allocations.py) — BEFAS (`EMK`) fonları ve tek istekte tüm fon dağılımları
- [`examples/pandas_analysis.py`](examples/pandas_analysis.py) — Pandas DataFrame ve getiri tablosu

---

## Sık Kullanılan Senaryolar

### Tek İstekte Tüm Yatırım Fonlarının Son Portföy Dağılımı

```python
from datetime import date, timedelta
from tefas_client import Tefas

hedef = date.today() - timedelta(days=1)

with Tefas() as tefas:
    dagilimlar = tefas.fetch_allocations(start_date=hedef, end_date=hedef, fund_type="YAT")
    aft = dagilimlar["AFT"][-1]
    for kod, oran in sorted(aft.assets.items(), key=lambda x: x[1], reverse=True)[:5]:
        print(f"{aft.asset_names[kod]} ({kod}): %{oran:.2f}")
```

### BEFAS (BES / Emeklilik Fonları) ve Şemsiye/Kurucu Filtresi

```python
from datetime import date
from tefas_client import Tefas

with Tefas() as tefas:
    # Şemsiye türleri ve kurucu kodları
    turler = tefas.fetch_fund_types("YAT")      # örn. 104 = Hisse Senedi Şemsiye Fonu
    kurucular = tefas.fetch_founders("YAT")     # örn. "IPO" = İş Portföy

    hisse_fonlari = tefas.fetch(
        fund_type="YAT",
        umbrella_type=104,
        founder_code="IPO",
        start_date=date(2025, 2, 1),
        end_date=date(2025, 2, 28),
    )

    # Tüm BEFAS / BES fonları
    bes_fonlari = tefas.fetch(fund_type="EMK", start_date=date(2025, 2, 28), end_date=date(2025, 2, 28))
```

### Harici Rate-Limiter / Arka Plan Servisiyle Kullanım

```python
from tefas_client import Tefas, RateLimitError

with Tefas(
    max_retries=2,
    sleep_on_rate_limit=False,  # HTTP 429'da 48 sn uyumak yerine anında RateLimitError fırlatır
    before_request=lambda: ..., # Her HTTP isteği öncesi merkezi rate-limiter çağrısı
    jitter=(0.0, 0.0),
) as tefas:
    try:
        fonlar = tefas.fetch("AFT", fund_type="YAT")
    except RateLimitError as exc:
        print(f"TEFAS hız sınırı: {exc.retry_after} sn sonra tekrar deneyin")
```

---

## Bilinen TEFAS Kısıtları ve İpuçları

- **Hız sınırı (~6 istek/dk):** Tek tek fon döngüsü yerine `fund_code=""` ile tüm fonları tek istekte çekmek çok daha hızlı ve güvenlidir.
- **28 günlük pencere:** Daha uzun tarih aralıkları otomatik olarak 28 günlük parçalara bölünür.
- **Haftasonu tarihleri:** Cumartesi/Pazar tarihleri otomatik olarak önceki Cuma gününe çekilir.
- **WAF / Veri merkezi IP'leri:** AWS/GCP/Azure gibi sunucu IP'leri TEFAS WAF tarafından 403/503 ile engellenebilir; yerel/konut IP'si önerilir.

---

## Ekosistem

- [`kap-client`](https://github.com/semudu/kap-client) — KAP (Kamuyu Aydınlatma Platformu) şirket ve fon bildirimleri için tip güvenli Python istemcisi.
- [`fon-mcp`](https://github.com/semudu/fon-mcp) — `tefas-client` + `kap-client` + DuckDB analitiğini birleştiren yerel MCP sunucusu (Claude, Cursor, Antigravity vb. ile doğrudan Türk fon analizi).

---

## Katkı & Lisans

Katkılarınız memnuniyetle karşılanır — kurulum ve test adımları için [CONTRIBUTING.md](CONTRIBUTING.md) dosyasına göz atabilirsiniz.

[MIT Lisansı](LICENSE) ile lisanslanmıştır.
