"""
Cliente para buscar dados do Brasileirao via CBF e football-data.org v4.

football-data.org requer FOOTBALL_DATA_TOKEN quando usado como fallback.
Documentacao football-data: https://docs.football-data.org/general/v4/index.html
"""

import json
import os
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any

from club_assets import escudo_do_time
from club_identity import nome_popular_cbf, uf_cbf
from env_config import carregar_env_local
from normalizacao import normalizar_posicao_jogador, ordenar_artilharia
from temporada import temporada_brasileirao_atual

carregar_env_local()


API_BASE = "https://api.football-data.org/v4"
COMPETITION = "BSA"
CBF_COMPETITION_URL = (
    "https://www.cbf.com.br/futebol-brasileiro/tabelas/campeonato-brasileiro/serie-a/{temporada}?documento=IMT"
)
CBF_SCORERS_URL = "https://www.cbf.com.br/api/cbf/artilheiros/42/1/{temporada}/{pagina}"
GE_COMPETITION_URL = "https://ge.globo.com/futebol/brasileirao-serie-a/"
GE_ROUND_URL = "https://api.globoesporte.globo.com/tabela/{uuid}/fase/{fase}/rodada/{rodada}/jogos/"

STATUS_PARTIDA_MAPA: dict[str, str] = {
    "SCHEDULED": "agendada",
    "TIMED": "agendada",
    "IN_PLAY": "em_andamento",
    "PAUSED": "intervalo",
    "FINISHED": "encerrada",
    "AWARDED": "encerrada",
    "POSTPONED": "adiada",
    "SUSPENDED": "suspensa",
    "CANCELLED": "cancelada",
}


def _get_token() -> str:
    token = os.environ.get("FOOTBALL_DATA_TOKEN", "").strip()
    if not token:
        raise OSError(
            "Variavel FOOTBALL_DATA_TOKEN nao definida. "
            "Cadastre-se em https://www.football-data.org/client/register e defina o token."
        )
    return token


def _fetch(url: str, tentativas: int = 3) -> dict[str, Any]:
    token = _get_token()
    req = urllib.request.Request(url, headers={"X-Auth-Token": token})
    for tentativa in range(1, tentativas + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            if e.code not in {429, 500, 502, 503, 504} or tentativa == tentativas:
                raise ConnectionError(f"API retornou HTTP {e.code}: {e.reason} - {body}") from e
        except urllib.error.URLError as e:
            if tentativa == tentativas:
                raise ConnectionError(f"Erro de conexao com a API: {e.reason}") from e
        time.sleep(2 ** (tentativa - 1))

    if "errorCode" in data:
        raise ValueError(f"API retornou erro: {data.get('message', data)}")

    return data


def _cor_padrao(sigla: str) -> str:
    cores: dict[str, str] = {
        "COR": "#000000",
        "FLA": "#E11D1D",
        "PAL": "#006437",
        "SAO": "#FF0000",
        "SAN": "#000000",
        "RBB": "#E30613",
        "MIR": "#FFD700",
        "FLU": "#7B0023",
        "VAS": "#000000",
        "BOT": "#000000",
        "CRU": "#003DA5",
        "CAM": "#000000",
        "BAH": "#004A99",
        "VIT": "#E11D1D",
        "GRE": "#0080C8",
        "INT": "#E30613",
        "CFC": "#006633",
        "CAP": "#E11D1D",
        "CHA": "#008000",
        "REM": "#00008B",
        "CEA": "#1a1a2e",
        "FOR": "#004A99",
        "JUV": "#006633",
        "SPO": "#E30613",
        "NOV": "#E30613",
        "AME": "#006633",
        "CUI": "#006437",
        "GOI": "#006437",
        "AVA": "#004A99",
    }
    return cores.get(sigla.upper(), "#64748b")


SIGLAS_MAPA: dict[str, str] = {
    "CR Flamengo": "FLA",
    "Flamengo": "FLA",
    "SE Palmeiras": "PAL",
    "Palmeiras": "PAL",
    "Cruzeiro EC": "CRU",
    "Cruzeiro": "CRU",
    "Coritiba FBC": "CFC",
    "Mirassol FC": "MIR",
    "Mirassol": "MIR",
    "Fluminense FC": "FLU",
    "Fluminense": "FLU",
    "Botafogo FR": "BOT",
    "Botafogo": "BOT",
    "EC Bahia": "BAH",
    "Bahia": "BAH",
    "São Paulo FC": "SAO",
    "Sao Paulo": "SAO",
    "São Paulo": "SAO",
    "Grêmio FBPA": "GRE",
    "Gremio": "GRE",
    "Grêmio": "GRE",
    "Red Bull Bragantino": "RBB",
    "Bragantino": "RBB",
    "RB Bragantino": "RBB",
    "Clube Atlético Mineiro": "CAM",
    "Atlético Mineiro": "CAM",
    "CA Mineiro": "CAM",
    "Atletico-MG": "CAM",
    "Atlético-MG": "CAM",
    "Santos FC": "SAN",
    "Santos": "SAN",
    "SC Corinthians": "COR",
    "Corinthians": "COR",
    "SC Corinthians Paulista": "COR",
    "CR Vasco da Gama": "VAS",
    "Vasco da Gama": "VAS",
    "Vasco": "VAS",
    "EC Vitória": "VIT",
    "Vitoria": "VIT",
    "Vitória": "VIT",
    "SC Internacional": "INT",
    "Internacional": "INT",
    "Ceará SC": "CEA",
    "Ceara": "CEA",
    "Ceará": "CEA",
    "Fortaleza EC": "FOR",
    "Fortaleza": "FOR",
    "EC Juventude": "JUV",
    "Juventude": "JUV",
    "Sport Club do Recife": "SPO",
    "Sport Recife": "SPO",
    "Sport": "SPO",
    "Coritiba FC": "CFC",
    "Coritiba": "CFC",
    "EC Noroeste": "NOV",
    "Noroeste": "NOV",
    "América MG": "AME",
    "América Mineiro": "AME",
    "Cuiabá EC": "CUI",
    "Cuiaba": "CUI",
    "Cuiabá": "CUI",
    "Goiás EC": "GOI",
    "Goias": "GOI",
    "Goiás": "GOI",
    "Athletico Paranaense": "CAP",
    "Athletico-PR": "CAP",
    "CA Paranaense": "CAP",
    "Chapecoense AF": "CHA",
    "Chapecoense": "CHA",
    "Clube do Remo": "REM",
    "Remo": "REM",
    "Avaí FC": "AVA",
    "Avai": "AVA",
}

SIGLAS_OFICIAIS_MAPA: dict[str, str] = {
    "PAU": "SAO",
    "FBP": "GRE",
    "SCI": "INT",
    "CRE": "REM",
}


def _sigla_por_nome(nome: str) -> str | None:
    if nome in SIGLAS_MAPA:
        return SIGLAS_MAPA[nome]
    for chave, sigla in SIGLAS_MAPA.items():
        if chave.lower() in nome.lower() or nome.lower() in chave.lower():
            return sigla
    return None


def _sigla_de(nome: str) -> str:
    sigla = _sigla_por_nome(nome)
    if sigla:
        return sigla
    return nome[:3].upper()


def _normalizar_sigla_oficial(sigla: str) -> str:
    return SIGLAS_OFICIAIS_MAPA.get(sigla.upper(), sigla.upper())


def _sigla_do_time(team: dict[str, Any], nome: str) -> str:
    sigla_nome = _sigla_por_nome(nome)
    if sigla_nome:
        return sigla_nome

    tla = str(team.get("tla") or "").strip().upper()
    if 2 <= len(tla) <= 4 and tla.isascii() and tla.isalpha():
        return _normalizar_sigla_oficial(tla)
    return _sigla_de(nome)


def _estado_de(sigla: str) -> str:
    estado_cbf = uf_cbf(sigla)
    if estado_cbf:
        return estado_cbf

    estados: dict[str, str] = {
        "FLA": "RJ",
        "PAL": "SP",
        "CRU": "MG",
        "MIR": "SP",
        "FLU": "RJ",
        "BOT": "RJ",
        "BAH": "BA",
        "SAO": "SP",
        "GRE": "RS",
        "RBB": "SP",
        "CAM": "MG",
        "SAN": "SP",
        "COR": "SP",
        "VAS": "RJ",
        "VIT": "BA",
        "INT": "RS",
        "CEA": "CE",
        "FOR": "CE",
        "JUV": "RS",
        "SPO": "PE",
        "CFC": "PR",
        "AME": "MG",
        "CUI": "MT",
        "GOI": "GO",
        "CAP": "PR",
        "AVA": "SC",
        "CHA": "SC",
        "REM": "PA",
    }
    return estados.get(sigla.upper(), "??")


NOMES_CBF_COM_CODIFICACAO_INVALIDA: dict[str, str] = {
    "Atl�tico Mineiro": "Atlético Mineiro",
    "Vit�ria": "Vitória",
    "S�o Paulo": "São Paulo",
    "Gr�mio": "Grêmio",
}


def _fetch_public(url: str, tentativas: int = 3) -> Any:
    req = urllib.request.Request(url, headers={"Accept": "application/json,text/html"})
    for tentativa in range(1, tentativas + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8")
                content_type = resp.headers.get("content-type", "")
            if "application/json" in content_type or body.lstrip().startswith("{"):
                return json.loads(body)
            return body
        except urllib.error.HTTPError as e:
            if e.code not in {429, 500, 502, 503, 504} or tentativa == tentativas:
                raise ConnectionError(f"CBF retornou HTTP {e.code}: {e.reason}") from e
        except urllib.error.URLError as e:
            if tentativa == tentativas:
                raise ConnectionError(f"Erro de conexao com a CBF: {e.reason}") from e
        time.sleep(2 ** (tentativa - 1))

    raise ConnectionError("Nao foi possivel buscar dados da CBF")


def _extrair_array_next(html: str, chave: str, marcador_final: str) -> list[dict[str, Any]]:
    padrao = rf"\\\"{chave}\\\":\[(.*?)\],\\\"{marcador_final}\\\""
    match = re.search(padrao, html)
    if not match:
        raise ValueError(f"Payload da CBF nao contem '{chave}'")

    payload = "[" + match.group(1).replace('\\"', '"') + "]"
    data = json.loads(payload)
    if not isinstance(data, list):
        raise ValueError(f"Payload da CBF para '{chave}' nao e uma lista")
    return data


def _display_nome(nome: str) -> str:
    nome_limpo = NOMES_CBF_COM_CODIFICACAO_INVALIDA.get(nome, nome).strip()
    sigla = _sigla_por_nome(nome_limpo)
    return nome_popular_cbf(sigla, nome_limpo) if sigla else nome_limpo


def _nome_clube_cbf(nome: str) -> str:
    return re.sub(r"\s*-\s*[A-Z]{2}$", "", nome).strip()


def _normalizar_linha_cbf(item: dict[str, Any]) -> dict[str, Any]:
    nome = str(item["time"])
    nome_exibir = _display_nome(nome)
    sigla = _sigla_de(nome_exibir)
    jogos = int(item["jogos"])
    vitorias = int(item["vitorias"])
    empates = int(item["empates"])
    derrotas = int(item["derrotas"])
    gols_pro = int(item["gols_pro"])
    gols_contra = int(item["gols_contra"])
    pontos = int(item["pontos"])

    return {
        "posicao": int(item["posicao"]),
        "time": nome_exibir,
        "sigla": sigla,
        "estado": str(item.get("uf_time") or _estado_de(sigla)),
        "cor": _cor_padrao(sigla),
        "escudo": escudo_do_time(sigla, item.get("escudo")),
        "jogos": jogos,
        "vitorias": vitorias,
        "empates": empates,
        "derrotas": derrotas,
        "gols_pro": gols_pro,
        "gols_contra": gols_contra,
        "saldo": gols_pro - gols_contra,
        "pontos": pontos,
        "aproveitamento": round(pontos / (jogos * 3) * 100, 1) if jogos > 0 else 0.0,
    }


def _buscar_pagina_cbf(temporada: str) -> str:
    html = _fetch_public(CBF_COMPETITION_URL.format(temporada=temporada))
    if not isinstance(html, str):
        raise ValueError("CBF retornou pagina da competicao invalida")
    ano = re.search(r'\\"currentYear\\":\\"(\d{4})\\"', html)
    if not ano or ano.group(1) != temporada:
        raise ValueError(f"CBF nao confirmou a temporada {temporada}")
    return html


def buscar_classificacao_cbf(temporada: str | None = None) -> list[dict[str, Any]]:
    temporada = temporada or temporada_brasileirao_atual()
    tabela = _extrair_array_next(_buscar_pagina_cbf(temporada), "data", "message")
    classificacao = [_normalizar_linha_cbf(item) for item in tabela if "cod_time" in item and "pontos" in item]
    if len(classificacao) != 20:
        raise ValueError("CBF retornou classificacao incompleta")
    return classificacao


def _validar_inicio_edicao(inicio: Any, temporada: str, fonte: str) -> None:
    try:
        ano = str(date.fromisoformat(inicio).year)
    except (TypeError, ValueError):
        ano = None
    if ano != temporada:
        raise ValueError(f"{fonte} nao confirmou a temporada {temporada}")


def extrair_classificacao_ge(html: str, *, temporada: str | None = None) -> list[dict[str, Any]]:
    match = re.search(r"const classificacao\s*=\s*(\{.*?\});", html, flags=re.DOTALL)
    if not match:
        raise ValueError("ge nao publicou o payload da classificacao")
    payload = json.loads(match.group(1))
    if temporada is not None:
        edicao = payload.get("edicao") if isinstance(payload, dict) else None
        inicio = edicao.get("data_inicio") if isinstance(edicao, dict) else None
        _validar_inicio_edicao(inicio, temporada, "ge")
    linhas = payload.get("classificacao") if isinstance(payload, dict) else None
    if not isinstance(linhas, list) or len(linhas) != 20:
        raise ValueError("ge retornou classificacao incompleta")

    classificacao: list[dict[str, Any]] = []
    for linha in linhas:
        nome = _display_nome(str(linha["nome_popular"]))
        sigla = _normalizar_sigla_oficial(str(linha.get("sigla") or _sigla_de(nome)))
        pontos = int(linha["pontos"])
        jogos = int(linha["jogos"])
        classificacao.append(
            {
                "posicao": int(linha["ordem"]),
                "time": nome,
                "sigla": sigla,
                "estado": _estado_de(sigla),
                "cor": _cor_padrao(sigla),
                "escudo": escudo_do_time(sigla),
                "jogos": jogos,
                "vitorias": int(linha["vitorias"]),
                "empates": int(linha["empates"]),
                "derrotas": int(linha["derrotas"]),
                "gols_pro": int(linha["gols_pro"]),
                "gols_contra": int(linha["gols_contra"]),
                "saldo": int(linha["saldo_gols"]),
                "pontos": pontos,
                "aproveitamento": round(pontos / (jogos * 3) * 100, 1) if jogos else 0.0,
            }
        )
    return classificacao


def buscar_classificacao_ge(temporada: str | None = None) -> list[dict[str, Any]]:
    html = _fetch_public(GE_COMPETITION_URL)
    if not isinstance(html, str):
        raise ValueError("ge retornou payload de classificacao invalido")
    return extrair_classificacao_ge(html, temporada=temporada or temporada_brasileirao_atual())


def extrair_configuracao_ge(html: str) -> tuple[str, str]:
    uuid = re.search(r'tUUID:\s*"([^"]+)"', html)
    fase = re.search(r"const fase\s*=\s*(\{.*?\});", html, flags=re.DOTALL)
    if not uuid or not fase:
        raise ValueError("ge nao publicou a configuracao das rodadas")
    payload_fase = json.loads(fase.group(1))
    slug = payload_fase.get("slug") if isinstance(payload_fase, dict) else None
    if not isinstance(slug, str) or not slug:
        raise ValueError("ge nao publicou a fase da competicao")
    return uuid.group(1), slug


def normalizar_partida_ge(item: dict[str, Any], rodada: int) -> dict[str, Any]:
    equipes = item.get("equipes") or {}
    mandante = equipes.get("mandante") or {}
    visitante = equipes.get("visitante") or {}
    nome_mandante = str(mandante.get("nome_popular") or "")
    nome_visitante = str(visitante.get("nome_popular") or "")
    if not nome_mandante or not nome_visitante:
        raise ValueError("Partida do ge possui clube ausente")

    broadcast = ((item.get("transmissao") or {}).get("broadcast") or {}).get("id")
    status_externo = str(broadcast or "").upper()
    status_mapa = {
        "ENCERRADA": "encerrada",
        "EM_ANDAMENTO": "em_andamento",
        "INTERVALO": "intervalo",
        "ADIADA": "adiada",
        "SUSPENSA": "suspensa",
        "CANCELADA": "cancelada",
    }
    status = status_mapa.get(status_externo)
    if status is None:
        status = "em_andamento" if item.get("jogo_ja_comecou") else "agendada"

    gols_mandante = item.get("placar_oficial_mandante")
    gols_visitante = item.get("placar_oficial_visitante")
    if status != "encerrada":
        gols_mandante = gols_mandante if isinstance(gols_mandante, int) else None
        gols_visitante = gols_visitante if isinstance(gols_visitante, int) else None
    elif not isinstance(gols_mandante, int) or not isinstance(gols_visitante, int):
        raise ValueError("Partida encerrada do ge possui placar ausente ou invalido")

    inicio_local = datetime.fromisoformat(str(item["data_realizacao"])).replace(tzinfo=timezone(-timedelta(hours=3)))
    inicio_utc = inicio_local.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return {
        "id": int(item["id"]),
        "rodada": rodada,
        "inicio_em": inicio_utc,
        "status": status,
        "mandante": _normalizar_sigla_oficial(str(mandante.get("sigla") or _sigla_de(nome_mandante))),
        "visitante": _normalizar_sigla_oficial(str(visitante.get("sigla") or _sigla_de(nome_visitante))),
        "placar": {"mandante": gols_mandante, "visitante": gols_visitante},
    }


def buscar_partidas_ge(temporada: str | None = None) -> list[dict[str, Any]]:
    temporada = temporada or temporada_brasileirao_atual()
    html = _fetch_public(GE_COMPETITION_URL)
    if not isinstance(html, str):
        raise ValueError("ge retornou pagina da competicao invalida")
    uuid, fase = extrair_configuracao_ge(html)
    if not fase.endswith(f"-{temporada}"):
        raise ValueError(f"ge nao confirmou a temporada {temporada} na agenda")

    def buscar_rodada(rodada: int) -> list[dict[str, Any]]:
        url = GE_ROUND_URL.format(uuid=uuid, fase=fase, rodada=rodada)
        payload = _fetch_public(url)
        if not isinstance(payload, list):
            raise ValueError(f"ge retornou rodada {rodada} invalida")
        return [normalizar_partida_ge(item, rodada) for item in payload if item.get("data_realizacao")]

    with ThreadPoolExecutor(max_workers=8) as executor:
        rodadas = executor.map(buscar_rodada, range(1, 39))
        partidas = [partida for rodada in rodadas for partida in rodada]
    partidas.sort(key=lambda partida: (partida["rodada"], partida["inicio_em"], partida["id"]))
    return partidas


def extrair_rodada_atual_cbf(html: str) -> int:
    """Extrai a rodada publicada pela CBF do HTML/Next payload."""
    texto = html.replace('\\"', '"')

    for option in re.finditer(r"<option\b(?P<atributos>[^>]*)>", texto, flags=re.IGNORECASE):
        atributos = option.group("atributos")
        if not re.search(r"\bselected(?:\s*=\s*(?:['\"][^'\"]*['\"]|[^\s>]+))?", atributos, re.IGNORECASE):
            continue
        value = re.search(r"\bvalue\s*=\s*['\"](\d{1,2})['\"]", atributos, re.IGNORECASE)
        if value and 1 <= int(value.group(1)) <= 38:
            return int(value.group(1))

    padroes = (
        r'"(?:rodada_atual|rodadaAtual|numero_rodada|numeroRodada)"\s*:\s*(\d{1,2})',
        r"Rodada\s*:?\s*(?:<(?!/?option\b|!--)[^>]+>\s*)*(\d{1,2})",
    )
    for padrao in padroes:
        match = re.search(padrao, texto, flags=re.IGNORECASE)
        if not match:
            continue
        rodada = int(match.group(1))
        if 1 <= rodada <= 38:
            return rodada
    raise ValueError("Payload da CBF nao contem a rodada atual")


def buscar_rodada_atual_cbf(temporada: str | None = None) -> int:
    temporada = temporada or temporada_brasileirao_atual()
    return extrair_rodada_atual_cbf(_buscar_pagina_cbf(temporada))


def _normalizar_artilheiro_cbf(item: dict[str, Any]) -> dict[str, Any]:
    clube = item.get("clube") or {}
    nome_clube = _nome_clube_cbf(str(clube.get("nome") or ""))
    nome_exibir = _display_nome(nome_clube)
    sigla = _sigla_de(nome_exibir) if nome_exibir else "???"

    return {
        "jogador": item.get("apelido") or item.get("nome") or "Desconhecido",
        "time": nome_exibir,
        "sigla": sigla,
        "posicao": normalizar_posicao_jogador(None),
        "gols": int(item.get("gols") or 0),
    }


def buscar_artilharia_cbf(temporada: str | None = None, limite: int = 20) -> list[dict[str, Any]]:
    temporada = temporada or temporada_brasileirao_atual()
    artilheiros: list[dict[str, Any]] = []
    pagina = 1

    # Le tambem as paginas que ainda podem empatar com o ultimo colocado do corte:
    # a CBF muda a ordem dos empatados entre consultas.
    while len(artilheiros) < limite or artilheiros[-1]["gols"] == artilheiros[limite - 1]["gols"]:
        data = _fetch_public(CBF_SCORERS_URL.format(temporada=temporada, pagina=pagina))
        if not isinstance(data, dict):
            raise ValueError("CBF retornou payload de artilharia invalido")

        atletas = data.get("atletas")
        if not isinstance(atletas, list) or not atletas:
            break

        artilheiros.extend(_normalizar_artilheiro_cbf(item) for item in atletas)
        meta = data.get("meta")
        meta_item = meta[0] if isinstance(meta, list) and meta else meta if isinstance(meta, dict) else {}
        total_paginas = int(meta_item.get("total") or pagina)
        if pagina >= total_paginas:
            break
        pagina += 1

    ordenar_artilharia(artilheiros)
    return artilheiros[:limite]


def _normalizar_linha_classificacao(item: dict[str, Any]) -> dict[str, Any]:
    team = item["team"]
    nome = team["name"]
    nome_exibir = _display_nome(nome)
    sigla = _sigla_do_time(team, nome)
    jogos = item["playedGames"]
    vitorias = item["won"]
    empates = item["draw"]
    derrotas = item["lost"]
    gols_pro = item["goalsFor"]
    gols_contra = item["goalsAgainst"]
    pontos = item["points"]

    return {
        "posicao": item["position"],
        "time": nome_exibir,
        "sigla": sigla,
        "estado": _estado_de(sigla),
        "cor": _cor_padrao(sigla),
        "escudo": escudo_do_time(sigla, team.get("crest")),
        "jogos": jogos,
        "vitorias": vitorias,
        "empates": empates,
        "derrotas": derrotas,
        "gols_pro": gols_pro,
        "gols_contra": gols_contra,
        "saldo": gols_pro - gols_contra,
        "pontos": pontos,
        "aproveitamento": round(pontos / (jogos * 3) * 100, 1) if jogos > 0 else 0.0,
    }


def _validar_edicao_football_data(edicao: Any, temporada: str) -> None:
    inicio = edicao.get("startDate") if isinstance(edicao, dict) else None
    _validar_inicio_edicao(inicio, temporada, "football-data.org")


def _buscar_standings(temporada: str, rodada: int | None = None) -> list[dict[str, Any]]:
    url = f"{API_BASE}/competitions/{COMPETITION}/standings?season={temporada}"
    if rodada is not None:
        url += f"&matchday={rodada}"
    data = _fetch(url)
    _validar_edicao_football_data(data.get("season"), temporada)

    standings = data.get("standings") or []
    total = next((item for item in standings if item.get("type") == "TOTAL"), standings[0] if standings else None)
    if not isinstance(total, dict) or not isinstance(total.get("table"), list):
        raise ValueError("API retornou standings vazio ou invalido")

    return total["table"]


def _buscar_partidas(temporada: str) -> list[dict[str, Any]]:
    url = f"{API_BASE}/competitions/{COMPETITION}/matches?season={temporada}"
    data = _fetch(url)
    matches = data.get("matches")
    if not isinstance(matches, list):
        raise ValueError("API retornou matches invalido")
    for partida in matches:
        _validar_edicao_football_data(partida.get("season"), temporada)
    return matches


def normalizar_status_partida(status: str) -> str:
    try:
        return STATUS_PARTIDA_MAPA[status.strip().upper()]
    except (AttributeError, KeyError) as exc:
        raise ValueError(f"Status de partida desconhecido: {status!r}") from exc


def normalizar_partida_football_data(item: dict[str, Any]) -> dict[str, Any]:
    home_team = item.get("homeTeam") or {}
    away_team = item.get("awayTeam") or {}
    home_name = str(home_team.get("name") or "").strip()
    away_name = str(away_team.get("name") or "").strip()
    if not home_name or not away_name:
        raise ValueError("Partida possui clube ausente")

    placar_externo = (item.get("score") or {}).get("fullTime") or {}
    gols_mandante = placar_externo.get("home")
    gols_visitante = placar_externo.get("away")
    status = normalizar_status_partida(str(item.get("status") or ""))
    if status == "encerrada" and (
        not isinstance(gols_mandante, int)
        or isinstance(gols_mandante, bool)
        or not isinstance(gols_visitante, int)
        or isinstance(gols_visitante, bool)
    ):
        raise ValueError("Partida encerrada possui placar ausente ou invalido")

    return {
        "id": int(item["id"]),
        "rodada": int(item["matchday"]),
        "inicio_em": str(item["utcDate"]),
        "status": status,
        "mandante": _sigla_do_time(home_team, home_name),
        "visitante": _sigla_do_time(away_team, away_name),
        "placar": {
            "mandante": gols_mandante
            if isinstance(gols_mandante, int) and not isinstance(gols_mandante, bool)
            else None,
            "visitante": gols_visitante
            if isinstance(gols_visitante, int) and not isinstance(gols_visitante, bool)
            else None,
        },
    }


def buscar_partidas(temporada: str | None = None) -> list[dict[str, Any]]:
    temporada = temporada or temporada_brasileirao_atual()
    partidas = [normalizar_partida_football_data(item) for item in _buscar_partidas(temporada)]
    partidas.sort(key=lambda partida: (partida["rodada"], partida["inicio_em"], partida["id"]))
    return partidas


def buscar_rodada_atual_football_data(temporada: str | None = None) -> int:
    temporada = temporada or temporada_brasileirao_atual()
    data = _fetch(f"{API_BASE}/competitions/{COMPETITION}")
    edicao = data.get("currentSeason")
    _validar_edicao_football_data(edicao, temporada)
    rodada = edicao.get("currentMatchday")
    if not isinstance(rodada, int) or isinstance(rodada, bool) or not 1 <= rodada <= 38:
        raise ValueError("football-data.org retornou rodada atual invalida")
    return rodada


def _registrar_estatisticas_time(classificacao: dict[str, Any], gols_pro: int, gols_contra: int) -> None:
    classificacao["jogos"] += 1
    classificacao["gols_pro"] += gols_pro
    classificacao["gols_contra"] += gols_contra
    classificacao["saldo"] = classificacao["gols_pro"] - classificacao["gols_contra"]

    if gols_pro > gols_contra:
        classificacao["vitorias"] += 1
        classificacao["pontos"] += 3
    elif gols_pro == gols_contra:
        classificacao["empates"] += 1
        classificacao["pontos"] += 1
    else:
        classificacao["derrotas"] += 1

    jogos = classificacao["jogos"]
    pontos = classificacao["pontos"]
    classificacao["aproveitamento"] = round(pontos / (jogos * 3) * 100, 1) if jogos > 0 else 0.0


def _criar_base_time(team: dict[str, Any], posicao_inicial: int = 999) -> dict[str, Any]:
    nome = team["name"]
    nome_exibir = _display_nome(nome)
    sigla = _sigla_do_time(team, nome)

    return {
        "posicao": posicao_inicial,
        "time": nome_exibir,
        "sigla": sigla,
        "estado": _estado_de(sigla),
        "cor": _cor_padrao(sigla),
        "escudo": escudo_do_time(sigla, team.get("crest")),
        "jogos": 0,
        "vitorias": 0,
        "empates": 0,
        "derrotas": 0,
        "gols_pro": 0,
        "gols_contra": 0,
        "saldo": 0,
        "pontos": 0,
        "aproveitamento": 0.0,
        "_seed_posicao": posicao_inicial,
    }


def _classificacao_dos_jogos(
    tabela_standings: list[dict[str, Any]],
    partidas: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    classificacao_por_id: dict[int, dict[str, Any]] = {}
    classificacao_base = [_normalizar_linha_classificacao(item) for item in tabela_standings]

    for item in tabela_standings:
        team = item["team"]
        team_id = int(team["id"])
        base = _criar_base_time(team, posicao_inicial=item["position"])
        classificacao_por_id[team_id] = base

    partidas_finalizadas = [partida for partida in partidas if partida.get("status") == "FINISHED"]
    if not partidas_finalizadas:
        return classificacao_base

    for partida in partidas_finalizadas:
        home_team = partida["homeTeam"]
        away_team = partida["awayTeam"]
        home_id = int(home_team["id"])
        away_id = int(away_team["id"])

        if home_id not in classificacao_por_id:
            classificacao_por_id[home_id] = _criar_base_time(home_team)
        if away_id not in classificacao_por_id:
            classificacao_por_id[away_id] = _criar_base_time(away_team)

        placar = partida.get("score", {}).get("fullTime", {})
        gols_casa = placar.get("home")
        gols_fora = placar.get("away")
        if not isinstance(gols_casa, int) or not isinstance(gols_fora, int):
            raise ValueError("Partida finalizada possui placar ausente ou invalido")

        _registrar_estatisticas_time(classificacao_por_id[home_id], gols_casa, gols_fora)
        _registrar_estatisticas_time(classificacao_por_id[away_id], gols_fora, gols_casa)

    classificacao = list(classificacao_por_id.values())
    classificacao.sort(
        key=lambda time: (
            -time["pontos"],
            -time["vitorias"],
            -time["saldo"],
            -time["gols_pro"],
            time["_seed_posicao"],
            time["time"],
        )
    )

    for index, clube in enumerate(classificacao, start=1):
        clube["posicao"] = index
        clube.pop("_seed_posicao", None)

    return classificacao


def buscar_classificacao(temporada: str | None = None) -> list[dict[str, Any]]:
    temporada = temporada or temporada_brasileirao_atual()
    tabela_standings = _buscar_standings(temporada)
    return [_normalizar_linha_classificacao(item) for item in tabela_standings]


def buscar_classificacao_por_rodada(
    temporada: str | None = None,
    rodada: int | None = None,
) -> list[dict[str, Any]]:
    if not isinstance(rodada, int) or isinstance(rodada, bool) or not 1 <= rodada <= 38:
        raise ValueError("rodada deve ser um inteiro entre 1 e 38")
    temporada = temporada or temporada_brasileirao_atual()
    tabela_standings = _buscar_standings(temporada, rodada)
    return [_normalizar_linha_classificacao(item) for item in tabela_standings]


def buscar_artilharia(temporada: str | None = None, limite: int = 20) -> list[dict[str, Any]]:
    temporada = temporada or temporada_brasileirao_atual()
    url = f"{API_BASE}/competitions/{COMPETITION}/scorers?season={temporada}&limit={limite}"
    data = _fetch(url)
    _validar_edicao_football_data(data.get("season"), temporada)

    resultado = []
    for item in data.get("scorers", []):
        player = item["player"]
        team = item.get("team", {})
        team_name = team.get("name", "")
        team_name_exibir = _display_nome(team_name)
        sigla = _sigla_do_time(team, team_name) if team_name else "???"

        posicao_raw = player.get("section") or player.get("position") or ""
        posicao = normalizar_posicao_jogador(posicao_raw)

        gols = item.get("goals") or item.get("numberOfGoals") or 0

        resultado.append(
            {
                "jogador": player.get("name", "Desconhecido"),
                "time": team_name_exibir,
                "sigla": sigla,
                "posicao": posicao,
                "gols": gols,
            }
        )

    return resultado
