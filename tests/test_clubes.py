import struct
from pathlib import Path

import pytest

from clubes import CLUBES, ClubeDesconhecidoError, aplicar_cadastro, clube_por_nome, clube_por_sigla
from painel import contraste, tinta_sobre


def test_toda_grafia_leva_ao_proprio_clube():
    for clube in CLUBES.values():
        for grafia in (clube.nome, *clube.grafias, clube.nome.upper(), f"{clube.nome}-{clube.uf}", f"{clube.nome} SAF"):
            assert clube_por_nome(grafia) is clube, grafia


@pytest.mark.parametrize(
    ("nome", "sigla"),
    [
        ("Grêmio", "GRE"),
        ("Grêmio Novorizontino", "NOV"),
        ("Coritiba SAF", "CFC"),
        ("Vasco da Gama Saf", "VAS"),
        ("Atlético Mineiro Saf - MG", "CAM"),
        ("  são   paulo ", "SAO"),
    ],
)
def test_reconhece_grafias_das_fontes(nome, sigla):
    assert clube_por_nome(nome).sigla == sigla


@pytest.mark.parametrize("nome", ["Botafogo-SP", "Atlético-GO", "Operário", "Vila", "", None])
def test_clube_fora_do_cadastro_e_recusado(nome):
    with pytest.raises(ClubeDesconhecidoError):
        clube_por_nome(nome)


def test_cadastro_substitui_nome_e_escudo_antigos_sem_tocar_no_resto():
    linhas = [{"sigla": "CAP", "time": "Athletico Paranaense", "pontos": 3}, {"sigla": "ZZZ", "time": "Outro"}]

    aplicar_cadastro(linhas)

    assert linhas[0] == {
        "sigla": "CAP",
        "time": "Athletico-PR",
        "estado": "PR",
        "cor": CLUBES["CAP"].cor,
        "escudo": "static/img/escudos/normalizados/CAP.png",
        "pontos": 3,
    }
    assert linhas[1] == {"sigla": "ZZZ", "time": "Outro"}


def test_sigla_ausente_nao_encontra_clube():
    assert clube_por_sigla(None) is None
    assert clube_por_sigla(" pal ").nome == "Palmeiras"


@pytest.mark.parametrize("clube", CLUBES.values(), ids=CLUBES)
def test_escudo_e_quadrado_com_fundo_transparente(clube):
    conteudo = Path(clube.escudo).read_bytes()
    largura, altura = struct.unpack(">II", conteudo[16:24])

    assert conteudo[:8] == b"\x89PNG\r\n\x1a\n"
    assert largura == altura >= 64
    assert conteudo[25] == 6  # RGBA.


@pytest.mark.parametrize("clube", CLUBES.values(), ids=CLUBES)
def test_cor_do_clube_permite_texto_legivel(clube):
    assert contraste(clube.cor, tinta_sobre(clube.cor)) >= 4.5
