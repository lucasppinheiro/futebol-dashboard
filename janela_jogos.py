"""Decide quando vale consultar as fontes e quando um resultado esta atrasado.

Usa somente a biblioteca padrao: o workflow executa este arquivo antes de
instalar qualquer dependencia.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

HORARIO_DIARIO = "25 9"

BRASILIA = timezone(timedelta(hours=-3))
ANTECEDENCIA = timedelta(minutes=10)
DURACAO_DA_JANELA = timedelta(hours=8)
TOLERANCIA_DO_RESULTADO = timedelta(hours=4)
# Tabela e artilharia podem fechar algumas horas depois do ultimo jogo.
MARGEM_APOS_ULTIMO_JOGO = timedelta(days=2)
STATUS_COM_DESFECHO = {"encerrada", "adiada", "cancelada"}
STATUS_AGUARDANDO_RESULTADO = {"agendada", "em_andamento", "intervalo"}


def _periodo_de_inicio(partida: dict[str, Any]) -> tuple[datetime, datetime] | None:
    """Devolve o primeiro e o ultimo instante em que o jogo pode comecar."""
    try:
        inicio = datetime.fromisoformat(str(partida.get("inicio_em") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    if inicio.tzinfo is None:
        inicio = inicio.replace(tzinfo=timezone.utc)
    if partida.get("horario_definido") is not False:
        return inicio, inicio
    dia = inicio.astimezone(BRASILIA).replace(hour=0, minute=0, second=0, microsecond=0)
    return dia, dia + timedelta(days=1)


def _partidas(dados: Any) -> list[dict[str, Any]] | None:
    partidas = dados.get("partidas") if isinstance(dados, dict) else None
    if not isinstance(partidas, list):
        return None
    return [partida for partida in partidas if isinstance(partida, dict)]


def jogo_na_janela(partida: dict[str, Any], agora: datetime) -> bool:
    if partida.get("status") in STATUS_COM_DESFECHO:
        return False
    periodo = _periodo_de_inicio(partida)
    if periodo is None:
        return False
    primeiro, ultimo = periodo
    return primeiro - ANTECEDENCIA <= agora <= ultimo + DURACAO_DA_JANELA


def prazo_resultado_pendente(dados: dict[str, Any]) -> datetime | None:
    """Devolve quando o jogo pendente mais antigo passa a ter resultado atrasado."""
    if (dados.get("info") or {}).get("campeonato_finalizado") is True:
        return None
    periodos = [
        _periodo_de_inicio(partida)
        for partida in _partidas(dados) or []
        if partida.get("status") in STATUS_AGUARDANDO_RESULTADO
    ]
    prazos = [periodo[1] + TOLERANCIA_DO_RESULTADO for periodo in periodos if periodo is not None]
    return min(prazos, default=None)


def decidir_atualizacao(dados: Any, evento: str, cron: str, agora: datetime) -> tuple[bool, str]:
    if evento != "schedule":
        return True, "execucao manual"
    partidas = _partidas(dados) or []
    periodos = [periodo for periodo in map(_periodo_de_inicio, partidas) if periodo is not None]
    if not periodos:
        return True, "snapshot sem agenda legivel; o job principal reporta o problema"
    if cron.startswith(f"{HORARIO_DIARIO} "):
        estreia = min(primeiro for primeiro, _ in periodos)
        ultimo_jogo = max(ultimo for _, ultimo in periodos)
        if estreia <= agora <= ultimo_jogo + MARGEM_APOS_ULTIMO_JOGO:
            return True, "verificacao diaria do campeonato em curso"
        return False, "o campeonato ainda nao comecou ou ja terminou"
    em_aberto = sum(jogo_na_janela(partida, agora) for partida in partidas)
    if em_aberto:
        return True, f"{em_aberto} jogo(s) na janela"
    return False, "nenhum jogo na janela"


def main() -> None:
    padrao = Path(__file__).resolve().parent / "data" / "brasileirao.json"
    try:
        dados = json.loads(Path(os.environ.get("DATA_PATH") or padrao).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        dados = None

    decisao, motivo = decidir_atualizacao(
        dados,
        os.environ.get("EVENTO", ""),
        os.environ.get("CRON", ""),
        datetime.now(timezone.utc),
    )
    print(f"{'Atualizar' if decisao else 'Dispensar'}: {motivo}.")

    saida = os.environ.get("GITHUB_OUTPUT")
    if saida:
        with open(saida, "a", encoding="utf-8", newline="\n") as arquivo:
            arquivo.write(f"atualizar={'true' if decisao else 'false'}\n")


if __name__ == "__main__":
    main()
