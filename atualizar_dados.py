"""
Busca dados atualizados do Brasileirao e grava em data/brasileirao.json.

Uso:
    python atualizar_dados.py
    python atualizar_dados.py --temporada 2027

Fonte padrao: CBF. Fallback opcional: football-data.org com FOOTBALL_DATA_TOKEN.
Fallback: se a API falhar, mantem os dados locais existentes.

Com o campeonato encerrado, a execucao manual tambem procura a temporada seguinte. A virada
so acontece com o calendario completo: a temporada encerrada vai para data/arquivo/<ano>.json
e a nova assume data/brasileirao.json.
"""

import argparse
import copy
import json
import logging
import os
import tempfile
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from api_client import (
    TemporadaIndisponivelError,
    buscar_artilharia,
    buscar_artilharia_cbf,
    buscar_classificacao,
    buscar_classificacao_cbf,
    buscar_classificacao_ge,
    buscar_partidas,
    buscar_partidas_ge,
    buscar_rodada_atual_cbf,
    buscar_rodada_atual_football_data,
    classificacao_sem_jogos,
)
from dados_schema import validar_dados_dashboard
from env_config import carregar_env_local
from gerar_dados import montar_info
from normalizacao import normalizar_dados_dashboard, ordenar_artilharia
from temporada import ENCERRADA, PRE_TEMPORADA, estado_temporada, temporada_brasileirao_atual

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
OUTPUT_FILE = os.path.join(DATA_DIR, "brasileirao.json")


# partidas, rodada da fonte, instante da consulta, sinal de defasagem e fonte
Agenda = tuple[list[dict], int | None, str | None, bool, str | None]

carregar_env_local()


def _escrever_json_atomico(destino: str | Path, dados: object) -> None:
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=destino.parent,
            prefix=f".{destino.name}.",
            suffix=".tmp",
            delete=False,
        ) as arquivo:
            temporario = Path(arquivo.name)
            json.dump(dados, arquivo, ensure_ascii=False, indent=2)
            arquivo.write("\n")
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(temporario, destino)
    finally:
        if temporario and temporario.exists():
            temporario.unlink()


def _buscar_dados(temporada: str) -> tuple[list[dict], list[dict], str, str]:
    fonte = os.environ.get("DATA_SOURCE", "cbf").strip().lower()
    if fonte == "football-data":
        return (
            buscar_classificacao(temporada),
            buscar_artilharia(temporada),
            "football-data.org",
            "football-data.org",
        )

    try:
        classificacao = buscar_classificacao_cbf(temporada)
        artilharia = buscar_artilharia_cbf(temporada)
        fonte_classificacao = "CBF"
        try:
            classificacao_ge = buscar_classificacao_ge(temporada)
            siglas_cbf = {time["sigla"] for time in classificacao}
            siglas_ge = {time["sigla"] for time in classificacao_ge}
            if siglas_ge == siglas_cbf and sum(time["jogos"] for time in classificacao_ge) > sum(
                time["jogos"] for time in classificacao
            ):
                classificacao = classificacao_ge
                fonte_classificacao = "ge"
        except Exception as exc:
            logger.warning("Nao foi possivel validar a classificacao no ge: %s", exc)
        return classificacao, artilharia, fonte_classificacao, "CBF"
    except Exception as e:
        logger.warning("Falha ao buscar dados da CBF: %s", e)
        logger.info("Tentando fallback via football-data.org...")
        return (
            buscar_classificacao(temporada),
            buscar_artilharia(temporada),
            "football-data.org",
            "football-data.org",
        )


def _conteudo_inalterado(existentes: dict, dados_base: dict) -> bool:
    """Compara somente o que o campeonato publica, sem horarios nem sinais de consulta."""
    if not existentes:
        return False
    info_existente = dict(existentes.get("info") or {})
    info_nova = dict(dados_base["info"])
    info_existente.pop("rodada_confirmada", None)
    info_nova.pop("rodada_confirmada", None)
    return (
        existentes.get("classificacao") == dados_base["classificacao"]
        and existentes.get("artilharia") == dados_base["artilharia"]
        and existentes.get("partidas", []) == dados_base["partidas"]
        and info_existente == info_nova
    )


def _limpa_sinal_salvo(existentes: dict, dados: dict) -> bool:
    """Indica se a nova consulta retira um aviso de atraso que esta gravado no arquivo."""
    return any(
        existentes.get(sinal) is True and dados[sinal] is False
        for sinal in ("dados_desatualizados", "agenda_desatualizada")
    )


def _timestamp_atualizacao(dados_base: dict, existentes: dict) -> str:
    """Mantem a data da ultima mudanca real enquanto o conteudo for o mesmo."""
    salvo = existentes.get("dados_atualizados_em")
    if isinstance(salvo, str) and salvo and _conteudo_inalterado(existentes, dados_base):
        return salvo
    return datetime.now(timezone.utc).isoformat()


def _snapshot_salvo(destino: str | Path | None = None) -> dict:
    caminho_destino = Path(destino or OUTPUT_FILE)
    try:
        with caminho_destino.open(encoding="utf-8") as arquivo:
            dados = json.load(arquivo)
    except (OSError, json.JSONDecodeError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _buscar_rodada_cbf(temporada: str, fonte: str) -> int | None:
    if fonte != "CBF":
        return None
    try:
        return buscar_rodada_atual_cbf(temporada)
    except Exception as exc:
        logger.warning("Nao foi possivel confirmar a rodada pela CBF: %s", exc)
        return None


def _dia_em_brasilia(partida: dict) -> str:
    inicio = datetime.fromisoformat(partida["inicio_em"].replace("Z", "+00:00"))
    return inicio.astimezone(timezone(-timedelta(hours=3))).date().isoformat()


def _enriquecer_agenda(
    temporada: str,
    snapshot: dict,
    siglas_validas: set[str] | None,
) -> Agenda:
    partidas_salvas = snapshot.get("partidas") if isinstance(snapshot.get("partidas"), list) else []
    agenda_atualizada_em = snapshot.get("agenda_atualizada_em")
    token_disponivel = bool((os.environ.get("FOOTBALL_DATA_TOKEN") or "").strip())

    def status_por_confronto(partidas: list[dict]) -> dict[tuple[str, str], str]:
        return {(partida["mandante"].upper(), partida["visitante"].upper()): partida["status"] for partida in partidas}

    def validar_cobertura(partidas: list[dict]) -> None:
        if not partidas:
            raise ValueError("Agenda vazia")
        recebidas = status_por_confronto(partidas)
        desconhecidas = {sigla for confronto in recebidas for sigla in confronto} - (siglas_validas or set())
        if desconhecidas and siglas_validas is not None:
            raise ValueError(f"Agenda contem siglas desconhecidas: {', '.join(sorted(desconhecidas))}")

        salvas = status_por_confronto(partidas_salvas)
        if salvas.keys() - recebidas.keys():
            raise ValueError("Agenda omite confrontos ja salvos")
        if any(status == "encerrada" and recebidas[jogo] != status for jogo, status in salvas.items()):
            raise ValueError("Agenda remove resultados de confrontos encerrados")

    def conciliar(partidas: list[dict]) -> list[dict]:
        """Mantem o id do confronto e o horario ja confirmado quando a agenda alterna de fonte."""
        salvas = {(partida["mandante"], partida["visitante"]): partida for partida in partidas_salvas}
        conciliadas = []
        for partida in partidas:
            salva = salvas.get((partida["mandante"], partida["visitante"]))
            if salva:
                partida = {**partida, "id": salva["id"]}
                if (
                    partida.get("horario_definido") is False
                    and salva.get("horario_definido") is not False
                    and _dia_em_brasilia(partida) == _dia_em_brasilia(salva)
                ):
                    partida["inicio_em"] = salva["inicio_em"]
                    partida.pop("horario_definido")
            conciliadas.append(partida)
        return conciliadas

    def tentar_ge() -> Agenda:
        try:
            partidas_ge = buscar_partidas_ge(temporada)
            validar_cobertura(partidas_ge)
            rodadas_encerradas = [partida["rodada"] for partida in partidas_ge if partida["status"] == "encerrada"]
            rodada_ge = max(rodadas_encerradas, default=None)
            return conciliar(partidas_ge), rodada_ge, datetime.now(timezone.utc).isoformat(), False, "ge"
        except Exception as exc:
            logger.warning("Falha ao atualizar agenda pelo ge: %s", exc)
            return partidas_salvas, None, agenda_atualizada_em, True, None

    if not token_disponivel:
        return tentar_ge()

    rodada_football_data: int | None = None
    try:
        partidas = buscar_partidas(temporada)
        validar_cobertura(partidas)
    except Exception as exc:
        logger.warning("Falha ao atualizar agenda pelo football-data.org: %s", exc)
        return tentar_ge()

    try:
        rodada_football_data = buscar_rodada_atual_football_data(temporada)
    except Exception as exc:
        logger.warning("Falha ao consultar currentMatchday no football-data.org: %s", exc)

    return (
        conciliar(partidas),
        rodada_football_data,
        datetime.now(timezone.utc).isoformat(),
        False,
        "football-data.org",
    )


def _montar_dados(temporada: str, snapshot: dict, agenda: Agenda | None = None) -> dict:
    """Consulta as fontes e devolve o documento validado da temporada, sem gravar nada."""
    antes_da_estreia = not snapshot or estado_temporada(snapshot) == PRE_TEMPORADA
    classificacao: list[dict] = []
    artilharia: list[dict] = []
    fonte_classificacao = fonte_artilharia = ""
    try:
        classificacao, artilharia, fonte_classificacao, fonte_artilharia = _buscar_dados(temporada)
    except Exception as exc:
        if not antes_da_estreia:
            raise
        logger.info("Tabela da temporada %s ainda nao publicada: %s", temporada, exc)

    if any(time["jogos"] for time in classificacao):
        siglas = {str(time["sigla"]).upper() for time in classificacao}
        agenda = agenda or _enriquecer_agenda(temporada, snapshot, siglas)
    elif not antes_da_estreia:
        raise ValueError("API retornou classificacao vazia. Mantendo dados locais.")
    else:
        # Sem jogos disputados, o calendario define os clubes e a ordem e alfabetica.
        siglas_salvas = {time["sigla"] for time in snapshot.get("classificacao") or []}
        agenda = agenda or _enriquecer_agenda(temporada, snapshot, siglas_salvas or None)
        siglas = _siglas_do_calendario(agenda[0])
        if not siglas:
            raise ValueError(f"Calendario da temporada {temporada} indisponivel. Mantendo dados locais.")
        if not classificacao and estado_temporada({"partidas": agenda[0]}) != PRE_TEMPORADA:
            raise ValueError("O campeonato comecou, mas nenhuma fonte publicou a classificacao.")
        classificacao = classificacao_sem_jogos(siglas)
        fonte_classificacao = fonte_classificacao or agenda[4] or "ge"
        fonte_artilharia = fonte_artilharia or fonte_classificacao

    if not artilharia and snapshot.get("artilharia"):
        raise ValueError("API retornou artilharia vazia. Mantendo dados locais.")
    ordenar_artilharia(artilharia)
    partidas, rodada_football_data, agenda_atualizada_em, agenda_desatualizada, fonte_agenda = agenda

    rodada_cbf = _buscar_rodada_cbf(temporada, "CBF")
    rodada_salva = (snapshot.get("info") or {}).get("rodada_atual")
    if not isinstance(rodada_salva, int) or isinstance(rodada_salva, bool):
        rodada_salva = None
    rodada_atual = rodada_cbf or rodada_football_data or rodada_salva
    rodada_atual = rodada_atual or max(int(time.get("jogos") or 0) for time in classificacao)
    rodada_confirmada = rodada_cbf is not None or rodada_football_data is not None
    info = montar_info(classificacao, artilharia, temporada, rodada_atual, rodada_confirmada)
    if info["lider"] is None:
        info["rodada_atual"] = 1

    dados_base = {
        "classificacao": classificacao,
        "artilharia": artilharia,
        "partidas": partidas,
        "info": info,
    }
    fonte_partidas = fonte_agenda or ((snapshot.get("fontes") or {}).get("partidas") or "Não disponível")
    dados = {
        **{campo: valor for campo, valor in dados_base.items() if campo != "info"},
        "dados_atualizados_em": _timestamp_atualizacao(dados_base, snapshot),
        "dados_verificados_em": datetime.now(timezone.utc).isoformat(),
        "dados_desatualizados": False,
        "agenda_desatualizada": agenda_desatualizada,
        "fonte": fonte_classificacao,
        "fontes": {
            "classificacao": fonte_classificacao,
            "artilharia": fonte_artilharia,
            "partidas": fonte_partidas,
        },
        "info": info,
    }
    if isinstance(agenda_atualizada_em, str) and agenda_atualizada_em:
        dados["agenda_atualizada_em"] = agenda_atualizada_em

    validar_dados_dashboard(dados)
    return dados


def _siglas_do_calendario(partidas: Iterable[dict]) -> set[str]:
    return {partida[lado] for partida in partidas for lado in ("mandante", "visitante")}


def _validar_calendario_completo(partidas: list[dict]) -> None:
    """Exige 20 clubes em turno e returno: 380 confrontos unicos, 10 por rodada."""
    confrontos = {(partida["mandante"], partida["visitante"]) for partida in partidas}
    clubes = _siglas_do_calendario(partidas)
    por_rodada = Counter(partida["rodada"] for partida in partidas)
    if (
        len(partidas) != 380
        or len(confrontos) != 380
        or len(clubes) != 20
        or any(mandante == visitante for mandante, visitante in confrontos)
        or por_rodada != Counter({rodada: 10 for rodada in range(1, 39)})
    ):
        raise ValueError(
            f"Calendario incompleto: {len(partidas)} jogos, {len(confrontos)} confrontos unicos, "
            f"{len(clubes)} clubes e {len(por_rodada)} rodadas."
        )


def _virar_temporada(snapshot: dict, destino: Path, proxima: str) -> None:
    """Arquiva a temporada encerrada e ativa a seguinte; qualquer falha preserva os dois arquivos."""
    partidas = buscar_partidas_ge(proxima)
    _validar_calendario_completo(partidas)
    rodada = max((partida["rodada"] for partida in partidas if partida["status"] == "encerrada"), default=None)
    nova = _montar_dados(proxima, {}, (partidas, rodada, datetime.now(timezone.utc).isoformat(), False, "ge"))

    encerrada = normalizar_dados_dashboard(copy.deepcopy(snapshot))
    validar_dados_dashboard(encerrada)

    arquivo = destino.parent / "arquivo" / f"{encerrada['info']['temporada']}.json"
    anterior = arquivo.read_bytes() if arquivo.exists() else None
    _escrever_json_atomico(arquivo, encerrada)
    try:
        _escrever_json_atomico(destino, nova)
    except Exception:
        if anterior is None:
            arquivo.unlink()
        else:
            arquivo.write_bytes(anterior)
        raise
    logger.info("Temporada %s arquivada em %s.", encerrada["info"]["temporada"], arquivo)
    logger.info("Temporada %s ativa: %d jogos no calendario.", proxima, len(nova["partidas"]))


def atualizar(
    temporada: str | None = None,
    *,
    destino: str | Path | None = None,
    procurar_proxima: bool = False,
) -> None:
    caminho_destino = Path(destino or OUTPUT_FILE)
    snapshot = _snapshot_salvo(caminho_destino)
    ativa = (snapshot.get("info") or {}).get("temporada")
    # A virada do ano nao encerra a edicao: a temporada em curso e a do arquivo.
    temporada = str(temporada or ativa or temporada_brasileirao_atual())

    if ativa is not None:
        proxima = str(int(ativa) + 1)
        encerrada = estado_temporada(snapshot) == ENCERRADA
        if temporada not in {str(ativa), proxima}:
            raise ValueError(f"Temporada {temporada} recusada: a ativa e {ativa} e so {proxima} pode sucede-la.")
        if temporada == proxima:
            if not encerrada:
                raise ValueError(f"A temporada {ativa} ainda nao terminou; {proxima} nao pode ser ativada.")
            _virar_temporada(snapshot, caminho_destino, proxima)
            return
        if encerrada and procurar_proxima:
            try:
                _virar_temporada(snapshot, caminho_destino, proxima)
                return
            except TemporadaIndisponivelError as exc:
                logger.info("Temporada %s ainda nao publicada: %s", proxima, exc)

    logger.info("Buscando dados da temporada %s...", temporada)
    try:
        dados = _montar_dados(temporada, snapshot)
    except Exception as exc:
        logger.error("Dados da temporada %s nao foram atualizados: %s", temporada, exc)
        if caminho_destino.exists():
            logger.info("Mantendo dados locais existentes.")
        else:
            logger.warning(
                "Nenhum dado oficial local disponivel. Use 'python gerar_dados.py' somente para fixture local."
            )
        raise

    if _conteudo_inalterado(snapshot, dados) and not _limpa_sinal_salvo(snapshot, dados):
        logger.info("Fontes consultadas; nada mudou desde %s.", snapshot.get("dados_atualizados_em"))
        return

    _escrever_json_atomico(caminho_destino, dados)

    logger.info("Dados atualizados em: %s", caminho_destino)
    logger.info("Fonte da classificacao: %s", dados["fonte"])
    logger.info("%d times | %d artilheiros", len(dados["classificacao"]), len(dados["artilharia"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Atualizar dados do Brasileirao")
    parser.add_argument("--temporada", default=None, help="Temporada (ex: 2026). Padrao: a do arquivo de dados.")
    args = parser.parse_args()
    try:
        # O agendamento so acompanha a temporada em curso; a virada e decisao de quem executa.
        atualizar(args.temporada, procurar_proxima=os.environ.get("GITHUB_EVENT_NAME") != "schedule")
    except Exception as exc:
        raise SystemExit(1) from exc
