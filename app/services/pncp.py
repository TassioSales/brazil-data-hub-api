"""Brazil PNCP public procurement tenders service."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Any

import httpx

BASE_URL = "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao"

SECTOR_PATTERNS: dict[str, list[str]] = {
    "TI & Software": [
        r"\bsoftware\b",
        r"\bsistemas?\s+(de\s+informa[çc][ãa]o|web|erp|crm|computaciona|eletr[ôo]nic|de\s+gest[ãa]o)\b",
        r"\bdesenvolvimento\s+de\s+(software|sistemas?|aplicativos?|web)\b",
        r"\baplicativos?\b",
        r"\bprograma[çc][ãa]o\b",
        r"\bplataformas?\s+digitai",
        r"\bapis?\b",
        r"\bmicrosservi[çc]os?\b",
        r"\berp\b",
        r"\bcloud\b",
        r"\bcomputa[çc][ãa]o\s+em\s+nuvem\b",
        r"\blicen[çc]as?\s+de\s+software\b",
        r"\binform[áa]tica\b",
        r"\btecnologia\s+da\s+informa[çc][ãa]o\b",
    ],
    "Dados & IA": [
        r"\binteligência artificial\b",
        r"\bia generativa\b",
        r"\bciência de dados\b",
        r"\banálise de dados\b",
        r"\bbusiness intelligence\b",
        r"\bpower bi\b",
        r"\banalytics\b",
        r"\bdashboards?\b",
        r"\bbanco de dados\b",
        r"\betl\b",
        r"\bmachine learning\b",
        r"\bdata warehouse\b",
        r"\bbig data\b",
        r"\bllms?\b",
    ],
    "Infraestrutura & Redes": [
        r"\bservidores?\b",
        r"\broteadores?\b",
        r"\bswitch(?:es)?\b",
        r"\bfirewall\b",
        r"\bredes? de computadores\b",
        r"\bcabeamento estruturado\b",
        r"\bfibra óptica\b",
        r"\bdatacenters?\b",
        r"\bbackup\b",
        r"\bsegurança da informação\b",
        r"\bvpn\b",
    ],
    "Hardware & Suporte": [
        r"\bcomputadores?\b",
        r"\bnotebooks?\b",
        r"\bworkstations?\b",
        r"\bnobreaks?\b",
        r"\bimpressoras?\b",
        r"\bhelp desk\b",
        r"\bsuporte técnico\b",
    ],
    "Saúde & Medicamentos": [
        r"\bmedicamentos?\b",
        r"\bfarmacêutic",
        r"\bhospitalar\b",
        r"\binsumos? médicos?\b",
        r"\bequipamentos? médicos?\b",
        r"\bvacinas?\b",
        r"\bodontológicos?\b",
    ],
    "Obras & Engenharia": [
        r"\bobras?\b",
        r"\breformas?\b",
        r"\bconstrução\b",
        r"\bpavimentação\b",
        r"\bengenharia civil\b",
        r"\bmanutenção predial\b",
    ],
    "Consultoria & Gestão": [
        r"\bconsultoria em gestão\b",
        r"\bauditoria independente\b",
        r"\bassessoria contábil\b",
        r"\btreinamento e capacitação\b",
        r"\bpesquisa de mercado\b",
    ],
}


def classify_tender(objeto: str) -> list[str]:
    """Classify a tender description into structured Brazilian procurement sectors."""
    obj_l = objeto.lower()
    matched = [
        cat
        for cat, patterns in SECTOR_PATTERNS.items()
        if any(re.search(pat, obj_l, re.IGNORECASE) for pat in patterns)
    ]

    is_health = "Saúde & Medicamentos" in matched
    has_software = bool(
        re.search(
            r"\b(software|sistema de gestão|prontuário eletrônico|ti hospitalar)\b",
            obj_l,
            re.IGNORECASE,
        )
    )
    if is_health and not has_software:
        matched = ["Saúde & Medicamentos"]
    return matched or ["Geral / Outros"]


def score_tender(valor: float, modalidade: str, categories: list[str]) -> int:
    """Assign an opportunity score (50..99) prioritizing tech & accessible contracts."""
    score = 50
    is_dispensa = "dispensa" in modalidade.lower()
    is_tech = any(
        c in {"TI & Software", "Dados & IA", "Infraestrutura & Redes", "Hardware & Suporte"}
        for c in categories
    )
    if is_dispensa:
        score += 20
    if is_tech and is_dispensa and 0 < valor <= 60000:
        score += 20
    elif valor > 100000:
        score += 15
    elif valor > 0:
        score += 10
    if is_tech:
        score += 10
    return min(99, score)


async def fetch_pncp_tenders(
    days_back: int = 2,
    max_pages_per_day: int = 2,
    uf_filter: list[str] | None = None,
    keywords: list[str] | None = None,
    categories_filter: list[str] | None = None,
    min_value_brl: float = 0.0,
    max_items: int = 50,
    logger: logging.Logger | None = None,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Fetch, filter, classify, and score Brazilian public tenders from PNCP."""
    log = logger or logging.getLogger("BrazilDataHub.PNCP")
    uf_set = {u.strip().upper() for u in (uf_filter or []) if u.strip()}
    kw_list = [k.strip().lower() for k in (keywords or []) if k.strip()]
    cat_set = {c.strip().lower() for c in (categories_filter or []) if c.strip()}

    # 8 = Dispensa de Licitação, 6 = Pregão Eletrônico, 9 = Inexigibilidade
    modalidades = [8, 6, 9]
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; BrazilDataHubAPI/1.0)",
        "Accept": "application/json",
    }

    owns_client = client is None
    http = client or httpx.AsyncClient(headers=headers, timeout=15.0)
    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    try:
        for day_offset in range(max(1, min(7, days_back))):
            if len(results) >= max_items:
                break
            date_str = (datetime.now() - timedelta(days=day_offset)).strftime("%Y%m%d")
            for mod in modalidades:
                if len(results) >= max_items:
                    break
                for page in range(1, max(1, min(5, max_pages_per_day)) + 1):
                    if len(results) >= max_items:
                        break
                    params = {
                        "dataInicial": date_str,
                        "dataFinal": date_str,
                        "codigoModalidadeContratacao": mod,
                        "pagina": page,
                        "tamanhoPagina": 50,
                    }
                    try:
                        if owns_client:
                            await asyncio.sleep(0.2)
                        resp = await http.get(BASE_URL, params=params)
                        if resp.status_code != 200:
                            break
                        payload = resp.json()
                        items = payload.get("data") or []
                        if not items:
                            break
                    except (httpx.HTTPError, ValueError) as exc:
                        log.warning(
                            "PNCP request error (%s mod=%s page=%s): %s", date_str, mod, page, exc
                        )
                        break

                    for it in items:
                        pid = str(it.get("numeroControlePNCP") or "")
                        if not pid or pid in seen_ids:
                            continue
                        seen_ids.add(pid)

                        valor = float(
                            it.get("valorTotalEstimado") or it.get("valorTotalHomologado") or 0.0
                        )
                        if valor < min_value_brl:
                            continue

                        objeto = str(it.get("objetoCompra") or "").strip()
                        if kw_list and not any(k in objeto.lower() for k in kw_list):
                            continue

                        orgao_data = it.get("orgaoEntidade") or {}
                        unidade_data = it.get("unidadeOrgao") or {}
                        uf = str(
                            unidade_data.get("ufSigla") or orgao_data.get("ufSigla") or "BR"
                        ).upper()
                        if uf_set and uf not in uf_set:
                            continue

                        cats = classify_tender(objeto)
                        if cat_set and not any(c.lower() in cat_set for c in cats):
                            continue

                        modalidade = str(it.get("modalidadeNome") or "Dispensa / Pregão")
                        link = it.get("linkSistemaOrigem") or f"https://pncp.gov.br/app/editais/{pid}"

                        results.append(
                            {
                                "id": pid,
                                "cnpj": orgao_data.get("cnpj") or "",
                                "orgao": orgao_data.get("razaoSocial") or "Órgão Público",
                                "municipio": unidade_data.get("municipioNome") or "Nacional",
                                "uf": uf,
                                "modalidade": modalidade,
                                "objeto": objeto,
                                "valor_brl": valor,
                                "data_publicacao": it.get("dataPublicacaoPncp") or "",
                                "data_fim_proposta": it.get("dataEncerramentoProposta") or "Aberto",
                                "categories": cats,
                                "primary_category": cats[0],
                                "opportunity_score": score_tender(valor, modalidade, cats),
                                "link": link,
                            }
                        )
                        if len(results) >= max_items:
                            break
    finally:
        if owns_client:
            await http.aclose()

    results.sort(key=lambda x: (x["opportunity_score"], x["valor_brl"]), reverse=True)
    return results
