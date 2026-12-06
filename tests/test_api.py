"""Automated tests for Brazil Data Hub API using mocked upstream transports."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import app, cache


def _mock_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/api/cnpj/v1/00000000000191" in url:
            return httpx.Response(
                200,
                json={
                    "cnpj": "00000000000191",
                    "razao_social": "BANCO DO BRASIL SA",
                    "nome_fantasia": "BANCO DO BRASIL",
                    "descricao_situacao_cadastral": "ATIVA",
                    "data_inicio_atividade": "1966-08-01",
                    "capital_social": 120000000000.0,
                    "porte": "DEMAIS",
                    "natureza_juridica": "Sociedade de Economia Mista",
                    "cnae_fiscal": 6422100,
                    "cnae_fiscal_descricao": "Bancos múltiplos",
                    "municipio": "BRASILIA",
                    "uf": "DF",
                    "cep": "70073901",
                    "qsa": [{"nome_socio": "TARCIANA PAULA GOMES MEDEIROS", "qualificacao_socio": "Presidente"}],
                },
            )
        if "/api/cnpj/v1/99999999999999" in url:
            return httpx.Response(404, json={"message": "Not found"})
        if "/api/fipe/marcas/v1/carros" in url:
            return httpx.Response(200, json=[{"nome": "Fiat", "valor": "21"}, {"nome": "VW", "valor": "59"}])
        if "/api/banks/v1" in url:
            return httpx.Response(
                200,
                json=[
                    {"ispb": "00000000", "name": "BCO DO BRASIL S.A.", "code": 1, "fullName": "Banco do Brasil S.A."},
                    {"ispb": "18236120", "name": "NU PAGAMENTOS - IP", "code": 260, "fullName": "Nu Pagamentos S.A."},
                ],
            )
        if "bcdata.sgs.432" in url:
            return httpx.Response(
                200,
                json=[{"data": "05/12/2026", "valor": "11.25"}, {"data": "06/12/2026", "valor": "11.25"}],
            )
        if "bcdata.sgs.1/" in url:
            return httpx.Response(
                200,
                json=[{"data": "05/12/2026", "valor": "5.80"}, {"data": "06/12/2026", "valor": "5.85"}],
            )
        if "localidades/estados/DF/municipios" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 5300108,
                        "nome": "Brasília",
                        "microrregiao": {
                            "nome": "Brasília",
                            "mesorregiao": {
                                "nome": "Distrito Federal",
                                "UF": {"sigla": "DF", "regiao": {"nome": "Centro-Oeste"}},
                            },
                        },
                    }
                ],
            )
        if "localidades/estados" in url:
            return httpx.Response(
                200,
                json=[
                    {"id": 53, "sigla": "DF", "nome": "Distrito Federal", "regiao": {"nome": "Centro-Oeste", "sigla": "CO"}},
                    {"id": 35, "sigla": "SP", "nome": "São Paulo", "regiao": {"nome": "Sudeste", "sigla": "SE"}},
                ],
            )
        if "/api/feriados/v1/2026" in url:
            return httpx.Response(
                200,
                json=[{"date": "2026-01-01", "name": "Confraternização mundial", "type": "national", "weekday": "quinta"}],
            )
        if "pncp.gov.br/api/consulta/v1/contratacoes/publicacao" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "numeroControlePNCP": "0001-1-000001/2026",
                            "objetoCompra": "Contratação de plataforma cloud e software de business intelligence",
                            "valorTotalEstimado": 45000.0,
                            "modalidadeNome": "Dispensa de Licitação",
                            "dataPublicacaoPncp": "2026-12-06T10:00:00",
                            "orgaoEntidade": {"cnpj": "00000000000191", "razaoSocial": "Ministério Exemplo", "ufSigla": "DF"},
                            "unidadeOrgao": {"municipioNome": "Brasília", "ufSigla": "DF"},
                        }
                    ]
                },
            )
        return httpx.Response(404, json={"error": f"Unhandled mock url: {url}"})

    return httpx.MockTransport(handler)


async def _run_api_suite() -> None:
    await cache.clear()
    mock_client = httpx.AsyncClient(transport=_mock_transport())
    app.state.http_client = mock_client

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            r = await client.get("/")
            assert r.status_code == 200
            assert "/v1/pncp/tenders" in r.json()["endpoints"]

            r = await client.get("/health")
            assert r.status_code == 200
            assert r.json()["status"] == "ok"

            r = await client.get("/v1/cnpj/00.000.000/0001-91")
            assert r.status_code == 200
            data = r.json()
            assert data["razao_social"] == "BANCO DO BRASIL SA"
            assert data["qsa_count"] == 1

            r = await client.get("/v1/cnpj/123")
            assert r.status_code == 400

            r = await client.post("/v1/cnpj/batch", json={"cnpjs": ["00000000000191", "bad"]})
            assert r.status_code == 200
            assert r.json()["count"] == 2
            assert r.json()["items"][1]["record_type"] == "cnpj_error"

            r1 = await client.get("/v1/fipe/brands/carros")
            assert r1.status_code == 200
            assert r1.json()["cached"] is False
            assert r1.json()["count"] == 2
            r2 = await client.get("/v1/fipe/brands/carros")
            assert r2.status_code == 200
            assert r2.json()["cached"] is True

            assert (await client.get("/v1/fipe/brands/boats")).status_code == 400

            r = await client.get("/v1/banks?limit=2")
            assert r.status_code == 200
            assert r.json()["count"] == 2

            r = await client.get("/v1/bcb/indicators?series=SELIC,USD_PTAX&last_n=2")
            assert r.status_code == 200
            assert r.json()["count"] == 2
            assert r.json()["items"][0]["latest_value"] == 11.25

            assert (await client.get("/v1/bcb/indicators?series=UNKNOWN")).status_code == 400

            r = await client.get("/v1/ibge/states")
            assert r.status_code == 200
            assert r.json()["count"] == 2

            r = await client.get("/v1/ibge/municipalities/df")
            assert r.status_code == 200
            assert r.json()["uf"] == "DF"
            assert r.json()["items"][0]["name"] == "Brasília"
            assert (await client.get("/v1/ibge/municipalities/XYZ")).status_code == 400

            r = await client.get("/v1/holidays/2026")
            assert r.status_code == 200
            assert r.json()["items"][0]["name"] == "Confraternização mundial"

            r = await client.get("/v1/pncp/tenders?days_back=1&max_pages_per_day=1&uf=DF")
            assert r.status_code == 200
            tenders = r.json()["items"]
            assert len(tenders) == 1
            assert tenders[0]["opportunity_score"] == 99
            assert "Dados & IA" in tenders[0]["categories"]
    finally:
        await mock_client.aclose()
        app.state.http_client = None


async def _run_secret_guard_check(monkeypatch) -> None:
    await cache.clear()
    monkeypatch.setenv("RAPIDAPI_PROXY_SECRET", "super-secret-value")
    mock_client = httpx.AsyncClient(transport=_mock_transport())
    app.state.http_client = mock_client

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # /health must remain accessible without the RapidAPI secret
            assert (await client.get("/health")).json()["rapidapi_auth_enabled"] is True
            # /v1/* must reject missing or wrong secret
            assert (await client.get("/v1/ibge/states")).status_code == 403
            assert (
                await client.get("/v1/ibge/states", headers={"X-RapidAPI-Proxy-Secret": "wrong"})
            ).status_code == 403
            # /v1/* succeeds with exact matching secret
            r = await client.get(
                "/v1/ibge/states", headers={"X-RapidAPI-Proxy-Secret": "super-secret-value"}
            )
            assert r.status_code == 200
            assert len(json.loads(r.text)["items"]) == 2
    finally:
        await mock_client.aclose()
        app.state.http_client = None


def test_all_endpoints_and_caching() -> None:
    """Verify all public intelligence endpoints, validation errors, and TTL cache behavior."""
    asyncio.run(_run_api_suite())


def test_rapidapi_proxy_secret_middleware(monkeypatch) -> None:
    """Verify X-RapidAPI-Proxy-Secret protection when RAPIDAPI_PROXY_SECRET is configured."""
    asyncio.run(_run_secret_guard_check(monkeypatch))
