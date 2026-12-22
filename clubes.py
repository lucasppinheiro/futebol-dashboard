"""Cadastro unico dos clubes: nome exibido, sigla, UF, cor, escudo e grafias das fontes.

A busca e exata, sem trechos: "Gremio Novorizontino" nunca vira "Gremio". Um clube que
suba de divisao precisa entrar aqui antes de aparecer no painel.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Any


class ClubeDesconhecidoError(ValueError):
    """A fonte publicou um clube que nao esta no cadastro."""


@dataclass(frozen=True)
class Clube:
    sigla: str
    nome: str
    uf: str
    cor: str
    grafias: tuple[str, ...] = ()

    @property
    def escudo(self) -> str:
        return f"static/img/escudos/normalizados/{self.sigla}.png"


CLUBES: dict[str, Clube] = {
    clube.sigla: clube
    for clube in (
        Clube("BAH", "Bahia", "BA", "#004A99", ("EC Bahia",)),
        Clube("BOT", "Botafogo", "RJ", "#000000", ("Botafogo FR",)),
        Clube(
            "CAM",
            "Atlético-MG",
            "MG",
            "#000000",
            ("Atlético Mineiro", "CA Mineiro", "Clube Atlético Mineiro", "Atl\ufffdtico Mineiro"),
        ),
        Clube(
            "CAP",
            "Athletico-PR",
            "PR",
            "#E11D1D",
            ("Athletico Paranaense", "CA Paranaense", "Club Athletico Paranaense"),
        ),
        Clube("CFC", "Coritiba", "PR", "#006633", ("Coritiba FBC", "Coritiba FC")),
        Clube("CHA", "Chapecoense", "SC", "#008000", ("Chapecoense AF",)),
        Clube("COR", "Corinthians", "SP", "#000000", ("SC Corinthians", "SC Corinthians Paulista")),
        Clube("CRU", "Cruzeiro", "MG", "#003DA5", ("Cruzeiro EC",)),
        Clube("FLA", "Flamengo", "RJ", "#E11D1D", ("CR Flamengo",)),
        Clube("FLU", "Fluminense", "RJ", "#7B0023", ("Fluminense FC",)),
        Clube("FOR", "Fortaleza", "CE", "#0055A5", ("Fortaleza EC",)),
        Clube("GRE", "Grêmio", "RS", "#0072B5", ("Grêmio FBPA", "Gr\ufffdmio")),
        Clube("INT", "Internacional", "RS", "#E30613", ("SC Internacional",)),
        Clube("JUV", "Juventude", "RS", "#007F30", ("EC Juventude",)),
        Clube("MIR", "Mirassol", "SP", "#FFD700", ("Mirassol FC",)),
        Clube("NOV", "Novorizontino", "SP", "#F2C500", ("Grêmio Novorizontino", "GE Novorizontino")),
        Clube("PAL", "Palmeiras", "SP", "#006437", ("SE Palmeiras",)),
        Clube("RBB", "Bragantino", "SP", "#E30613", ("Red Bull Bragantino", "RB Bragantino")),
        Clube("REM", "Remo", "PA", "#00008B", ("Clube do Remo",)),
        Clube("SAN", "Santos", "SP", "#000000", ("Santos FC",)),
        Clube("SAO", "São Paulo", "SP", "#D8121F", ("São Paulo FC", "S\ufffdo Paulo")),
        Clube("VAS", "Vasco", "RJ", "#000000", ("Vasco da Gama", "CR Vasco da Gama")),
        Clube("VIT", "Vitória", "BA", "#E11D1D", ("EC Vitória", "Vit\ufffdria")),
        Clube("VNO", "Vila Nova", "GO", "#D81E29", ("Vila Nova FC",)),
    )
}


def _chave(nome: str) -> str:
    """Ignora acentos, caixa, espacos repetidos e a forma juridica SAF."""
    decomposto = unicodedata.normalize("NFKD", str(nome))
    sem_acentos = "".join(letra for letra in decomposto if not unicodedata.combining(letra))
    chave = " ".join(sem_acentos.casefold().split())
    return re.sub(r" saf(?=$|\s*-)", "", chave)


def chave_alfabetica(nome: str) -> str:
    """Ordena sem separar acentos nem maiusculas: "Atletico" vem junto de "Athletico"."""
    return _chave(nome)


_POR_NOME: dict[str, Clube] = {
    _chave(grafia): clube for clube in CLUBES.values() for grafia in (clube.nome, *clube.grafias)
}


def clube_por_sigla(sigla: Any) -> Clube | None:
    return CLUBES.get(str(sigla or "").strip().upper())


def clube_por_nome(nome: Any) -> Clube:
    """Encontra o clube pela grafia da fonte, aceitando o sufixo de UF da CBF ("Flamengo-RJ")."""
    chave = _chave(nome or "")
    clube = _POR_NOME.get(chave)
    if clube:
        return clube

    com_uf = re.fullmatch(r"(.+?)\s*-\s*([a-z]{2})", chave)
    if com_uf:
        clube = _POR_NOME.get(com_uf.group(1))
        # "Botafogo-SP" e outro clube: o sufixo precisa confirmar a UF do cadastro.
        if clube and clube.uf.casefold() == com_uf.group(2):
            return clube
    raise ClubeDesconhecidoError(f"Clube fora do cadastro: {str(nome)!r}")


def aplicar_cadastro(itens: list[dict[str, Any]]) -> None:
    """Atualiza nome, UF, cor e escudo de linhas de classificacao ja identificadas por sigla."""
    for item in itens:
        clube = clube_por_sigla(item.get("sigla"))
        if clube:
            item.update(time=clube.nome, estado=clube.uf, cor=clube.cor, escudo=clube.escudo)
