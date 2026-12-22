"""Temporadas sinteticas para os testes: todos contra todos, tabela calculada dos placares.

Tambem grava um site inteiro para inspecao ou para os testes de navegador:
    python -m tests.fabrica <diretorio> <pre|andamento|encerrada>
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from clubes import CLUBES
from normalizacao import normalizar_dados_dashboard

COMUNS = (
    "FLA",
    "PAL",
    "CRU",
    "FLU",
    "BAH",
    "CAP",
    "SAN",
    "RBB",
    "VAS",
    "CAM",
    "SAO",
    "COR",
    "CFC",
    "VIT",
    "MIR",
    "GRE",
)
CLUBES_2026 = (*COMUNS, "BOT", "INT", "REM", "CHA")
CLUBES_2027 = (*COMUNS, "FOR", "JUV", "NOV", "VNO")
RODADAS = 38


def confrontos(siglas: tuple[str, ...]) -> list[list[tuple[str, str]]]:
    """Turno e returno pelo metodo do circulo."""
    fixo, *giro = siglas
    turno = []
    for rodada in range(len(siglas) - 1):
        ordem = [fixo, *giro[rodada:], *giro[:rodada]]
        metade = len(ordem) // 2
        pares = list(zip(ordem[:metade], reversed(ordem[metade:]), strict=True))
        turno.append([(b, a) if (indice or rodada) % 2 else (a, b) for indice, (a, b) in enumerate(pares)])
    return turno + [[(visitante, mandante) for mandante, visitante in rodada] for rodada in turno]


def _tabela(partidas: list[dict], siglas: tuple[str, ...]) -> list[dict]:
    linhas = {
        sigla: dict.fromkeys(("jogos", "vitorias", "empates", "derrotas", "gols_pro", "gols_contra"), 0)
        for sigla in siglas
    }
    for partida in partidas:
        gols = partida["placar"]
        for lado, rival in (("mandante", "visitante"), ("visitante", "mandante")):
            linha = linhas[partida[lado]]
            linha["jogos"] += 1
            linha["gols_pro"] += gols[lado]
            linha["gols_contra"] += gols[rival]
            resultado = (
                "vitorias" if gols[lado] > gols[rival] else "empates" if gols[lado] == gols[rival] else "derrotas"
            )
            linha[resultado] += 1
    for sigla, linha in linhas.items():
        clube = CLUBES[sigla]
        linha.update(sigla=sigla, time=clube.nome, estado=clube.uf, cor=clube.cor, escudo=clube.escudo)
        linha["saldo"] = linha["gols_pro"] - linha["gols_contra"]
        linha["pontos"] = linha["vitorias"] * 3 + linha["empates"]
        linha["aproveitamento"] = round(linha["pontos"] / (linha["jogos"] * 3) * 100, 1) if linha["jogos"] else 0.0
    ordenadas = sorted(
        linhas.values(), key=lambda c: (-c["pontos"], -c["vitorias"], -c["saldo"], -c["gols_pro"], c["time"].casefold())
    )
    return [{"posicao": posicao, **linha} for posicao, linha in enumerate(ordenadas, start=1)]


def fabricar_temporada(
    ano: str = "2026",
    *,
    rodadas: int = RODADAS,
    parciais: int = 0,
    clubes: tuple[str, ...] | None = None,
    inicio: datetime | None = None,
    horario_definido: bool = True,
) -> dict:
    """Monta o documento de uma temporada com `rodadas` completas e `parciais` jogos da seguinte."""
    siglas = clubes or (CLUBES_2027 if ano == "2027" else CLUBES_2026)
    inicio = inicio or datetime(int(ano), 1, 28, 19, tzinfo=timezone.utc)
    disputados = rodadas * 10 + parciais
    partidas = []
    for rodada, jogos in enumerate(confrontos(siglas), start=1):
        # A pausa de seis semanas depois da rodada 18 imita o calendario real.
        dia = inicio + timedelta(days=7 * (rodada - 1) + (42 if rodada > 18 else 0))
        for indice, (mandante, visitante) in enumerate(jogos):
            encerrada = len(partidas) < disputados
            forca = siglas.index(visitante) - siglas.index(mandante)
            partida = {
                "id": 1000 + len(partidas),
                "rodada": rodada,
                "inicio_em": (dia + timedelta(days=indice // 5)).isoformat().replace("+00:00", "Z"),
                "status": "encerrada" if encerrada else "agendada",
                "mandante": mandante,
                "visitante": visitante,
                "placar": {
                    "mandante": max(0, (rodada + indice) % 3 + (forca > 4)) if encerrada else None,
                    "visitante": max(0, (rodada * 2 + indice) % 3 + (forca < -8) - 1) if encerrada else None,
                },
            }
            if not horario_definido:
                partida["horario_definido"] = False
            partidas.append(partida)

    encerradas = [partida for partida in partidas if partida["status"] == "encerrada"]
    rodada_atual = max(1, min(RODADAS, rodadas + bool(parciais)))
    classificacao = _tabela(encerradas, siglas)
    if not encerradas:
        classificacao.sort(key=lambda clube: clube["time"].casefold())
        for posicao, clube in enumerate(classificacao, start=1):
            clube["posicao"] = posicao
    artilharia = [
        {"jogador": nome, "time": CLUBES[sigla].nome, "sigla": sigla, "posicao": "Atacante", "gols": gols}
        for nome, sigla, gols in (
            ("Pedro Alves", "FLA", rodadas // 2 + 2),
            ("Caio Nunes", "PAL", rodadas // 2),
            ("Davi Rocha", "GRE", rodadas // 2),
            ("Enzo Lima", "FLA", rodadas // 3),
        )
        if encerradas
    ]
    dados = {
        "classificacao": classificacao,
        "artilharia": artilharia,
        "partidas": partidas,
        "info": {
            "campeonato": "Brasileirao Serie A",
            "temporada": ano,
            "rodadas_total": RODADAS,
            "rodada_atual": rodada_atual,
            "times_total": len(siglas),
            "campeonato_finalizado": rodadas == RODADAS,
            "lider": classificacao[0]["time"] if encerradas else None,
            "lider_pontos": classificacao[0]["pontos"],
            "artilheiro": artilharia[0]["jogador"] if artilharia else None,
            "artilheiro_gols": artilharia[0]["gols"] if artilharia else 0,
        },
        "fonte": "CBF",
        "fontes": {"classificacao": "CBF", "artilharia": "CBF", "partidas": "ge"},
        "dados_atualizados_em": (inicio + timedelta(days=7 * rodadas)).isoformat(),
        "agenda_desatualizada": False,
    }
    return normalizar_dados_dashboard(dados)


def gravar_site(diretorio: Path, ativa: dict, *arquivadas: dict) -> Path:
    """Grava a temporada ativa e o arquivo como o projeto espera; devolve o DATA_PATH."""
    destino = Path(diretorio) / "brasileirao.json"
    for caminho, dados in (
        (destino, ativa),
        *((destino.parent / "arquivo" / f"{dados['info']['temporada']}.json", dados) for dados in arquivadas),
    ):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    return destino


def site_no_estado(estado: str) -> tuple[dict, ...]:
    """Temporada 2027 no estado pedido, com 2026 no arquivo e datas relativas a hoje."""
    hoje = datetime.now(timezone.utc).replace(hour=19, minute=0, second=0, microsecond=0)
    anterior = fabricar_temporada("2026")
    if estado == "pre":
        inicio = hoje + timedelta(days=30)
        return fabricar_temporada("2027", rodadas=0, inicio=inicio, horario_definido=False), anterior
    if estado == "andamento":
        inicio = hoje - timedelta(days=7 * 14 + 1)
        ativa = fabricar_temporada("2027", rodadas=14, parciais=5, inicio=inicio)
        # Um jogo adiado e um ao vivo cobrem os avisos que nao dependem de placar final.
        ativa["partidas"][146].update(status="adiada", inicio_em=(hoje + timedelta(days=20)).isoformat())
        ativa["partidas"][147].update(status="em_andamento", placar={"mandante": 1, "visitante": 0})
        return ativa, anterior
    return (anterior,)


if __name__ == "__main__":
    print(gravar_site(Path(sys.argv[1]), *site_no_estado(sys.argv[2])))
