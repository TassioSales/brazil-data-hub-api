# Brazil Data Hub API

[![RapidAPI Hub](https://img.shields.io/badge/RapidAPI_Hub-Subscribe_Now-0055DA?style=for-the-badge&logo=rapidapi&logoColor=white)](https://rapidapi.com/TassioSales-L3Mb6RmjY/api/brazil-data-hub)
[![Live API](https://img.shields.io/badge/Vercel-Live_Swagger_Docs-000000?style=for-the-badge&logo=vercel&logoColor=white)](https://brazil-data-hub-api.vercel.app/docs)

Unified FastAPI microservice consolidating official Brazilian public data feeds into clean, normalized JSON endpoints — live on **Vercel** (`https://brazil-data-hub-api.vercel.app`) and available on [**RapidAPI Hub**](https://rapidapi.com/TassioSales-L3Mb6RmjY/api/brazil-data-hub).

## Endpoints

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Service overview and endpoint catalog |
| `GET` | `/health` | Health check and RapidAPI secret enforcement status |
| `GET` | `/v1/cnpj/{cnpj}` | Single CNPJ company profile + QSA partners (`BrasilAPI`) |
| `POST` | `/v1/cnpj/batch` | Batch lookup of up to 10 CNPJs |
| `GET` | `/v1/fipe/brands/{vehicle_type}` | FIPE vehicle brands (`carros`, `motos`, `caminhoes`) |
| `GET` | `/v1/banks` | Brazilian banks directory (`ISPB` & `COMPE` codes) |
| `GET` | `/v1/bcb/indicators` | Central Bank (BCB SGS) macro & PTAX FX series (`SELIC`, `IPCA`, `CDI`, `USD_PTAX`, `EUR_PTAX`, `IGPM`) |
| `GET` | `/v1/ibge/states` | All 27 Brazilian states & regions (`IBGE`) |
| `GET` | `/v1/ibge/municipalities/{uf}` | Municipalities for a 2-letter state code (`IBGE`) |
| `GET` | `/v1/holidays/{year}` | Brazilian national holidays (`BrasilAPI`) |
| `GET` | `/v1/pncp/tenders` | Live public tenders classified & scored by sector (`PNCP`) |

## Local Run & Tests

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
python -m pytest -q
```

## Free Cloud Deploy

### Option A: Vercel (Serverless Python)
1. Push this repository to GitHub (`brazil-data-hub-api`).
2. Import it at [vercel.com/new](https://vercel.com/new) (no build configuration needed — `vercel.json` and `api/index.py` are preconfigured).
3. Add optional `RAPIDAPI_PROXY_SECRET` in Vercel Environment Variables once obtained from RapidAPI Studio.

### Option B: Render.com (Free Web Service)
1. Push to GitHub and choose **New -> Blueprint** at [dashboard.render.com](https://dashboard.render.com/) (`render.yaml` is preconfigured).
2. Add `RAPIDAPI_PROXY_SECRET` in Render Environment Variables after creating the API on RapidAPI.

## RapidAPI Hub Monetization Setup

1. Open [RapidAPI Studio](https://rapidapi.com/studio) -> **Add API Project**.
2. Choose **Import OpenAPI** and upload `openapi.json` (generated in the repo root).
3. Set Base URL to your deployed `https://<your-app>.vercel.app` (or Render URL).
4. Copy the **Proxy Secret** from RapidAPI Studio -> Security and set it as `RAPIDAPI_PROXY_SECRET` in Vercel/Render.
5. Suggested Pricing Tiers (`Plans -> Pricing`):
   - **Basic (Free):** `$0.00/mo` — `100` requests/month (hard limit for developer testing)
   - **Pro:** `$9.99/mo` — `10,000` requests/month (`$0.002` overage)
   - **Ultra:** `$29.99/mo` — `50,000` requests/month (`$0.001` overage)
   - **Mega:** `$79.99/mo` — `250,000` requests/month (`$0.0005` overage)
