"""Owner-gated route from the Exness public tick archive to a candle dataset (research data plumbing; stdlib only).

Nothing is downloaded unless the owner passes the confirmation phrase, which states that the archive terms permit this use. The phrase is a
deliberate typed act in a manual GitHub Actions dispatch (`tick-import.yml`); no schedule ever supplies it.

Bounds: one allowlisted host over https with redirects refused, XAUUSD only, at most MAX_MONTHS finished calendar months per run, a hard size
cap per archive, ZIPs deleted after their ticks are aggregated (only candles are kept), raw ticks are never stored in D1. The result is
a dataset with provider `EXNESS_TICKS_<CONVENTION>`. No Exness session calendar is assigned (docs/PROVIDER_CALENDARS.md), so its gaps need
evidence and the qualification verdict is reported honestly instead of being assumed.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import time
import urllib.request

from . import exness_ticks as ex
from .data_import import DatasetStore
from .data_qualification import assess

HOST = "ticks.ex2archive.com"
SYMBOLS = ("XAUUSD",)
MAX_MONTHS = 6
MAX_ZIP_BYTES = 600 * 1024 * 1024
CONFIRM = "I_CONFIRM_THE_ARCHIVE_TERMS_PERMIT_THIS_USE"


class TickImportError(ValueError):
    pass


def archive_url(symbol, year, month):
    return f"https://{HOST}/ticks/{symbol}/{year:04d}/{month:02d}/Exness_{symbol}_{year:04d}_{month:02d}.zip"


def plan(symbol, months, price, confirm, today=None):
    """Validate everything before any network use. months: ['2026-01', ...] finished calendar months, chronological."""
    if confirm != CONFIRM:
        raise TickImportError("terms confirmation missing: nothing is downloaded until the owner confirms the archive terms permit this use")
    if symbol not in SYMBOLS:
        raise TickImportError(f"symbol {symbol!r} is not allowlisted")
    if price not in ex.CONVENTIONS:
        raise TickImportError("price convention must be chosen explicitly: bid, ask or mid")
    if not months or len(months) > MAX_MONTHS:
        raise TickImportError(f"between 1 and {MAX_MONTHS} months per run")
    today = today or dt.datetime.now(dt.timezone.utc).date()
    out = []
    for m in months:
        try:
            y, mo = (int(x) for x in m.split("-"))
            first = dt.date(y, mo, 1)
        except (ValueError, AttributeError):
            raise TickImportError(f"bad month {m!r}; use YYYY-MM")
        if (first.year, first.month) >= (today.year, today.month):
            raise TickImportError(f"{m} is not a finished month; the forming bar of a running month is never imported")
        out.append((y, mo))
    if out != sorted(set(out)):
        raise TickImportError("months must be unique and chronological")
    for a, b in zip(out, out[1:]):
        if (b[0] * 12 + b[1]) - (a[0] * 12 + a[1]) != 1:
            raise TickImportError("months must be consecutive (a hole would hide a missing month inside one dataset)")
    return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        raise TickImportError("redirect refused: only the allowlisted archive host is contacted")


def fetch_to(url, dest, cap=MAX_ZIP_BYTES, opener=None):
    """Stream to dest with a hard size cap. Returns (bytes, sha256). A partial file is removed."""
    if not url.startswith(f"https://{HOST}/"):
        raise TickImportError("host not allowlisted")
    opener = opener or urllib.request.build_opener(_NoRedirect).open
    h, n = hashlib.sha256(), 0
    try:
        with opener(urllib.request.Request(url, headers={"User-Agent": "quorum-research/1 (owner-confirmed archive use)"}), timeout=60) as r, open(dest, "wb") as f:
            if getattr(r, "status", 200) != 200:
                raise TickImportError(f"archive returned HTTP {r.status}")
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                n += len(b)
                if n > cap:
                    raise TickImportError("archive exceeds the size cap")
                h.update(b)
                f.write(b)
    except BaseException:
        if os.path.exists(dest):
            os.remove(dest)
        raise
    return n, h.hexdigest()


def run(symbol, months, price, confirm, work_dir, backend=None, now=None, opener=None, today=None, tfs=ex.TIMEFRAMES):
    months = plan(symbol, months, price, confirm, today)
    now = int(now if now is not None else time.time())
    t0 = time.time()
    out_dir = os.path.join(work_dir, "import")
    zips = os.path.join(work_dir, "zips")
    os.makedirs(zips, exist_ok=True)
    downloaded = 0
    for y, mo in months:
        dest = os.path.join(zips, f"Exness_{symbol}_{y:04d}_{mo:02d}.zip")
        n, _sha = fetch_to(archive_url(symbol, y, mo), dest, opener=opener)
        downloaded += n
        last = (y, mo) == months[-1]
        ex.import_files([dest], symbol=symbol, price=price, out_dir=out_dir, tfs=tfs, final=last)
        os.remove(dest)            # only candles are kept; the manifest keeps the archive's SHA-256
    result = {"months": [f"{y:04d}-{m:02d}" for y, m in months], "downloaded_bytes": downloaded, "seconds": round(time.time() - t0, 1),
              "peak_kept_bytes": sum(os.path.getsize(os.path.join(out_dir, f)) for f in os.listdir(out_dir)), "datasets": []}
    shutil.rmtree(zips, ignore_errors=True)
    if backend is None:
        return result
    store = DatasetStore(backend)
    for tf in tfs:
        a = ex.dataset_args(out_dir, tf)
        qual = assess(a["candles"], a["symbol"], a["provider"], tf, now)
        a["report"].update({"qualification": qual, "price_convention": price, "resource_use": {k: result[k] for k in ("downloaded_bytes", "seconds")},
                            "terms_note": "owner confirmed the archive terms permit this use at run time",
                            "calendar_note": "no session calendar is assigned to this provider: every gap needs evidence"})
        res = store.put(symbol=a["symbol"], provider=a["provider"], tf=tf, candles=a["candles"], report=a["report"], source="exness-tick-archive", now=now, by="owner")
        backend.query("INSERT OR REPLACE INTO lab_quality_reports VALUES (?,?,?,?)",
                      [f"dataset:{res['dataset_id']}", now // 3600, json.dumps(qual, sort_keys=True), now])
        result["datasets"].append({"tf": tf, "dataset_id": res["dataset_id"], "bars": len(a["candles"]), "verdict": qual["verdict"], "reason": qual["reason"]})
    return result


def main(argv=None):
    import argparse, sys, tempfile
    from .d1 import RestD1
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--months", required=True, help="comma separated YYYY-MM")
    ap.add_argument("--price", required=True)
    ap.add_argument("--confirm", default="")
    a = ap.parse_args(argv)
    if not os.environ.get("QUORUM_EXNESS_CLOUD_PERMISSION_IN_WRITING"):
        print("REFUSED: Exness support advised (2026-12-18) that historical data be analysed locally for the owner's own trading, not sent to "
              "third-party cloud or AI services. Cloud import stays disabled until Exness permits it in writing.", file=sys.stderr)
        return 4
    for k in ("CF_ACCOUNT_ID", "CF_D1_DATABASE_ID", "CF_API_TOKEN"):
        if not os.environ.get(k):
            print("Missing " + k, file=sys.stderr)
            return 2
    d1 = RestD1(os.environ["CF_ACCOUNT_ID"], os.environ["CF_D1_DATABASE_ID"], os.environ["CF_API_TOKEN"])
    try:
        with tempfile.TemporaryDirectory() as wd:
            print(json.dumps(run(a.symbol, a.months.split(","), a.price, a.confirm, wd, backend=d1), indent=1))
    except TickImportError as e:
        print("REFUSED:", e, file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
