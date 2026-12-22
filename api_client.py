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
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any

from clubes import CLUBES, Clube, ClubeDesconhecidoError, chave_alfabetica, clube_por_nome
from env_config import carregar_env_local
from normalizacao import normalizar_posicao_jogador, ordenar_artilharia
from temporada import temporada_brasileirao_atual

carregar_env_local()


class TemporadaIndisponivelError(ValueError):
    """A fonte respondeu, mas ainda nao publica (ou ja nao publica) a temporada pedida."""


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


def _linha_classificacao(
    clube: Clube,
    *,
    posicao: int,
    jogos: int,
    vitorias: int,
    empates: int,
    derrotas: int,
    gols_pro: int,
    gols_contra: int,
    pontos: int,
) -> dict[str, Any]:
    return {
        "posicao": posicao,
        "time": clube.nome,
        "sigla": clube.sigla,
        "estado": clube.uf,
        "cor": clube.cor,
        "escudo": clube.escudo,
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


def classificacao_sem_jogos(siglas: Iterable[str]) -> list[dict[str, Any]]:
    """Monta a tabela zerada de antes da estreia, em ordem alfabetica."""
    clubes = sorted((CLUBES[sigla] for sigla in set(siglas)), key=lambda clube: chave_alfabetica(clube.nome))
    zeros = dict.fromkeys(
        ("jogos", "vitorias", "empates", "derrotas", "gols_pro", "gols_contra", "pontos"),
        0,
    )
    return [_linha_classificacao(clube, posicao=posicao, **zeros) for posicao, clube in enumerate(clubes, start=1)]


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


def _normalizar_linha_cbf(item: dict[str, Any]) -> dict[str, Any]:
    return _linha_classificacao(
        clube_por_nome(item["time"]),
        posicao=int(item["posicao"]),
        jogos=int(item["jogos"]),
        vitorias=int(item["vitorias"]),
        empates=int(item["empates"]),
        derrotas=int(item["derrotas"]),
        gols_pro=int(item["gols_pro"]),
        gols_contra=int(item["gols_contra"]),
        pontos=int(item["pontos"]),
    )


def _buscar_pagina_cbf(temporada: str) -> str:
    html = _fetch_public(CBF_COMPETITION_URL.format(temporada=temporada))
    if not isinstance(html, str):
        raise ValueError("CBF retornou pagina da competicao invalida")
    ano = re.search(r'\\"currentYear\\":\\"(\d{4})\\"', html)
    if not ano or ano.group(1) != temporada:
        raise TemporadaIndisponivelError(f"CBF nao confirmou a temporada {temporada}")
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
        raise TemporadaIndisponivelError(f"{fonte} nao confirmou a temporada {temporada}")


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

    return [
        _linha_classificacao(
            clube_por_nome(linha["nome_popular"]),
            posicao=int(linha["ordem"]),
            jogos=int(linha["jogos"]),
            vitorias=int(linha["vitorias"]),
            empates=int(linha["empates"]),
            derrotas=int(linha["derrotas"]),
            gols_pro=int(linha["gols_pro"]),
            gols_contra=int(linha["gols_contra"]),
            pontos=int(linha["pontos"]),
        )
        for linha in linhas
    ]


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
    if not mandante.get("nome_popular") or not visitante.get("nome_popular"):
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
    partida = {
        "id": int(item["id"]),
        "rodada": rodada,
        "inicio_em": inicio_utc,
        "status": status,
        "mandante": clube_por_nome(mandante["nome_popular"]).sigla,
        "visitante": clube_por_nome(visitante["nome_popular"]).sigla,
        "placar": {"mandante": gols_mandante, "visitante": gols_visitante},
    }
    # Antes de confirmar o horario, o ge publica a data-base com 12:00 ficticio.
    if status == "agendada" and "hora_realizacao" in item and not item["hora_realizacao"]:
        partida["horario_definido"] = False
    return partida


def buscar_partidas_ge(temporada: str | None = None) -> list[dict[str, Any]]:
    temporada = temporada or temporada_brasileirao_atual()
    html = _fetch_public(GE_COMPETITION_URL)
    if not isinstance(html, str):
        raise ValueError("ge retornou pagina da competicao invalida")
    uuid, fase = extrair_configuracao_ge(html)
    if not fase.endswith(f"-{temporada}"):
        raise TemporadaIndisponivelError(f"ge nao confirmou a temporada {temporada} na agenda")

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
    clube = clube_por_nome((item.get("clube") or {}).get("nome"))
    return {
        "jogador": item.get("apelido") or item.get("nome") or "Desconhecido",
        "time": clube.nome,
        "sigla": clube.sigla,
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


def _clube_football_data(team: dict[str, Any]) -> Clube:
    """Identifica pelo nome; a sigla da fonte repete "COR" para Coritiba e Corinthians."""
    try:
        return clube_por_nome(team.get("name"))
    except ClubeDesconhecidoError:
        if team.get("shortName"):
            return clube_por_nome(team["shortName"])
        raise


def _normalizar_linha_classificacao(item: dict[str, Any]) -> dict[str, Any]:
    return _linha_classificacao(
        _clube_football_data(item["team"]),
        posicao=item["position"],
        jogos=item["playedGames"],
        vitorias=item["won"],
        empates=item["draw"],
        derrotas=item["lost"],
        gols_pro=item["goalsFor"],
        gols_contra=item["goalsAgainst"],
        pontos=item["points"],
    )


def _validar_edicao_football_data(edicao: Any, temporada: str) -> None:
    inicio = edicao.get("startDate") if isinstance(edicao, dict) else None
    _validar_inicio_edicao(inicio, temporada, "football-data.org")


def _buscar_standings(temporada: str) -> list[dict[str, Any]]:
    url = f"{API_BASE}/competitions/{COMPETITION}/standings?season={temporada}"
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
    if not home_team.get("name") or not away_team.get("name"):
        raise ValueError("Partida possui clube ausente")

    placar_externo = (item.get("score") or {}).get("fullTime") or {}
    gols_mandante = placar_externo.get("home")
    gols_visitante = placar_externo.get("away")
    status_externo = str(item.get("status") or "")
    status = normalizar_status_partida(status_externo)
    if status == "encerrada" and (
        not isinstance(gols_mandante, int)
        or isinstance(gols_mandante, bool)
        or not isinstance(gols_visitante, int)
        or isinstance(gols_visitante, bool)
    ):
        raise ValueError("Partida encerrada possui placar ausente ou invalido")

    partida = {
        "id": int(item["id"]),
        "rodada": int(item["matchday"]),
        "inicio_em": str(item["utcDate"]),
        "status": status,
        "mandante": _clube_football_data(home_team).sigla,
        "visitante": _clube_football_data(away_team).sigla,
        "placar": {
            "mandante": gols_mandante
            if isinstance(gols_mandante, int) and not isinstance(gols_mandante, bool)
            else None,
            "visitante": gols_visitante
            if isinstance(gols_visitante, int) and not isinstance(gols_visitante, bool)
            else None,
        },
    }
    if status_externo.strip().upper() == "SCHEDULED":
        # So a data e conhecida: meio-dia em Brasilia evita que 00:00 UTC caia no dia anterior.
        partida["inicio_em"] = f"{partida['inicio_em'][:10]}T15:00:00Z"
        partida["horario_definido"] = False
    return partida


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


def buscar_classificacao(temporada: str | None = None) -> list[dict[str, Any]]:
    temporada = temporada or temporada_brasileirao_atual()
    tabela_standings = _buscar_standings(temporada)
    return [_normalizar_linha_classificacao(item) for item in tabela_standings]


def buscar_artilharia(temporada: str | None = None, limite: int = 20) -> list[dict[str, Any]]:
    temporada = temporada or temporada_brasileirao_atual()
    url = f"{API_BASE}/competitions/{COMPETITION}/scorers?season={temporada}&limit={limite}"
    data = _fetch(url)
    _validar_edicao_football_data(data.get("season"), temporada)

    resultado = []
    for item in data.get("scorers", []):
        player = item["player"]
        clube = _clube_football_data(item.get("team") or {})

        posicao_raw = player.get("section") or player.get("position") or ""
        posicao = normalizar_posicao_jogador(posicao_raw)

        gols = item.get("goals") or item.get("numberOfGoals") or 0

        resultado.append(
            {
                "jogador": player.get("name", "Desconhecido"),
                "time": clube.nome,
                "sigla": clube.sigla,
                "posicao": posicao,
                "gols": gols,
            }
        )

    return resultado
