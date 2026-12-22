NOMES_POPULARES_CBF: dict[str, str] = {
    "PAL": "Palmeiras",
    "FLA": "Flamengo",
    "CAP": "Athletico-PR",
    "FLU": "Fluminense",
    "CRU": "Cruzeiro",
    "BAH": "Bahia",
    "RBB": "Bragantino",
    "CAM": "Atlético-MG",
    "COR": "Corinthians",
    "CFC": "Coritiba",
    "BOT": "Botafogo",
    "VIT": "Vitória",
    "SAO": "São Paulo",
    "SAN": "Santos",
    "GRE": "Grêmio",
    "INT": "Internacional",
    "MIR": "Mirassol",
    "REM": "Remo",
    "VAS": "Vasco",
    "CHA": "Chapecoense",
}

UFS_CBF: dict[str, str] = {
    "PAL": "SP",
    "FLA": "RJ",
    "CAP": "PR",
    "FLU": "RJ",
    "CRU": "MG",
    "BAH": "BA",
    "RBB": "SP",
    "CAM": "MG",
    "COR": "SP",
    "CFC": "PR",
    "BOT": "RJ",
    "VIT": "BA",
    "SAO": "SP",
    "SAN": "SP",
    "GRE": "RS",
    "INT": "RS",
    "MIR": "SP",
    "REM": "PA",
    "VAS": "RJ",
    "CHA": "SC",
}


def nome_popular_cbf(sigla: str, fallback: str = "") -> str:
    return NOMES_POPULARES_CBF.get(sigla.upper(), fallback)


def uf_cbf(sigla: str, fallback: str = "") -> str:
    return UFS_CBF.get(sigla.upper(), fallback)
