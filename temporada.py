"""Temporada ativa, estado do campeonato e faixas da tabela.

O estado vem sempre dos dados, nunca do relogio: a virada do ano nao encerra a edicao.
"""

import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

CAMINHO_DADOS = Path(__file__).resolve().parent / "data" / "brasileirao.json"

PRE_TEMPORADA = "pre-temporada"
EM_ANDAMENTO = "em-andamento"
ENCERRADA = "encerrada"

_STATUS_DE_JOGO_INICIADO = {"em_andamento", "intervalo", "encerrada", "suspensa"}


@dataclass(frozen=True)
class Zona:
    id: str
    nome: str
    inicio: int
    fim: int


def _faixas(libertadores: int, pre_libertadores: int, sulamericana: int) -> tuple[Zona, ...]:
    """Monta as zonas a partir da ultima posicao de cada uma."""
    return (
        Zona("libertadores", "Libertadores", 1, libertadores),
        Zona("pre-libertadores", "Pré-Libertadores", libertadores + 1, pre_libertadores),
        Zona("sulamericana", "Sul-Americana", pre_libertadores + 1, sulamericana),
        Zona("rebaixamento", "Rebaixamento", 17, 20),
    )


# Vagas do regulamento, antes de as copas terminarem.
ZONAS_DO_REGULAMENTO = _faixas(libertadores=4, pre_libertadores=5, sulamericana=11)

# Os campeoes das copas liberam vagas para o Brasileirao: o resultado final de cada ano entra aqui.
ZONAS_POR_TEMPORADA: dict[str, tuple[Zona, ...]] = {
    # Palmeiras campeao da Libertadores e da Copa do Brasil: uma vaga direta e uma previa a mais.
    "2026": _faixas(libertadores=5, pre_libertadores=7, sulamericana=13),
}

# Clubes que ganharam em uma copa uma vaga melhor que a da propria posicao: (zona, conquista).
VAGAS_POR_COPA: dict[str, dict[str, tuple[str, str]]] = {
    "2026": {"GRE": ("libertadores", "vice da Copa do Brasil")},
}


def zonas_da_temporada(temporada: str) -> tuple[Zona, ...]:
    """Devolve as faixas do ano; sem um resultado final registrado, valem as do regulamento."""
    return ZONAS_POR_TEMPORADA.get(str(temporada), ZONAS_DO_REGULAMENTO)


def vaga_por_copa(temporada: str, sigla: str) -> str | None:
    """Conquista que deu ao clube uma vaga melhor que a da posicao final, se houve."""
    vaga = VAGAS_POR_COPA.get(str(temporada), {}).get(sigla)
    return vaga[1] if vaga else None


def zona_do_clube(temporada: str, sigla: str, posicao: int) -> Zona | None:
    zonas = zonas_da_temporada(temporada)
    vaga = VAGAS_POR_COPA.get(str(temporada), {}).get(sigla)
    if vaga:
        return next(zona for zona in zonas if zona.id == vaga[0])
    return next((zona for zona in zonas if zona.inicio <= posicao <= zona.fim), None)


def estado_temporada(dados: dict[str, Any]) -> str:
    if (dados.get("info") or {}).get("campeonato_finalizado") is True:
        return ENCERRADA
    houve_jogo = any(time.get("jogos") for time in dados.get("classificacao") or [])
    if houve_jogo or any(partida.get("status") in _STATUS_DE_JOGO_INICIADO for partida in dados.get("partidas") or []):
        return EM_ANDAMENTO
    return PRE_TEMPORADA


def temporada_brasileirao_atual(caminho: str | os.PathLike[str] | None = None) -> str:
    """Le a temporada do arquivo ativo; so sem arquivo o ano do calendario serve de ponto de partida."""
    origem = Path(caminho or os.environ.get("DATA_PATH") or CAMINHO_DADOS)
    try:
        temporada = json.loads(origem.read_text(encoding="utf-8"))["info"]["temporada"]
    except (OSError, ValueError, KeyError, TypeError):
        temporada = None
    return str(temporada or datetime.now().year)
