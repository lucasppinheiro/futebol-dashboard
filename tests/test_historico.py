import json
from pathlib import Path

import pytest

from historico import acrescentar_historico, tabela_dos_jogos
from normalizacao import normalizar_dados_dashboard
from tests.fabrica import fabricar_temporada

ARQUIVO_2026 = Path(__file__).parents[1] / "data" / "arquivo" / "2026.json"
CLUBES = [{"sigla": sigla, "time": sigla} for sigla in ("AAA", "BBB", "CCC", "DDD")]


def jogo(rodada, mandante, visitante, gols_mandante, gols_visitante, status="encerrada"):
    return {
        "rodada": rodada,
        "mandante": mandante,
        "visitante": visitante,
        "status": status,
        "placar": {"mandante": gols_mandante, "visitante": gols_visitante},
    }


def ordem(partidas, clubes=CLUBES):
    return [linha["sigla"] for linha in tabela_dos_jogos(clubes, partidas)]


def test_vitorias_desempatam_antes_do_saldo():
    # AAA: 1 vitoria e 2 derrotas. BBB: 3 empates. Mesmos 3 pontos, saldo pior para AAA.
    partidas = [
        jogo(1, "AAA", "CCC", 1, 0),
        jogo(2, "AAA", "CCC", 0, 5),
        jogo(3, "AAA", "DDD", 0, 5),
        jogo(1, "BBB", "DDD", 0, 0),
        jogo(2, "BBB", "DDD", 0, 0),
        jogo(3, "BBB", "CCC", 0, 0),
    ]
    tabela = ordem(partidas)
    assert tabela.index("AAA") < tabela.index("BBB")


def test_confronto_direto_decide_so_entre_dois_clubes():
    partidas = [jogo(1, "BBB", "AAA", 2, 0), jogo(2, "AAA", "CCC", 2, 0), jogo(2, "DDD", "BBB", 2, 0)]
    # AAA, BBB e DDD: 3 pontos; DDD tem saldo melhor e AAA e BBB ficam iguais em tudo.
    assert ordem(partidas) == ["DDD", "BBB", "AAA", "CCC"]


def test_empate_total_segue_a_ordem_recebida():
    assert ordem([]) == ["AAA", "BBB", "CCC", "DDD"]
    assert ordem([], CLUBES[::-1]) == ["DDD", "CCC", "BBB", "AAA"]


def test_jogo_adiado_conta_na_rodada_de_origem_depois_de_disputado():
    dados = fabricar_temporada("2027", rodadas=5)
    adiado = next(partida for partida in dados["partidas"] if partida["rodada"] == 2)
    placar = dict(adiado["placar"])

    def jogos_na_rodada_2():
        tabela = acrescentar_historico(dados)["classificacao_por_rodada"]["2"]
        return next(linha["jogos"] for linha in tabela if linha["sigla"] == adiado["mandante"])

    adiado.update(status="adiada", placar={"mandante": None, "visitante": None})
    assert jogos_na_rodada_2() == 1
    adiado.update(status="encerrada", placar=placar)
    assert jogos_na_rodada_2() == 2


@pytest.mark.parametrize(
    ("rodadas", "parciais", "esperadas"), [(0, 0, 0), (0, 1, 1), (1, 0, 1), (3, 4, 4), (38, 0, 38)]
)
def test_2027_tem_uma_tabela_por_rodada_disputada_sem_token(monkeypatch, rodadas, parciais, esperadas):
    monkeypatch.delenv("FOOTBALL_DATA_TOKEN", raising=False)
    dados = acrescentar_historico(fabricar_temporada("2027", rodadas=rodadas, parciais=parciais))

    historico = dados["classificacao_por_rodada"]
    assert list(historico) == [str(rodada) for rodada in range(1, esperadas + 1)]
    assert all(len(tabela) == 20 for tabela in historico.values())
    if esperadas:
        assert historico[str(esperadas)] is dados["classificacao"]


def test_jogos_de_2026_reproduzem_a_classificacao_oficial():
    dados = normalizar_dados_dashboard(json.loads(ARQUIVO_2026.read_text(encoding="utf-8")))
    oficial = {linha["sigla"]: linha for linha in dados["classificacao"]}

    # A ordem alfabetica na entrada garante que nada vem pronto da tabela da CBF.
    calculada = tabela_dos_jogos(sorted(oficial.values(), key=lambda clube: clube["time"]), dados["partidas"])

    campos = ("pontos", "jogos", "vitorias", "empates", "derrotas", "gols_pro", "gols_contra", "saldo")
    assert all(linha[campo] == oficial[linha["sigla"]][campo] for linha in calculada for campo in campos)
    # Mirassol e Gremio empataram ate no confronto direto: a CBF decidiu nos cartoes, que nao estao nos dados.
    assert {linha["sigla"] for linha in calculada if linha["posicao"] != oficial[linha["sigla"]]["posicao"]} == {
        "MIR",
        "GRE",
    }
    ultima = acrescentar_historico(dados)["classificacao_por_rodada"]["38"]
    assert ultima == dados["classificacao"]
