"""Brazil Central Bank (BCB) SGS macroeconomic and FX series service."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

BCB_SERIES: dict[str, dict[str, Any]] = {
    "SELIC": {"code": 432, "name": "SELIC Target Interest Rate", "unit": "% a.a."},
    "IPCA": {"code": 433, "name": "IPCA Consumer Inflation", "unit": "% a.m."},
    "CDI": {"code": 12, "name": "CDI Daily Rate", "unit": "% a.d."},
    "USD_PTAX": {"code": 1, "name": "USD/BRL Official PTAX Sell", "unit": "BRL"},
    "EUR_PTAX": {"code": 21619, "name": "EUR/BRL Official PTAX Sell", "unit": "BRL"},
    "IGPM": {"code": 189, "name": "IGP-M General Price Inflation", "unit": "% a.m."},
}

DEFAULT_KEYS = ["SELIC", "IPCA", "CDI", "USD_PTAX", "EUR_PTAX", "IGPM"]


def build_series_url(series_code: int, last_n: int) -> str:
    """Return the official BCB SGS JSON endpoint URL for a series."""
    clamped = max(2, min(60, int(last_n)))
    return f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{series_code}/dados/ultimos/{clamped}?formato=json"


def normalize_series_record(
    indicator_key: str,
    meta: dict[str, Any],
    observations: list[dict[str, Any]],
    source_url: str,
) -> dict[str, Any] | None:
    """Normalize BCB SGS observations into one structured macro snapshot record."""
    parsed: list[dict[str, Any]] = []
    for obs in observations:
        date_str = str(obs.get("data") or "").strip()
        raw_val = obs.get("valor")
        if not date_str or raw_val is None:
            continue
        try:
            val = float(str(raw_val).replace(",", "."))
        except ValueError:
            continue
        parsed.append({"date": date_str, "value": val})

    if not parsed:
        return None

    latest = parsed[-1]
    prev = parsed[-2] if len(parsed) >= 2 else parsed[-1]
    pct_change = (
        round(((latest["value"] - prev["value"]) / abs(prev["value"])) * 100.0, 4)
        if prev["value"] != 0
        else 0.0
    )

    return {
        "indicator_key": indicator_key,
        "series_code": int(meta["code"]),
        "name": str(meta["name"]),
        "unit": str(meta["unit"]),
        "latest_date": latest["date"],
        "latest_value": latest["value"],
        "prev_date": prev["date"],
        "prev_value": prev["value"],
        "pct_change": pct_change,
        "observations_count": len(parsed),
        "observations": parsed,
        "source_url": source_url,
        "fetched_at_utc": datetime.now(UTC).isoformat(),
    }


async def fetch_bcb_indicators(
    series_keys: list[str] | None = None,
    last_n: int = 12,
    logger: logging.Logger | None = None,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Fetch and normalize all requested BCB macro and FX series."""
    log = logger or logging.getLogger("BrazilDataHub.BCB")
    requested = [str(k).strip().upper() for k in (series_keys or DEFAULT_KEYS)]
    valid_keys = [k for k in dict.fromkeys(requested) if k in BCB_SERIES]
    if not valid_keys:
        valid_keys = list(DEFAULT_KEYS)

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; BrazilDataHubAPI/1.0)",
        "Accept": "application/json",
    }
    owns_client = client is None
    http = client or httpx.AsyncClient(headers=headers, timeout=15.0)
    results: list[dict[str, Any]] = []

    try:
        for key in valid_keys:
            meta = BCB_SERIES[key]
            url = build_series_url(int(meta["code"]), last_n)
            try:
                resp = await http.get(url)
                if resp.status_code != 200:
                    log.warning("BCB HTTP %s for %s", resp.status_code, key)
                    continue
                payload = resp.json()
                if not isinstance(payload, list):
                    log.warning("Unexpected BCB response type for %s", key)
                    continue
                record = normalize_series_record(key, meta, payload, url)
                if record:
                    results.append(record)
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("Failed fetching BCB series %s: %s", key, exc)
    finally:
        if owns_client:
            await http.aclose()

    return results
