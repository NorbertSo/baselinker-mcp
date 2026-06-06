#!/usr/bin/env python3
"""
Klevio — serwer MCP do BaseLinkera (TYLKO ODCZYT).

Cała siła BaseLinker API idzie przez jeden endpoint (connector.php) i pole `method`.
Dlatego nie potrzebujemy 100 osobnych narzedzi — wystawiamy jedno generyczne
narzedzie `baselinker_call`, ktore potrafi wywolac DOWOLNA metode odczytu,
plus kilka wygodnych skrotow (katalog metod, pelne pobranie zamowien z paginacja).

Bezpieczenstwo (zgodnie z 00_KONTEKST/bezpieczenstwo-agenta.md):
- TYLKO metody odczytu (get*/download*). Kazdy zapis (add/set/update/delete/run/...)
  jest twardo blokowany — serwer fizycznie nie ma jak nic zmienic w BaseLinkerze.
- Token trzymany w lokalnym .env (gitignore), nigdy w kodzie ani w czacie.
"""

import os
import json
import ssl
import urllib.request
import urllib.parse
from pathlib import Path
from typing import Optional

from mcp.server.fastmcp import FastMCP

# ---- token z .env (prosty parser, bez zaleznosci) ----
ENV_PATH = Path(__file__).with_name(".env")
if ENV_PATH.exists():
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())

TOKEN = os.environ.get("BASELINKER_TOKEN", "").strip()
API_URL = "https://api.baselinker.com/connector.php"

# ---- SSL (macOS lubi gubic certyfikaty systemowe) ----
try:
    import certifi
    _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    _SSL_CTX = ssl.create_default_context()

mcp = FastMCP("klevio-baselinker")

# ---- twarda blokada zapisu: dopuszczamy tylko odczyt ----
READ_PREFIXES = ("get", "download")
# dodatkowy czarny zestaw na wszelki wypadek (gdyby kiedys pojawila sie metoda
# odczytowa o nietypowej nazwie, i tak nie przepuscimy nic z tych slow)
WRITE_TOKENS = (
    "add", "set", "update", "delete", "create", "run", "send", "register",
    "join", "disable", "enable", "remove", "assign", "make", "new", "import",
    "upload", "save", "edit", "change", "cancel", "return", "issue", "print",
)


def _is_read_only(method: str) -> bool:
    m = (method or "").strip().lower()
    if not m:
        return False
    if not m.startswith(READ_PREFIXES):
        return False
    # nawet jesli zaczyna sie od "get", nie moze zawierac slowa-akcji
    if any(tok in m for tok in WRITE_TOKENS):
        return False
    return True


def _raw_call(method: str, parameters: Optional[dict] = None) -> dict:
    """Niskopoziomowe wywolanie BaseLinker API (bez kontroli read-only)."""
    if not TOKEN:
        return {"error": True, "message": "Brak BASELINKER_TOKEN w .env — wklej token z panelu BaseLinker (Moje konto -> API)."}
    data = urllib.parse.urlencode({
        "method": method,
        "parameters": json.dumps(parameters or {}),
    }).encode("utf-8")
    req = urllib.request.Request(
        API_URL,
        data=data,
        headers={
            "X-BLToken": TOKEN,
            "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, context=_SSL_CTX, timeout=60) as resp:
            body = resp.read().decode("utf-8")
        out = json.loads(body)
    except Exception as e:  # noqa
        return {"error": True, "message": f"Blad polaczenia z BaseLinker: {e}"}
    # BaseLinker sygnalizuje bledy polem status="ERROR"
    if isinstance(out, dict) and out.get("status") == "ERROR":
        return {"error": True, "message": out.get("error_message", "BaseLinker zwrocil blad"),
                "error_code": out.get("error_code")}
    return out


@mcp.tool()
def baselinker_call(method: str, parameters: Optional[dict] = None) -> dict:
    """
    Wywoluje DOWOLNA metode odczytu BaseLinker API (cale API, tryb tylko-odczyt).

    Uzyj, gdy potrzebujesz czegokolwiek z BaseLinkera: zamowien, produktow, stanow,
    faktur, dziennika zdarzen, kurierow, zwrotow, platnosci itd. Pelna lista metod
    w dokumentacji BaseLinker; szybki katalog najczestszych: narzedzie list_methods.

    method: nazwa metody BaseLinker, np. "getOrders", "getInventories",
            "getInvoices", "getJournalList", "getOrderSources".
    parameters: slownik parametrow danej metody (patrz dokumentacja), np.
            {"date_confirmed_from": 1767225600}.

    UWAGA: dozwolone sa wylacznie metody odczytu (get*/download*). Proba uzycia
    metody zapisujacej (add/set/update/delete/run/...) zostanie odrzucona.
    """
    if not _is_read_only(method):
        return {
            "error": True,
            "message": (
                f"Metoda '{method}' jest zablokowana — ten serwer jest TYLKO do odczytu. "
                "Dozwolone sa metody get*/download*. Zapisy robimy swiadomie, innym kanalem, za zgoda Norberta."
            ),
        }
    return _raw_call(method, parameters)


@mcp.tool()
def list_methods() -> dict:
    """
    Zwraca katalog najczesciej uzywanych metod ODCZYTU BaseLinkera, pogrupowany.
    To sciagawka — pelne API ma ich wiecej, kazda metode get*/download* wywolasz
    przez baselinker_call.
    """
    return {
        "zamowienia": {
            "getOrders": "lista zamowien (max 100/strone; paginacja date_confirmed_from)",
            "getOrderSources": "slownik zrodel/kanalow (Allegro, sklep, osobiscie...)",
            "getOrderStatusList": "lista statusow zamowien (mapowanie id->nazwa)",
            "getOrderExtraFields": "dodatkowe pola zamowien",
            "getOrderTransactionData": "dane transakcyjne zamowienia",
            "getOrderPaymentsHistory": "historia platnosci zamowienia",
            "getOrderPickPackHistory": "historia kompletacji/pakowania",
            "getJournalList": "dziennik zdarzen (3 dni; wymaga aktywacji przez BL)",
        },
        "faktury_dokumenty": {
            "getInvoices": "lista faktur (max 100/strone)",
            "getInvoiceFile": "plik faktury (PDF base64) po invoice_id",
            "getSeries": "serie numeracji dokumentow",
        },
        "produkty_magazyn": {
            "getInventories": "lista katalogow (inventory_id)",
            "getInventoryWarehouses": "lista magazynow",
            "getInventoryProductsList": "lista produktow w katalogu (max 1000/strone)",
            "getInventoryProductsData": "szczegolowe dane produktow",
            "getInventoryProductsStock": "stany magazynowe produktow",
            "getInventoryProductLogs": "historia zmian produktu",
            "getInventoryCategories": "kategorie katalogu",
            "getInventoryPriceGroups": "grupy cenowe",
        },
        "kurierzy_wysylki": {
            "getCouriersList": "lista kurierow",
            "getOrderPackages": "paczki przypisane do zamowienia",
            "getCourierPackagesStatusHistory": "historia statusow przesylek",
        },
        "wskazowki": {
            "paginacja_zamowien": "ustawiaj date_confirmed_from na max(date_confirmed) z poprzedniej paczki + deduplikuj po order_id",
            "archiwum": "getOrders zwraca zwykle ostatnie ~3 mies. (reszta archiwizowana) — do pelnej historii uzyj get_orders_all i sprawdz zakres dat",
        },
    }


@mcp.tool()
def get_orders_all(
    date_from: Optional[int] = None,
    date_confirmed_from: Optional[int] = None,
    include_unconfirmed: bool = False,
    max_pages: int = 200,
    summarize: bool = True,
) -> dict:
    """
    Pobiera WSZYSTKIE zamowienia z poprawna paginacja (omija limit 100/strone),
    z deduplikacja po order_id. To naprawia problem, ktorego nie ogarnia Composio.

    date_from / date_confirmed_from: Unix timestamp (sekundy). Podaj jedno z nich,
        zeby ograniczyc zakres (np. 1767225600 = 1 stycznia 2026).
    include_unconfirmed: czy dolaczyc niepotwierdzone zamowienia.
    summarize: jesli True (domyslnie), zwraca podsumowanie: liczba, rozbicie po
        kanalach i po miesiacach, zakres dat — bez surowych zamowien (oszczedza kontekst).
        Jesli False, zwraca tez liste order_id.

    Uwaga o archiwum: BaseLinker zwykle archiwizuje starsze zamowienia, wiec
    getOrders pokazuje gros ostatnich ~3 mies. Pole 'zakres_dat' w wyniku mowi,
    co realnie udalo sie objac.
    """
    import datetime as _dt
    from collections import Counter

    # mapowanie zrodel na nazwy
    src = _raw_call("getOrderSources", {})
    srcmap = {}
    if isinstance(src, dict) and not src.get("error"):
        for stype, accts in (src.get("sources") or {}).items():
            for sid, sname in (accts or {}).items():
                try:
                    srcmap[(stype, int(sid))] = sname
                except Exception:
                    pass

    pointer = date_confirmed_from if date_confirmed_from else (date_from or 0)
    use_field = "date_confirmed_from" if not date_from else "date_from"
    # paginujemy zawsze po date_confirmed_from (najpewniejsze w BL)
    pointer_field = "date_confirmed_from"
    if date_from and not date_confirmed_from:
        pointer = date_from

    seen = set()
    by_channel = Counter()
    by_type = Counter()
    by_month = Counter()
    min_d = None
    max_d = None
    pages = 0

    while pages < max_pages:
        params = {pointer_field: int(pointer)}
        if include_unconfirmed:
            params["get_unconfirmed_orders"] = True
        r = _raw_call("getOrders", params)
        pages += 1
        if isinstance(r, dict) and r.get("error"):
            return {"error": True, "message": r.get("message"), "pobrano_do_tej_pory": len(seen)}
        orders = (r or {}).get("orders") or []
        if not orders:
            break
        new = 0
        batch_max = pointer
        for o in orders:
            dc = o.get("date_confirmed") or 0
            if dc > batch_max:
                batch_max = dc
            oid = o.get("order_id")
            if oid in seen:
                continue
            seen.add(oid)
            new += 1
            st = o.get("order_source", "?")
            sid = o.get("order_source_id", 0)
            name = srcmap.get((st, sid), f"{st}:{sid}")
            by_channel[name] += 1
            by_type[st] += 1
            d = o.get("date_add")
            if d:
                min_d = d if min_d is None else min(min_d, d)
                max_d = d if max_d is None else max(max_d, d)
                by_month[_dt.datetime.utcfromtimestamp(d).strftime("%Y-%m")] += 1
        if len(orders) < 100 and new == 0:
            break
        pointer = batch_max + 1 if batch_max > pointer else pointer + 1
        if len(orders) < 100:
            break

    def f(ts):
        return _dt.datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d") if ts else None

    result = {
        "liczba_zamowien": len(seen),
        "stron_pobranych": pages,
        "po_kanale": dict(by_channel.most_common()),
        "po_typie_zrodla": dict(by_type),
        "po_miesiacu": dict(sorted(by_month.items())),
        "zakres_dat": {"od": f(min_d), "do": f(max_d)},
    }
    if not summarize:
        result["order_ids"] = sorted(seen)
    return result


def _paginate_docs(method: str, list_key: str, id_key: str, date_from: int, year_end: int):
    """Stronicuje dokumenty (faktury/paragony) od date_from, do konca roku.
    Zwraca liste dokumentow. Paginacja po id_from (id ostatniego + 1)."""
    out = []
    idf = None
    guard = 0
    while guard < 1000:
        guard += 1
        params = {"date_from": date_from}
        if idf is not None:
            params["id_from"] = idf
        r = _raw_call(method, params)
        if isinstance(r, dict) and r.get("error"):
            break
        batch = (r or {}).get(list_key) or []
        if not batch:
            break
        out.extend(batch)
        last_id = batch[-1].get(id_key)
        if last_id is None or last_id == idf:
            break
        # jesli caly batch juz za rokiem docelowym, konczymy
        dates = [b.get("date_add", 0) for b in batch if b.get("date_add")]
        if dates and min(dates) > year_end:
            break
        if len(batch) < 100:
            break
        idf = last_id + 1
    return out


def _is_shipping_line(item: dict) -> bool:
    if item.get("is_shipment") in (1, "1"):
        return True
    name = (item.get("name") or "").strip().lower()
    return name.startswith("przesyłka") or name.startswith("przesylka")


@mcp.tool()
def get_sales_summary(year: int, source: str = "both", top_n: int = 3) -> dict:
    """
    Liczy przychod z DOKUMENTOW (faktury FV + paragony PA) za caly rok — server-side,
    zwraca male podsumowanie (nie surowe dokumenty), wiec jest tanie tokenowo.
    To omija 3-miesieczny limit zamowien: dokumenty siegaja lata wstecz.

    year: rok, np. 2025.
    source: "both" (domyslnie), "invoices" (tylko FV) albo "receipts" (tylko PA).
    top_n: ile pozycji w rankingach produktow (domyslnie 3).

    Metoda liczenia: dedup po order_id — jesli zamowienie ma fakture i paragon,
    liczymy raz (FV ma pierwszenstwo, bo to dokument sprzedazy). Kwoty brutto.
    Dostawa wliczona w przychod, ale wykluczona z rankingu produktow.
    Uwaga: to przychod UDOKUMENTOWANY; sprzedaz bez zadnego dokumentu tu nie wejdzie,
    a faktury korygujace sa liczone jak zwykle (rzadkie).
    """
    import datetime as _dt

    start = int(_dt.datetime(year, 1, 1).timestamp())
    year_end = int(_dt.datetime(year, 12, 31, 23, 59, 59).timestamp())

    invoices = []
    receipts = []
    if source in ("both", "invoices"):
        invoices = _paginate_docs("getInvoices", "invoices", "invoice_id", start, year_end)
    if source in ("both", "receipts"):
        receipts = _paginate_docs("getReceipts", "receipts", "receipt_id", start, year_end)

    chosen = {}      # order_id -> rekord
    standalone = []  # dokumenty bez order_id

    def in_year_ts(ts):
        return ts and start <= ts <= year_end

    # FV (pierwszenstwo)
    for inv in invoices:
        y = inv.get("year")
        m = inv.get("month")
        if y != year:
            # fallback po date_sell/date_add gdy brak pola year
            ts = inv.get("date_sell") or inv.get("date_add")
            if not in_year_ts(ts):
                continue
            d = _dt.datetime.fromtimestamp(ts)
            y, m = d.year, d.month
        ym = f"{y:04d}-{int(m):02d}"
        rec = {
            "value": float(inv.get("total_price_brutto") or 0),
            "items": inv.get("items") or [],
            "ym": ym,
            "price_key": "price_brutto",
        }
        oid = inv.get("order_id") or 0
        if oid:
            chosen[oid] = rec
        else:
            standalone.append(rec)

    # PA (tylko dla zamowien bez FV)
    for rc in receipts:
        ts = rc.get("date_add")
        if not in_year_ts(ts):
            continue
        oid = rc.get("order_id") or 0
        if oid and oid in chosen:
            continue
        d = _dt.datetime.fromtimestamp(ts)
        ym = f"{d.year:04d}-{d.month:02d}"
        prods = rc.get("products") or []
        val = sum(float(p.get("price_brutto") or 0) * float(p.get("quantity") or 0) for p in prods)
        rec = {"value": val, "items": prods, "ym": ym, "price_key": "price_brutto"}
        if oid:
            chosen[oid] = rec
        else:
            standalone.append(rec)

    docs = list(chosen.values()) + standalone

    by_month = {}
    total = 0.0
    qty_by_prod = {}
    val_by_prod = {}
    names = {}

    for rec in docs:
        by_month[rec["ym"]] = by_month.get(rec["ym"], 0.0) + rec["value"]
        total += rec["value"]
        for it in rec["items"]:
            if _is_shipping_line(it):
                continue
            key = (it.get("sku") or "").strip() or (it.get("name") or "").strip()
            if not key:
                continue
            q = float(it.get("quantity") or 0)
            pv = float(it.get(rec["price_key"]) or 0) * q
            qty_by_prod[key] = qty_by_prod.get(key, 0.0) + q
            val_by_prod[key] = val_by_prod.get(key, 0.0) + pv
            if key not in names:
                names[key] = (it.get("name") or "").strip()[:80]

    top_qty = [
        {"produkt": names.get(k, k), "sku": k, "ilosc": int(round(q)), "wartosc_brutto": round(val_by_prod.get(k, 0), 2)}
        for k, q in sorted(qty_by_prod.items(), key=lambda x: x[1], reverse=True)[:top_n]
    ]
    top_val = [
        {"produkt": names.get(k, k), "sku": k, "wartosc_brutto": round(v, 2), "ilosc": int(round(qty_by_prod.get(k, 0)))}
        for k, v in sorted(val_by_prod.items(), key=lambda x: x[1], reverse=True)[:top_n]
    ]

    best = max(by_month.items(), key=lambda x: x[1]) if by_month else (None, 0)

    return {
        "rok": year,
        "przychod_brutto": round(total, 2),
        "waluta": "PLN",
        "liczba_dokumentow": len(docs),
        "faktur_pobrano": len(invoices),
        "paragonow_pobrano": len(receipts),
        "po_miesiacu": {k: round(by_month[k], 2) for k in sorted(by_month)},
        "najlepszy_miesiac": {"miesiac": best[0], "przychod_brutto": round(best[1], 2)},
        "top_produkty_ilosc": top_qty,
        "top_produkty_wartosc": top_val,
        "metoda": "FV+PA, dedup po order_id (FV ma pierwszeństwo); kwoty brutto; dostawa w przychodzie, poza rankingiem produktów",
    }


if __name__ == "__main__":
    mcp.run()
