import json
from datetime import datetime

import pytest

from temporada import (
    EM_ANDAMENTO,
    ENCERRADA,
    PRE_TEMPORADA,
    estado_temporada,
    temporada_brasileirao_atual,
    vaga_por_copa,
    zona_do_clube,
    zonas_da_temporada,
)
from tests.fabrica import fabricar_temporada


def test_temporada_atual_vem_do_arquivo_e_nao_do_relogio(tmp_path):
    arquivo = tmp_path / "dados.json"
    arquivo.write_text(json.dumps({"info": {"temporada": "2019"}}), encoding="utf-8")

    assert temporada_brasileirao_atual(arquivo) == "2019"


@pytest.mark.parametrize("conteudo", [None, "{invalido", "[]", '{"info": {}}'])
def test_sem_arquivo_legivel_usa_o_ano_corrente(tmp_path, conteudo):
    arquivo = tmp_path / "dados.json"
    if conteudo is not None:
        arquivo.write_text(conteudo, encoding="utf-8")

    assert temporada_brasileirao_atual(arquivo) == str(datetime.now().year)


def test_estado_acompanha_os_jogos():
    assert estado_temporada(fabricar_temporada("2027", rodadas=0)) == PRE_TEMPORADA
    assert estado_temporada(fabricar_temporada("2027", rodadas=0, parciais=1)) == EM_ANDAMENTO
    assert estado_temporada(fabricar_temporada("2027", rodadas=37)) == EM_ANDAMENTO
    assert estado_temporada(fabricar_temporada("2027")) == ENCERRADA


def test_primeiro_jogo_ao_vivo_ja_abre_o_campeonato():
    dados = fabricar_temporada("2027", rodadas=0)
    dados["partidas"][0]["status"] = "em_andamento"

    assert estado_temporada(dados) == EM_ANDAMENTO


def _zonas(temporada):
    return [getattr(zona_do_clube(temporada, "XXX", posicao), "id", None) for posicao in range(1, 21)]


def test_zonas_do_regulamento_valem_ate_as_copas_terminarem():
    esperado = ["libertadores"] * 4 + ["pre-libertadores"] + ["sulamericana"] * 6 + [None] * 5 + ["rebaixamento"] * 4

    assert _zonas("2027") == esperado
    assert zonas_da_temporada("2040") == zonas_da_temporada("2027")


def test_zonas_finais_de_2026_seguem_os_classificados_de_verdade():
    assert _zonas("2026") == (
        ["libertadores"] * 5 + ["pre-libertadores"] * 2 + ["sulamericana"] * 6 + [None] * 3 + ["rebaixamento"] * 4
    )


def test_vaga_por_copa_vale_mais_que_a_posicao():
    assert zona_do_clube("2026", "GRE", 16).id == "libertadores"
    assert vaga_por_copa("2026", "GRE") == "vice da Copa do Brasil"
    assert vaga_por_copa("2026", "MIR") is None
    assert zona_do_clube("2027", "GRE", 16) is None
