"""Transforma o documento de uma temporada no que as paginas mostram.

Nada aqui acessa rede, arquivo ou relogio: a mesma entrada gera sempre a mesma pagina.
"""

from datetime import date, datetime, timedelta, timezone
from itertools import groupby
from math import ceil, floor, sqrt
from typing import Any

from temporada import ENCERRADA, PRE_TEMPORADA, estado_temporada, vaga_por_copa, zona_do_clube, zonas_da_temporada

BRASILIA = timezone(timedelta(hours=-3))
MESES = (
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)
DIAS_DA_SEMANA = ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo")
# "Agendada" e "encerrada" ja ficam claras pelo horario e pelo placar.
AVISO_DE_STATUS = {
    "em_andamento": "Ao vivo",
    "intervalo": "Intervalo",
    "adiada": "Adiado",
    "suspensa": "Suspenso",
    "cancelada": "Cancelado",
}
DIAS_DE_PAUSA = 21
PONTOS = {"V": 3, "E": 1, "D": 0}


def numero(valor: float, casas: int = 1) -> str:
    """Formata com virgula decimal: 71.9 vira "71,9"."""
    return f"{valor:.{casas}f}".replace(".", ",")


def _luminancia(cor: str) -> float:
    canais = [int(cor[inicio : inicio + 2], 16) / 255 for inicio in (1, 3, 5)]
    lineares = [canal / 12.92 if canal <= 0.03928 else ((canal + 0.055) / 1.055) ** 2.4 for canal in canais]
    return 0.2126 * lineares[0] + 0.7152 * lineares[1] + 0.0722 * lineares[2]


def contraste(cor: str, outra: str) -> float:
    claro, escuro = sorted((_luminancia(cor), _luminancia(outra)), reverse=True)
    return (claro + 0.05) / (escuro + 0.05)


def tinta_sobre(cor: str) -> str:
    """Escolhe texto branco ou escuro, o que contrastar mais com a cor do clube."""
    return max(("#ffffff", "#10231b"), key=lambda tinta: contraste(cor, tinta))


def lista_em_texto(itens: list[str]) -> str:
    return " e ".join([", ".join(itens[:-1]), itens[-1]]) if len(itens) > 1 else "".join(itens)


def data_extensa(dia: date) -> str:
    return f"{'1º' if dia.day == 1 else dia.day} de {MESES[dia.month - 1]}"


def instante_partida(partida: dict[str, Any]) -> datetime:
    try:
        instante = datetime.fromisoformat(str(partida.get("inicio_em") or "").replace("Z", "+00:00"))
    except ValueError:
        return datetime.max.replace(tzinfo=timezone.utc)
    return instante if instante.tzinfo else instante.replace(tzinfo=timezone.utc)


def dia_da_partida(partida: dict[str, Any]) -> date:
    instante = instante_partida(partida)
    return instante.date() if instante.year == datetime.max.year else instante.astimezone(BRASILIA).date()


def partida_para_exibicao(partida: dict[str, Any], clubes: dict[str, dict]) -> dict[str, Any]:
    dia = dia_da_partida(partida)
    horario_definido = partida.get("horario_definido") is not False
    return {
        **partida,
        "mandante_time": clubes[partida["mandante"]],
        "visitante_time": clubes[partida["visitante"]],
        "dia": dia,
        "dia_extenso": f"{DIAS_DA_SEMANA[dia.weekday()]}, {data_extensa(dia)}",
        "data_curta": f"{dia.day} {MESES[dia.month - 1][:3]}",
        "hora": instante_partida(partida).astimezone(BRASILIA).strftime("%H:%M") if horario_definido else None,
        "encerrada": partida["status"] == "encerrada",
        "tem_placar": partida["placar"].get("mandante") is not None and partida["placar"].get("visitante") is not None,
        "aviso": AVISO_DE_STATUS.get(partida["status"]),
    }


def _resultado(partida: dict[str, Any], sigla: str) -> str:
    em_casa = partida["mandante"] == sigla
    pro = partida["placar"]["mandante" if em_casa else "visitante"]
    contra = partida["placar"]["visitante" if em_casa else "mandante"]
    return "V" if pro > contra else "E" if pro == contra else "D"


def _encerradas(dados: dict[str, Any]) -> list[dict[str, Any]]:
    encerradas = [partida for partida in dados.get("partidas", []) if partida["status"] == "encerrada"]
    return sorted(encerradas, key=lambda partida: (instante_partida(partida), partida["id"]))


def montar_rodadas(dados: dict[str, Any], clubes: dict[str, dict]) -> list[dict[str, Any]]:
    """Agrupa os jogos por rodada e por dia, com os dados de cada barra da regua."""
    por_numero: dict[int, list[dict[str, Any]]] = {
        numero_rodada: [] for numero_rodada in range(1, dados["info"]["rodadas_total"] + 1)
    }
    for partida in dados.get("partidas", []):
        por_numero[partida["rodada"]].append(partida_para_exibicao(partida, clubes))

    gols_por_rodada = {
        numero_rodada: sum(sum(p["placar"].values()) for p in partidas if p["encerrada"])
        for numero_rodada, partidas in por_numero.items()
    }
    recorde = max(gols_por_rodada.values(), default=0)

    rodadas: list[dict[str, Any]] = []
    dia_anterior: date | None = None
    for numero_rodada, partidas in por_numero.items():
        partidas.sort(key=lambda partida: (instante_partida(partida), partida["id"]))
        # Um jogo adiado para meses depois nao pode deslocar a rodada na linha do tempo.
        dia_base = partidas[(len(partidas) - 1) // 2]["dia"] if partidas else None
        encerradas = sum(partida["encerrada"] for partida in partidas)
        gols = gols_por_rodada[numero_rodada]
        situacao = "futura" if not encerradas else "completa" if encerradas == len(partidas) else "parcial"
        descricao = [f"Rodada {numero_rodada}"]
        if dia_base:
            descricao.append(data_extensa(dia_base))
        if encerradas:
            descricao.append(f"{gols} {'gol' if gols == 1 else 'gols'}")
        rodadas.append(
            {
                "numero": numero_rodada,
                "dias": [
                    {"titulo": titulo, "partidas": list(jogos)}
                    for titulo, jogos in groupby(partidas, key=lambda partida: partida["dia_extenso"])
                ],
                "total_partidas": len(partidas),
                "horarios_a_definir": any(partida["hora"] is None for partida in partidas),
                "situacao": situacao,
                "gols": gols,
                "altura": round(gols / recorde * 100) if recorde else 0,
                "mes": MESES[dia_base.month - 1][:3] if dia_base else None,
                "pausa_antes": bool(dia_base and dia_anterior and (dia_base - dia_anterior).days > DIAS_DE_PAUSA),
                "descricao": ", ".join(descricao),
            }
        )
        dia_anterior = dia_base or dia_anterior

    mes_anterior = None
    for rodada in rodadas:
        rodada["abre_mes"] = rodada["mes"] is not None and rodada["mes"] != mes_anterior
        mes_anterior = rodada["mes"] or mes_anterior
    return rodadas


def montar_tabela(dados: dict[str, Any]) -> list[dict[str, Any]]:
    """Classificacao com zona, forma recente e os destaques de ataque e defesa."""
    temporada = dados["info"]["temporada"]
    linhas = dados["classificacao"]
    houve_jogos = any(linha["jogos"] for linha in linhas)
    # Quem ainda nao estreou sofreu zero gols, mas nao tem a melhor defesa.
    estrearam = [linha for linha in linhas if linha["jogos"]]
    melhor_ataque = max((linha["gols_pro"] for linha in estrearam), default=None)
    melhor_defesa = min((linha["gols_contra"] for linha in estrearam), default=None)
    forma: dict[str, list[str]] = {linha["sigla"]: [] for linha in linhas}
    for partida in _encerradas(dados):
        for lado in ("mandante", "visitante"):
            forma[partida[lado]].append(_resultado(partida, partida[lado]))
    return [
        {
            **linha,
            "zona": zona_do_clube(temporada, linha["sigla"], linha["posicao"]) if houve_jogos else None,
            "vaga_por_copa": vaga_por_copa(temporada, linha["sigla"]) if houve_jogos else None,
            "forma": forma[linha["sigla"]][-5:],
            "melhor_ataque": linha["jogos"] > 0 and linha["gols_pro"] == melhor_ataque,
            "melhor_defesa": linha["jogos"] > 0 and linha["gols_contra"] == melhor_defesa,
        }
        for linha in linhas
    ]


def montar_artilharia(dados: dict[str, Any], clubes: dict[str, dict]) -> list[dict[str, Any]]:
    """Numera com empates: quem tem os mesmos gols divide a posicao."""
    artilharia = dados["artilharia"]
    return [
        {
            **jogador,
            "colocacao": 1 + sum(outro["gols"] > jogador["gols"] for outro in artilharia),
            "clube": clubes.get(jogador["sigla"]),
        }
        for jogador in artilharia
    ]


def _campanha(partidas: list[dict[str, Any]], sigla: str) -> dict[str, Any]:
    resultados = [_resultado(partida, sigla) for partida in partidas]
    gols_pro = sum(p["placar"]["mandante" if p["mandante"] == sigla else "visitante"] for p in partidas)
    gols_contra = sum(p["placar"]["visitante" if p["mandante"] == sigla else "mandante"] for p in partidas)
    pontos = sum(PONTOS[resultado] for resultado in resultados)
    return {
        "jogos": len(partidas),
        "pontos": pontos,
        "vitorias": resultados.count("V"),
        "empates": resultados.count("E"),
        "derrotas": resultados.count("D"),
        "gols_pro": gols_pro,
        "gols_contra": gols_contra,
        "aproveitamento": round(pontos / (len(partidas) * 3) * 100, 1) if partidas else 0.0,
    }


def montar_mandos(dados: dict[str, Any], limite: int = 5) -> dict[str, list[dict[str, Any]]]:
    """Melhores campanhas em casa e fora, pelo aproveitamento; quem nao pontuou fica de fora."""
    encerradas = _encerradas(dados)
    rankings = {}
    for recorte, lado in (("casa", "mandante"), ("fora", "visitante")):
        campanhas = []
        for clube in dados["classificacao"]:
            partidas = [partida for partida in encerradas if partida[lado] == clube["sigla"]]
            campanha = _campanha(partidas, clube["sigla"])
            if campanha["pontos"]:
                campanhas.append({"clube": clube, **campanha})
        campanhas.sort(
            key=lambda item: (
                -item["aproveitamento"],
                -item["vitorias"],
                item["gols_contra"] - item["gols_pro"],
                item["clube"]["posicao"],
            )
        )
        rankings[recorte] = campanhas[:limite]
    return rankings


def _marcas(minimo: float, maximo: float) -> list[dict[str, float]]:
    """Valores redondos para o eixo, no maximo cinco, com a posicao em % da area."""
    amplitude = maximo - minimo
    passo = next((passo for passo in (0.1, 0.2, 0.5, 1, 2) if amplitude / passo <= 5), 5)
    primeiro, ultimo = ceil(minimo / passo), floor(maximo / passo)
    return [
        {"valor": round(indice * passo, 1), "posicao": round((indice * passo - minimo) / amplitude * 100, 2)}
        for indice in range(max(primeiro, 0), ultimo + 1)
    ]


def _separar_coincidentes(pontos: list[dict[str, Any]]) -> None:
    """Desloca, em larguras de escudo, os clubes de mesma media: nas primeiras rodadas sao muitos."""
    grupos: dict[tuple[float, float], list[dict[str, Any]]] = {}
    for ponto in pontos:
        grupos.setdefault((ponto["x"], ponto["y"]), []).append(ponto)
    for grupo in grupos.values():
        colunas = ceil(sqrt(len(grupo)))
        linhas = ceil(len(grupo) / colunas)
        for indice, ponto in enumerate(grupo):
            linha, coluna = divmod(indice, colunas)
            na_linha = min(colunas, len(grupo) - linha * colunas)
            ponto["desvio_x"] = coluna - (na_linha - 1) / 2
            ponto["desvio_y"] = linha - (linhas - 1) / 2


def montar_mapa(classificacao: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Posiciona cada clube por gols marcados e sofridos por jogo, em % da area do grafico."""
    clubes = [clube for clube in classificacao if clube["jogos"]]
    if not clubes:
        return None
    pontos = [
        {
            "clube": clube,
            "marcados": clube["gols_pro"] / clube["jogos"],
            "sofridos": clube["gols_contra"] / clube["jogos"],
        }
        for clube in clubes
    ]

    def escala(campo: str) -> tuple[float, float]:
        valores = [ponto[campo] for ponto in pontos]
        folga = max((max(valores) - min(valores)) * 0.12, 0.1)
        return min(valores) - folga, max(valores) + folga

    (x_min, x_max), (y_min, y_max) = escala("marcados"), escala("sofridos")
    for ponto in pontos:
        ponto["x"] = round((ponto["marcados"] - x_min) / (x_max - x_min) * 100, 2)
        # Menos gols sofridos fica no alto.
        ponto["y"] = round((ponto["sofridos"] - y_min) / (y_max - y_min) * 100, 2)
    _separar_coincidentes(pontos)
    media = sum(clube["gols_pro"] for clube in clubes) / sum(clube["jogos"] for clube in clubes)
    return {
        "pontos": pontos,
        "media": media,
        "marcas_x": _marcas(x_min, x_max),
        "marcas_y": _marcas(y_min, y_max),
        "media_x": round((media - x_min) / (x_max - x_min) * 100, 2),
        "media_y": round((media - y_min) / (y_max - y_min) * 100, 2),
    }


def montar_resumo(dados: dict[str, Any]) -> dict[str, Any]:
    """Fatos da abertura: estreia, lideranca ou desfecho, conforme o estado."""
    classificacao = dados["classificacao"]
    artilharia = dados["artilharia"]
    partidas = sorted(dados.get("partidas", []), key=instante_partida)
    dias = [dia_da_partida(partida) for partida in partidas]
    goleadores = [jogador for jogador in artilharia if jogador["gols"] == artilharia[0]["gols"]]
    zona_final = zonas_da_temporada(dados["info"]["temporada"])[-1]
    return {
        "estado": estado_temporada(dados),
        "tem_resultados": any(clube["jogos"] for clube in classificacao),
        "lider": classificacao[0],
        "vice": classificacao[1] if len(classificacao) > 1 else None,
        "vantagem": classificacao[0]["pontos"] - classificacao[1]["pontos"] if len(classificacao) > 1 else 0,
        "goleadores": goleadores,
        "rebaixados": [
            clube
            for clube in classificacao
            if zona_final.id == "rebaixamento" and zona_final.inicio <= clube["posicao"] <= zona_final.fim
        ],
        "estreia": dias[0] if dias else None,
        "encerramento": dias[-1] if dias else None,
    }


def detalhe_da_temporada(dados: dict[str, Any]) -> str:
    """Uma linha para o seletor de temporadas."""
    resumo = montar_resumo(dados)
    if resumo["estado"] == ENCERRADA:
        return f"{resumo['lider']['time']} campeão"
    if resumo["estado"] == PRE_TEMPORADA:
        return f"Começa em {data_extensa(resumo['estreia'])}" if resumo["estreia"] else "Calendário a confirmar"
    return f"Rodada {dados['info']['rodada_atual']} de {dados['info']['rodadas_total']}"


def montar_pagina_do_clube(dados: dict[str, Any], sigla: str, agora: datetime) -> dict[str, Any]:
    clubes = {clube["sigla"]: clube for clube in dados["classificacao"]}
    clube = next(linha for linha in montar_tabela(dados) if linha["sigla"] == sigla)
    partidas = [
        partida_para_exibicao(partida, clubes)
        for partida in dados.get("partidas", [])
        if sigla in {partida["mandante"], partida["visitante"]}
    ]
    partidas.sort(key=lambda partida: partida["rodada"])
    for partida in partidas:
        em_casa = partida["mandante"] == sigla
        partida["em_casa"] = em_casa
        partida["adversario"] = partida["visitante_time" if em_casa else "mandante_time"]
        partida["resultado"] = _resultado(partida, sigla) if partida["encerrada"] else None

    por_data = sorted(partidas, key=lambda partida: (instante_partida(partida), partida["id"]))
    encerradas = [partida for partida in por_data if partida["encerrada"]]
    hoje = agora.astimezone(BRASILIA).date()
    proximos = [
        partida
        for partida in por_data
        if partida["status"] == "agendada"
        and (partida["dia"] >= hoje if partida["hora"] is None else instante_partida(partida) > agora)
    ]

    metade = dados["info"]["rodadas_total"] // 2
    historico = dados.get("classificacao_por_rodada") or {}
    trajetoria = [
        {"rodada": int(rodada), "posicao": linha["posicao"]}
        for rodada, tabela in sorted(historico.items(), key=lambda item: int(item[0]))
        for linha in tabela
        if linha["sigla"] == sigla
    ]
    return {
        "clube": clube,
        "zonas": zonas_da_temporada(dados["info"]["temporada"]),
        "proximo_jogo": proximos[0] if proximos else None,
        "ultimo_jogo": encerradas[-1] if encerradas else None,
        "turnos": [
            {"titulo": "Primeiro turno", "partidas": [p for p in partidas if p["rodada"] <= metade]},
            {"titulo": "Segundo turno", "partidas": [p for p in partidas if p["rodada"] > metade]},
        ],
        "campanhas": [
            {"recorte": "Em casa", **_campanha([p for p in encerradas if p["em_casa"]], sigla)},
            {"recorte": "Fora", **_campanha([p for p in encerradas if not p["em_casa"]], sigla)},
        ]
        if encerradas
        else [],
        "trajetoria": trajetoria if len(trajetoria) > 1 else [],
        "goleadores": [jogador for jogador in montar_artilharia(dados, clubes) if jogador["sigla"] == sigla],
    }


def montar_pagina(dados: dict[str, Any], rodada: int | None = None) -> dict[str, Any]:
    """Contexto da pagina inicial de uma temporada."""
    clubes = {clube["sigla"]: clube for clube in dados["classificacao"]}
    resumo = montar_resumo(dados)
    rodada_atual = max(1, dados["info"]["rodada_atual"])
    return {
        "resumo": resumo,
        "rodadas": montar_rodadas(dados, clubes),
        "rodada_atual": rodada_atual,
        "rodada_aberta": rodada if rodada and 1 <= rodada <= dados["info"]["rodadas_total"] else rodada_atual,
        "tabela": montar_tabela(dados),
        "zonas": zonas_da_temporada(dados["info"]["temporada"]) if resumo["tem_resultados"] else (),
        "artilharia": montar_artilharia(dados, clubes),
        "mandos": montar_mandos(dados),
        "mapa": montar_mapa(dados["classificacao"]),
    }
