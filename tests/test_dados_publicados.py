"""Confere os arquivos reais de data/, inclusive depois de cada atualizacao automatica."""

import json
from pathlib import Path

import pytest

from clubes import CLUBES
from dados_schema import validar_dados_dashboard
from painel import montar_tabela
from temporada import ENCERRADA, estado_temporada

DATA = Path(__file__).resolve().parents[1] / "data"
ATIVA = DATA / "brasileirao.json"
ARQUIVADAS = sorted((DATA / "arquivo").glob("*.json"))


@pytest.mark.parametrize("caminho", [ATIVA, *ARQUIVADAS], ids=lambda caminho: caminho.stem)
def test_documento_valido_com_clubes_do_cadastro(caminho):
    dados = json.loads(caminho.read_text(encoding="utf-8"))

    validar_dados_dashboard(dados)
    assert {clube["sigla"] for clube in dados["classificacao"]} <= CLUBES.keys()
    assert len(dados["partidas"]) == 380


@pytest.mark.parametrize("caminho", ARQUIVADAS, ids=lambda caminho: caminho.stem)
def test_arquivo_guarda_temporada_encerrada_e_anterior_a_ativa(caminho):
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    ativa = json.loads(ATIVA.read_text(encoding="utf-8"))["info"]["temporada"]

    assert dados["info"]["temporada"] == caminho.stem < ativa
    assert estado_temporada(dados) == ENCERRADA


def test_classificados_de_2026():
    dados = json.loads((DATA / "arquivo" / "2026.json").read_text(encoding="utf-8"))
    por_zona = {}
    for clube in montar_tabela(dados):
        por_zona.setdefault(getattr(clube["zona"], "id", None), []).append(clube["sigla"])

    assert por_zona == {
        "libertadores": ["FLA", "PAL", "CRU", "FLU", "BAH", "GRE"],
        "pre-libertadores": ["CAP", "SAN"],
        "sulamericana": ["RBB", "VAS", "CAM", "SAO", "COR", "CFC"],
        None: ["VIT", "MIR"],
        "rebaixamento": ["BOT", "INT", "REM", "CHA"],
    }
