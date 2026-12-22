"""Tabela apos cada rodada, calculada dos proprios jogos com os criterios da CBF.

Nenhuma fonte publica esse historico pronto de forma confiavel: o football-data.org desempata
por saldo antes das vitorias e nao refaz as rodadas que tiveram jogos adiados.
"""

from itertools import groupby
from typing import Any


def _gols(partida: dict[str, Any], sigla: str) -> tuple[int, int]:
    """Gols marcados e sofridos pelo clube na partida."""
    placar = partida["placar"]
    if partida["mandante"] == sigla:
        return placar["mandante"], placar["visitante"]
    return placar["visitante"], placar["mandante"]


def _linha(clube: dict[str, Any], partidas: list[dict[str, Any]]) -> dict[str, Any]:
    sigla = clube["sigla"]
    gols = [_gols(partida, sigla) for partida in partidas if sigla in (partida["mandante"], partida["visitante"])]
    vitorias = sum(pro > contra for pro, contra in gols)
    empates = sum(pro == contra for pro, contra in gols)
    pontos = vitorias * 3 + empates
    gols_pro, gols_contra = sum(pro for pro, _ in gols), sum(contra for _, contra in gols)
    return {
        **{campo: clube[campo] for campo in ("time", "sigla", "estado", "cor", "escudo") if campo in clube},
        "jogos": len(gols),
        "vitorias": vitorias,
        "empates": empates,
        "derrotas": len(gols) - vitorias - empates,
        "gols_pro": gols_pro,
        "gols_contra": gols_contra,
        "saldo": gols_pro - gols_contra,
        "pontos": pontos,
        "aproveitamento": round(pontos / (len(gols) * 3) * 100, 1) if gols else 0.0,
    }


def _criterios(linha: dict[str, Any]) -> tuple[int, int, int, int]:
    return -linha["pontos"], -linha["vitorias"], -linha["saldo"], -linha["gols_pro"]


def _confronto_direto(linhas: list[dict[str, Any]], partidas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """So vale entre dois clubes; sem definicao, fica a ordem recebida."""
    siglas = [linha["sigla"] for linha in linhas]
    jogos = [partida for partida in partidas if {partida["mandante"], partida["visitante"]} == set(siglas)]
    if len(linhas) != 2 or not jogos:
        return linhas
    diferenca = sum(pro - contra for pro, contra in (_gols(partida, siglas[0]) for partida in jogos))
    return linhas if diferenca >= 0 else linhas[::-1]


def tabela_dos_jogos(clubes: list[dict[str, Any]], partidas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Classifica por pontos, vitorias, saldo, gols pro e confronto direto.

    Cartoes nao estao nos dados: um empate que chegue ate eles segue a ordem de `clubes`.
    """
    linhas = sorted((_linha(clube, partidas) for clube in clubes), key=_criterios)
    ordenadas = [
        linha for _, empatadas in groupby(linhas, key=_criterios) for linha in _confronto_direto([*empatadas], partidas)
    ]
    return [{"posicao": posicao, **linha} for posicao, linha in enumerate(ordenadas, start=1)]


def acrescentar_historico(dados: dict[str, Any]) -> dict[str, Any]:
    """Inclui em `dados`, ja validados, a tabela considerando os jogos ate cada rodada.

    Jogos adiados contam na rodada de origem. A rodada mais recente repete a classificacao
    oficial, que tambem inclui jogos antecipados. Nada disso e gravado: uma copia envelheceria.
    """
    classificacao, rodada_atual = dados["classificacao"], dados["info"]["rodada_atual"]
    encerradas = [partida for partida in dados.get("partidas", []) if partida["status"] == "encerrada"]
    ultima = max((partida["rodada"] for partida in encerradas if partida["rodada"] <= rodada_atual), default=0)
    historico = {
        str(rodada): tabela_dos_jogos(classificacao, [p for p in encerradas if p["rodada"] <= rodada])
        for rodada in range(1, ultima)
    }
    if ultima:
        historico[str(ultima)] = classificacao
    dados["classificacao_por_rodada"] = historico
    return dados
