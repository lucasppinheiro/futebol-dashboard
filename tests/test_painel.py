from datetime import date, datetime, timedelta, timezone

import pytest

import painel
from historico import acrescentar_historico
from tests.fabrica import fabricar_temporada


@pytest.fixture
def andamento():
    return acrescentar_historico(fabricar_temporada("2027", rodadas=14, parciais=5))


def _clubes(dados):
    return {clube["sigla"]: clube for clube in dados["classificacao"]}


def _partida(rodada, mandante, visitante, placar=None, **campos):
    gols = dict(zip(("mandante", "visitante"), placar or (None, None), strict=True))
    return {
        "id": rodada * 100 + sum(map(ord, mandante + visitante)),
        "rodada": rodada,
        "inicio_em": f"2027-02-{rodada:02}T22:00:00Z",
        "status": "encerrada" if placar else "agendada",
        "mandante": mandante,
        "visitante": visitante,
        "placar": gols,
        **campos,
    }


def test_formatos_em_portugues():
    assert painel.numero(71.93) == "71,9"
    assert painel.numero(71.93, 0) == "72"
    assert painel.data_extensa(date(2027, 12, 1)) == "1º de dezembro"
    assert painel.lista_em_texto([]) == ""
    assert painel.lista_em_texto(["Pedro"]) == "Pedro"
    assert painel.lista_em_texto(["Botafogo", "Remo", "Chapecoense"]) == "Botafogo, Remo e Chapecoense"


def test_partida_usa_dia_e_hora_de_brasilia(andamento):
    # 01:30 UTC ainda e a noite anterior em Brasilia.
    partida = _partida(1, "FLA", "PAL", inicio_em="2027-02-02T01:30:00Z")

    exibida = painel.partida_para_exibicao(partida, _clubes(andamento))

    assert exibida["dia"] == date(2027, 2, 1)
    assert exibida["dia_extenso"] == "Segunda, 1º de fevereiro"
    assert exibida["hora"] == "22:30"


def test_horario_nao_confirmado_nunca_vira_hora(andamento):
    partida = _partida(1, "FLA", "PAL", inicio_em="2027-01-27T15:00:00Z", horario_definido=False)
    assert painel.partida_para_exibicao(partida, _clubes(andamento))["hora"] is None


@pytest.mark.parametrize(
    ("status", "aviso"),
    [("agendada", None), ("encerrada", None), ("em_andamento", "Ao vivo"), ("adiada", "Adiado")],
)
def test_so_status_fora_do_comum_gera_aviso(andamento, status, aviso):
    partida = _partida(1, "FLA", "PAL", (1, 0), status=status)
    assert painel.partida_para_exibicao(partida, _clubes(andamento))["aviso"] == aviso


def test_rodadas_descrevem_situacao_gols_e_pausa(andamento):
    rodadas = painel.montar_rodadas(andamento, _clubes(andamento))

    assert len(rodadas) == 38
    assert [rodada["situacao"] for rodada in rodadas[12:17]] == ["completa", "completa", "parcial", "futura", "futura"]
    assert max(rodada["altura"] for rodada in rodadas) == 100
    assert rodadas[20]["altura"] == 0
    assert [rodada["numero"] for rodada in rodadas if rodada["pausa_antes"]] == [19]
    assert rodadas[0]["descricao"].startswith("Rodada 1, 28 de janeiro, ")
    assert rodadas[0]["descricao"].endswith(" gols")
    assert "gol" not in rodadas[20]["descricao"]
    assert [rodada["mes"] for rodada in rodadas if rodada["abre_mes"]][:3] == ["jan", "fev", "mar"]


def test_jogo_adiado_para_longe_nao_desloca_a_rodada(andamento):
    andamento["partidas"][0]["inicio_em"] = "2027-09-02T22:00:00Z"

    rodadas = painel.montar_rodadas(andamento, _clubes(andamento))

    assert rodadas[0]["mes"] == "jan"
    assert rodadas[1]["pausa_antes"] is False
    assert [dia["titulo"] for dia in rodadas[0]["dias"]][-1] == "Quinta, 2 de setembro"


def test_rodada_sem_jogos_divulgados_nao_quebra(andamento):
    andamento["partidas"] = [partida for partida in andamento["partidas"] if partida["rodada"] != 30]

    rodada = painel.montar_rodadas(andamento, _clubes(andamento))[29]

    assert (rodada["dias"], rodada["situacao"], rodada["descricao"]) == ([], "futura", "Rodada 30")


def test_tabela_traz_zona_forma_e_recordes_empatados(andamento):
    tabela = painel.montar_tabela(andamento)
    ataque = max(clube["gols_pro"] for clube in tabela)

    assert tabela[0]["zona"].id == "libertadores"
    assert tabela[11]["zona"] is None
    assert all(len(clube["forma"]) == 5 and set(clube["forma"]) <= set("VED") for clube in tabela)
    assert {clube["sigla"] for clube in tabela if clube["melhor_ataque"]} == {
        clube["sigla"] for clube in tabela if clube["gols_pro"] == ataque
    }


def test_forma_segue_a_data_do_jogo_e_nao_a_rodada():
    dados = fabricar_temporada("2027", rodadas=0)
    dados["partidas"] = [
        _partida(1, "FLA", "PAL", (0, 1), inicio_em="2027-08-01T22:00:00Z"),
        _partida(2, "FLA", "SAN", (2, 0)),
        _partida(3, "COR", "FLA", (1, 1)),
    ]

    flamengo = next(clube for clube in painel.montar_tabela(dados) if clube["sigla"] == "FLA")

    assert flamengo["forma"] == ["V", "E", "D"]


def test_antes_da_estreia_nao_ha_zona_recorde_nem_mapa():
    dados = fabricar_temporada("2027", rodadas=0)
    pagina = painel.montar_pagina(dados)

    assert not any(clube["zona"] or clube["melhor_ataque"] or clube["melhor_defesa"] for clube in pagina["tabela"])
    assert pagina["zonas"] == ()
    assert pagina["mapa"] is None
    assert pagina["mandos"] == {"casa": [], "fora": []}
    assert pagina["resumo"]["estado"] == "pre-temporada"
    assert pagina["resumo"]["estreia"] == date(2027, 1, 28)


def test_artilheiros_empatados_dividem_a_posicao(andamento):
    assert [jogador["colocacao"] for jogador in painel.montar_artilharia(andamento, _clubes(andamento))] == [1, 2, 2, 4]


def test_mandos_ordenam_por_aproveitamento():
    dados = fabricar_temporada("2027", rodadas=0)
    dados["partidas"] = [
        _partida(1, "FLA", "PAL", (2, 0)),
        _partida(2, "PAL", "FLA", (1, 1)),
        _partida(3, "PAL", "SAN", (3, 0)),
        _partida(4, "FLA", "PAL"),
    ]

    mandos = painel.montar_mandos(dados)

    assert [(item["clube"]["sigla"], item["aproveitamento"]) for item in mandos["casa"]] == [
        ("FLA", 100.0),
        ("PAL", 66.7),
    ]
    assert mandos["fora"][0]["clube"]["sigla"] == "FLA"
    assert mandos["fora"][0]["aproveitamento"] == 33.3


def test_mapa_poe_quem_marca_mais_a_direita_e_quem_sofre_menos_no_alto(andamento):
    andamento["classificacao"][-1]["jogos"] = 0
    mapa = painel.montar_mapa(andamento["classificacao"])
    pontos = mapa["pontos"]

    assert len(pontos) == 19
    assert max(pontos, key=lambda ponto: ponto["x"])["marcados"] == max(ponto["marcados"] for ponto in pontos)
    assert min(pontos, key=lambda ponto: ponto["y"])["sofridos"] == min(ponto["sofridos"] for ponto in pontos)
    assert all(0 < ponto[eixo] < 100 for ponto in pontos for eixo in "xy")
    assert 0 < mapa["media_x"] < 100


def test_mapa_separa_escudos_de_clubes_com_as_mesmas_medias():
    clubes = [
        {"sigla": sigla, "jogos": 1, "gols_pro": pro, "gols_contra": contra}
        for sigla, pro, contra in (("A", 1, 1), ("B", 1, 1), ("C", 1, 1), ("D", 2, 0), ("E", 0, 2))
    ]
    pontos = {ponto["clube"]["sigla"]: ponto for ponto in painel.montar_mapa(clubes)["pontos"]}

    assert [(pontos[sigla]["desvio_x"], pontos[sigla]["desvio_y"]) for sigla in "ABC"] == [
        (-0.5, -0.5),
        (0.5, -0.5),
        (0, 0.5),
    ]
    assert (pontos["D"]["desvio_x"], pontos["D"]["desvio_y"]) == (0, 0)


@pytest.mark.parametrize("rodadas", [1, 2, 5, 38])
def test_eixos_do_mapa_tem_valores_redondos_no_lugar_certo(rodadas):
    mapa = painel.montar_mapa(fabricar_temporada("2027", rodadas=rodadas)["classificacao"])
    menor, maior = (escolha(mapa["pontos"], key=lambda ponto: ponto["marcados"]) for escolha in (min, max))
    escala = (maior["x"] - menor["x"]) / (maior["marcados"] - menor["marcados"])

    assert 2 <= len(mapa["marcas_x"]) <= 6
    assert 2 <= len(mapa["marcas_y"]) <= 6
    for marca in mapa["marcas_x"]:
        assert marca["posicao"] == pytest.approx(menor["x"] + (marca["valor"] - menor["marcados"]) * escala, abs=0.1)


def test_primeiro_jogo_do_campeonato_nao_premia_quem_nao_jogou():
    dados = fabricar_temporada("2027", rodadas=0, parciais=1)
    estreantes = {linha["sigla"] for linha in dados["classificacao"] if linha["jogos"]}
    pagina = painel.montar_pagina(dados)

    assert {linha["sigla"] for linha in pagina["tabela"] if linha["melhor_defesa"]} <= estreantes
    assert {ponto["clube"]["sigla"] for ponto in pagina["mapa"]["pontos"]} == estreantes
    assert all(item["pontos"] for lista in pagina["mandos"].values() for item in lista)


def test_resumo_do_campeonato_encerrado():
    dados = fabricar_temporada("2026")
    resumo = painel.montar_resumo(dados)

    assert resumo["estado"] == "encerrada"
    assert resumo["vantagem"] == dados["classificacao"][0]["pontos"] - dados["classificacao"][1]["pontos"]
    assert [clube["posicao"] for clube in resumo["rebaixados"]] == [17, 18, 19, 20]


def test_detalhe_da_temporada_em_cada_estado(andamento):
    encerrada = fabricar_temporada("2026")

    assert painel.detalhe_da_temporada(fabricar_temporada("2027", rodadas=0)) == "Começa em 28 de janeiro"
    assert painel.detalhe_da_temporada(andamento) == "Rodada 15 de 38"
    assert painel.detalhe_da_temporada(encerrada) == f"{encerrada['classificacao'][0]['time']} campeão"


def test_pagina_do_clube_separa_casa_fora_e_turnos(andamento):
    pagina = painel.montar_pagina_do_clube(andamento, "FLA", datetime(2027, 5, 1, tzinfo=timezone.utc))
    casa, fora = pagina["campanhas"]

    assert casa["jogos"] + fora["jogos"] == pagina["clube"]["jogos"]
    assert casa["pontos"] + fora["pontos"] == pagina["clube"]["pontos"]
    assert [len(turno["partidas"]) for turno in pagina["turnos"]] == [19, 19]
    assert [ponto["rodada"] for ponto in pagina["trajetoria"]] == list(range(1, 16))
    assert pagina["trajetoria"][-1]["posicao"] == pagina["clube"]["posicao"]
    assert {jogador["sigla"] for jogador in pagina["goleadores"]} == {"FLA"}


def test_proximo_jogo_ignora_cancelados_e_passados():
    agora = datetime(2027, 4, 26, tzinfo=timezone.utc)
    dados = fabricar_temporada("2027", rodadas=0)
    dados["partidas"] = [
        _partida(1, "FLA", "PAL", inicio_em="2027-04-24T20:00:00Z"),
        _partida(2, "PAL", "FLA", inicio_em="2027-04-27T20:00:00Z", status="cancelada"),
        _partida(3, "FLA", "SAN", inicio_em="2027-05-02T20:00:00Z"),
    ]

    assert painel.montar_pagina_do_clube(dados, "FLA", agora)["proximo_jogo"]["rodada"] == 3


def test_jogo_sem_horario_continua_sendo_o_proximo_ate_o_fim_do_dia():
    dados = fabricar_temporada("2027", rodadas=0, horario_definido=False)
    estreia = datetime(2027, 1, 28, 23, 30, tzinfo=painel.BRASILIA)

    hoje = painel.montar_pagina_do_clube(dados, "FLA", estreia)["proximo_jogo"]
    amanha = painel.montar_pagina_do_clube(dados, "FLA", estreia + timedelta(hours=1))["proximo_jogo"]

    assert (hoje["rodada"], amanha["rodada"]) == (1, 2)
