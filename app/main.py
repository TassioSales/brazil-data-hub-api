"""Unified FastAPI application exposing Brazilian public intelligence endpoints for RapidAPI Hub."""

from __future__ import annotations

import hmac
import os
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.cache import TTLCache
from app.services.bcb import BCB_SERIES, DEFAULT_KEYS, fetch_bcb_indicators
from app.services.cnpj_fipe import (
    VALID_FIPE_TYPES,
    fetch_cnpj_batch,
    fetch_cnpj_single,
    fetch_reference_data,
)
from app.services.ibge_holidays import fetch_ibge_and_holidays
from app.services.pncp import fetch_pncp_tenders

APP_VERSION = "1.0.0"

cache = TTLCache(max_size=256)


class BatchCnpjRequest(BaseModel):
    """Request body for batch CNPJ lookups."""

    cnpjs: list[str] = Field(
        ...,
        min_length=1,
        max_length=10,
        description="List of 1 to 10 Brazilian CNPJs (formatted or 14 raw digits).",
        examples=[["00000000000191", "33000167000101"]],
    )


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Manage a shared async HTTP client unless overridden in tests."""
    existing = getattr(application.state, "http_client", None)
    if existing is not None:
        yield
        return

    client = httpx.AsyncClient(
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; BrazilDataHubAPI/1.0)",
            "Accept": "application/json",
        },
        timeout=20.0,
    )
    application.state.http_client = client
    try:
        yield
    finally:
        await client.aclose()
        application.state.http_client = None


app = FastAPI(
    title="Brazil Data Hub API",
    description=(
        "Unified REST API for Brazilian company intelligence (CNPJ & QSA), "
        "Central Bank macro & FX indicators (SELIC, IPCA, CDI, PTAX), "
        "FIPE vehicle brands, Brazilian bank directory, IBGE states & municipalities, "
        "national holidays, and live PNCP public procurement tenders."
    ),
    version=APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://tassiosales.github.io", "http://localhost:5190", "http://127.0.0.1:5190"],
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["Content-Type"],
)


def _get_http_client(request: Request) -> httpx.AsyncClient | None:
    return getattr(request.app.state, "http_client", None)


@app.middleware("http")
async def rapidapi_proxy_secret_guard(request: Request, call_next):
    """Enforce RapidAPI proxy secret on /v1/* routes when RAPIDAPI_PROXY_SECRET is configured."""
    expected_secret = os.getenv("RAPIDAPI_PROXY_SECRET", "").strip()
    if expected_secret and request.url.path.startswith("/v1/"):
        provided = request.headers.get("X-RapidAPI-Proxy-Secret", "")
        if not provided or not hmac.compare_digest(provided, expected_secret):
            return JSONResponse(
                status_code=403,
                content={"detail": "Forbidden: missing or invalid X-RapidAPI-Proxy-Secret"},
            )
    return await call_next(request)


@app.get("/", summary="API Overview & Endpoint Catalog", tags=["Meta"])
async def root() -> dict[str, Any]:
    """Return service metadata and available endpoint paths."""
    return {
        "name": "Brazil Data Hub API",
        "version": APP_VERSION,
        "docs": "/docs",
        "openapi": "/openapi.json",
        "health": "/health",
        "endpoints": [
            "/v1/cnpj/{cnpj}",
            "/v1/cnpj/batch",
            "/v1/fipe/brands/{vehicle_type}",
            "/v1/banks",
            "/v1/bcb/indicators",
            "/v1/ibge/states",
            "/v1/ibge/municipalities/{uf}",
            "/v1/holidays/{year}",
            "/v1/pncp/tenders",
        ],
    }


@app.get("/health", summary="Health Check", tags=["Meta"])
async def health() -> dict[str, Any]:
    """Return service health and whether RapidAPI proxy authentication is enabled."""
    return {
        "status": "ok",
        "version": APP_VERSION,
        "rapidapi_auth_enabled": bool(os.getenv("RAPIDAPI_PROXY_SECRET", "").strip()),
    }


@app.get(
    "/v1/cnpj/{cnpj:path}",
    summary="Lookup Brazilian CNPJ Company & QSA Partners",
    tags=["Company & Vehicle Data"],
)
async def lookup_cnpj(
    request: Request,
    cnpj: str = Path(..., description="Brazilian CNPJ (14 digits, punctuation optional)."),
) -> dict[str, Any]:
    """Fetch Receita Federal registration details and QSA partner list for one CNPJ."""
    status_code, payload = await fetch_cnpj_single(cnpj, client=_get_http_client(request))
    if status_code != 200:
        raise HTTPException(status_code=status_code, detail=payload)
    return payload


@app.post(
    "/v1/cnpj/batch",
    summary="Batch Lookup Multiple Brazilian CNPJs",
    tags=["Company & Vehicle Data"],
)
async def lookup_cnpj_batch(request: Request, body: BatchCnpjRequest) -> dict[str, Any]:
    """Fetch normalized Receita Federal records for up to 10 CNPJs in one call."""
    records = await fetch_cnpj_batch(body.cnpjs, client=_get_http_client(request))
    return {"count": len(records), "items": records}


@app.get(
    "/v1/fipe/brands/{vehicle_type}",
    summary="List FIPE Vehicle Brands",
    tags=["Company & Vehicle Data"],
)
async def fipe_brands(
    request: Request,
    vehicle_type: str = Path(
        ..., description="Vehicle type: one of 'carros', 'motos', or 'caminhoes'."
    ),
) -> dict[str, Any]:
    """Return official FIPE brands for cars, motorcycles, or trucks (cached 24h)."""
    vtype = vehicle_type.strip().lower()
    if vtype not in VALID_FIPE_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid vehicle_type '{vehicle_type}'. Must be one of: carros, motos, caminhoes.",
        )

    cache_key = f"fipe_brands:{vtype}"
    cached = await cache.get(cache_key)
    if cached is not None:
        return {"vehicle_type": vtype, "count": len(cached), "cached": True, "items": cached}

    items = await fetch_reference_data(
        fipe_vehicle_type=vtype, include_banks=False, client=_get_http_client(request)
    )
    if items:
        await cache.set(cache_key, items, ttl_seconds=86400)
    return {"vehicle_type": vtype, "count": len(items), "cached": False, "items": items}


@app.get(
    "/v1/banks",
    summary="Brazilian Banks Directory (ISPB & COMPE)",
    tags=["Company & Vehicle Data"],
)
async def banks_directory(
    request: Request,
    limit: int = Query(50, ge=1, le=500, description="Maximum number of banks to return (1-500)."),
) -> dict[str, Any]:
    """Return Brazilian banks with ISPB and COMPE codes (cached 24h)."""
    cache_key = f"banks:{limit}"
    cached = await cache.get(cache_key)
    if cached is not None:
        return {"count": len(cached), "cached": True, "items": cached}

    items = await fetch_reference_data(
        fipe_vehicle_type="none",
        include_banks=True,
        max_banks=limit,
        client=_get_http_client(request),
    )
    if items:
        await cache.set(cache_key, items, ttl_seconds=86400)
    return {"count": len(items), "cached": False, "items": items}


@app.get(
    "/v1/bcb/indicators",
    summary="Central Bank of Brazil (BCB) Macro & FX Indicators",
    tags=["Macroeconomic & FX"],
)
async def bcb_indicators(
    request: Request,
    series: str = Query(
        ",".join(DEFAULT_KEYS),
        description=f"Comma-separated indicator keys. Supported: {', '.join(BCB_SERIES.keys())}.",
    ),
    last_n: int = Query(12, ge=2, le=60, description="Number of latest observations per series."),
) -> dict[str, Any]:
    """Fetch normalized BCB SGS macro and PTAX FX series (cached 15m)."""
    raw_keys = [part.strip().upper() for part in series.split(",") if part.strip()]
    invalid = [k for k in raw_keys if k not in BCB_SERIES]
    if invalid:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported BCB series key(s): {', '.join(invalid)}. Supported: {', '.join(BCB_SERIES.keys())}.",
        )
    selected = list(dict.fromkeys(raw_keys)) or list(DEFAULT_KEYS)

    cache_key = f"bcb:{','.join(selected)}:{last_n}"
    cached = await cache.get(cache_key)
    if cached is not None:
        return {"count": len(cached), "cached": True, "items": cached}

    items = await fetch_bcb_indicators(
        series_keys=selected, last_n=last_n, client=_get_http_client(request)
    )
    if items:
        await cache.set(cache_key, items, ttl_seconds=900)
    return {"count": len(items), "cached": False, "items": items}


@app.get(
    "/v1/ibge/states",
    summary="List All 27 Brazilian States (IBGE)",
    tags=["Geography & Calendar"],
)
async def ibge_states(request: Request) -> dict[str, Any]:
    """Fetch all Brazilian states (UFs) and macro-regions from IBGE (cached 24h)."""
    cache_key = "ibge_states"
    cached = await cache.get(cache_key)
    if cached is not None:
        return {"count": len(cached), "cached": True, "items": cached}

    items = await fetch_ibge_and_holidays(
        include_states=True,
        municipality_states=[],
        holiday_years=[],
        client=_get_http_client(request),
    )
    if items:
        await cache.set(cache_key, items, ttl_seconds=86400)
    return {"count": len(items), "cached": False, "items": items}


@app.get(
    "/v1/ibge/municipalities/{uf}",
    summary="List Brazilian Municipalities by State (IBGE)",
    tags=["Geography & Calendar"],
)
async def ibge_municipalities(
    request: Request,
    uf: str = Path(..., description="2-letter Brazilian state code (e.g., SP, DF, RJ)."),
) -> dict[str, Any]:
    """Fetch official IBGE municipalities for a 2-letter UF (cached 24h)."""
    norm_uf = uf.strip().upper()
    if len(norm_uf) != 2 or not norm_uf.isalpha():
        raise HTTPException(
            status_code=400,
            detail=f"Invalid UF '{uf}'. Expected a 2-letter Brazilian state code (e.g., SP, DF).",
        )

    cache_key = f"ibge_muni:{norm_uf}"
    cached = await cache.get(cache_key)
    if cached is not None:
        return {"uf": norm_uf, "count": len(cached), "cached": True, "items": cached}

    items = await fetch_ibge_and_holidays(
        include_states=False,
        municipality_states=[norm_uf],
        holiday_years=[],
        client=_get_http_client(request),
    )
    if items:
        await cache.set(cache_key, items, ttl_seconds=86400)
    return {"uf": norm_uf, "count": len(items), "cached": False, "items": items}


@app.get(
    "/v1/holidays/{year}",
    summary="Brazilian National Holidays by Year",
    tags=["Geography & Calendar"],
)
async def national_holidays(
    request: Request,
    year: int = Path(..., ge=2000, le=2100, description="4-digit calendar year (2000-2100)."),
) -> dict[str, Any]:
    """Return Brazilian national holidays for a given year (cached 24h)."""
    yr_str = str(year)
    cache_key = f"holidays:{yr_str}"
    cached = await cache.get(cache_key)
    if cached is not None:
        return {"year": year, "count": len(cached), "cached": True, "items": cached}

    items = await fetch_ibge_and_holidays(
        include_states=False,
        municipality_states=[],
        holiday_years=[yr_str],
        client=_get_http_client(request),
    )
    if items:
        await cache.set(cache_key, items, ttl_seconds=86400)
    return {"year": year, "count": len(items), "cached": False, "items": items}


@app.get(
    "/v1/pncp/tenders",
    summary="Brazilian Public Procurement Tenders (PNCP)",
    tags=["Public Procurement"],
)
async def pncp_tenders(
    request: Request,
    days_back: int = Query(2, ge=1, le=7, description="Lookback window in days (1-7)."),
    max_pages_per_day: int = Query(2, ge=1, le=5, description="Max pages per modality/day (1-5)."),
    uf: str | None = Query(None, description="Optional comma-separated state filters (e.g., DF,SP)."),
    keyword: str | None = Query(None, description="Optional comma-separated keywords in tender description."),
    category: str | None = Query(
        None,
        description="Optional comma-separated sector categories (e.g., 'TI & Software,Dados & IA').",
    ),
    min_value_brl: float = Query(0.0, ge=0.0, description="Minimum estimated tender value in BRL."),
    max_items: int = Query(50, ge=1, le=200, description="Maximum number of scored tenders returned."),
) -> dict[str, Any]:
    """Fetch, filter, classify, and score active public tenders from PNCP."""
    uf_list = [u.strip().upper() for u in uf.split(",") if u.strip()] if uf else None
    kw_list = [k.strip() for k in keyword.split(",") if k.strip()] if keyword else None
    cat_list = [c.strip() for c in category.split(",") if c.strip()] if category else None

    items = await fetch_pncp_tenders(
        days_back=days_back,
        max_pages_per_day=max_pages_per_day,
        uf_filter=uf_list,
        keywords=kw_list,
        categories_filter=cat_list,
        min_value_brl=min_value_brl,
        max_items=max_items,
        client=_get_http_client(request),
    )
    return {"count": len(items), "items": items}
