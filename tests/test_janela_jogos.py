import json
from datetime import datetime, timedelta, timezone

import pytest

import janela_jogos

CRON_DE_JOGO = "10,40 14-23,0-4 * 2-11 *"
CRON_DIARIO = "25 9 * 2-11 *"


def _partida(inicio="2027-04-11T19:00:00Z", status="agendada", **extra):
    return {"id": 1, "rodada": 10, "inicio_em": inicio, "status": status, **extra}


def _utc(texto):
    return datetime.fromisoformat(texto).replace(tzinfo=timezone.utc)


def _dados(*partidas, finalizado=False):
    return {"info": {"campeonato_finalizado": finalizado}, "partidas": list(partidas)}


@pytest.mark.parametrize(
    ("agora", "esperado"),
    [
        ("2027-04-11T18:49:00", False),
        ("2027-04-11T18:50:00", True),
        ("2027-04-11T21:00:00", True),
        ("2027-04-12T03:00:00", True),
        ("2027-04-12T03:01:00", False),
    ],
)
def test_janela_vai_de_dez_minutos_antes_a_oito_horas_depois(agora, esperado):
    assert janela_jogos.jogo_na_janela(_partida(), _utc(agora)) is esperado


def test_janela_de_jogo_noturno_atravessa_a_meia_noite_utc():
    noturno = _partida("2027-04-12T00:30:00Z")

    assert janela_jogos.jogo_na_janela(noturno, _utc("2027-04-12T00:20:00"))
    assert janela_jogos.jogo_na_janela(noturno, _utc("2027-04-12T04:40:00"))
    assert not janela_jogos.jogo_na_janela(noturno, _utc("2027-04-11T14:10:00"))


def test_horario_indefinido_vale_o_dia_inteiro_de_brasilia():
    partida = _partida("2027-01-27T15:00:00Z", horario_definido=False)

    assert not janela_jogos.jogo_na_janela(partida, _utc("2027-01-27T02:00:00"))
    assert janela_jogos.jogo_na_janela(partida, _utc("2027-01-27T14:10:00"))
    assert janela_jogos.jogo_na_janela(partida, _utc("2027-01-28T04:40:00"))
    assert not janela_jogos.jogo_na_janela(partida, _utc("2027-01-28T14:10:00"))


@pytest.mark.parametrize("status", ["encerrada", "adiada", "cancelada"])
def test_jogo_com_desfecho_nao_abre_janela(status):
    assert not janela_jogos.jogo_na_janela(_partida(status=status), _utc("2027-04-11T20:00:00"))


@pytest.mark.parametrize("inicio", [None, "", "sem data"])
def test_jogo_sem_data_valida_nao_abre_janela(inicio):
    assert not janela_jogos.jogo_na_janela(_partida(inicio), _utc("2027-04-11T20:00:00"))


def test_execucao_manual_sempre_segue():
    dados = _dados(_partida(status="encerrada"), finalizado=True)

    assert janela_jogos.decidir_atualizacao(dados, "workflow_dispatch", "", _utc("2027-12-22T09:25:00"))[0] is True


@pytest.mark.parametrize(
    ("agora", "esperado"),
    [
        ("2027-01-26T09:25:00", False),
        ("2027-01-27T09:25:00", True),
        ("2027-07-10T09:25:00", True),
        ("2027-12-02T09:25:00", True),
        ("2027-12-03T09:25:00", True),
        ("2027-12-04T09:25:00", False),
    ],
)
def test_verificacao_diaria_so_existe_entre_a_primeira_e_a_ultima_rodada(agora, esperado):
    dados = _dados(
        _partida("2027-12-02T00:30:00Z"),
        _partida("2027-01-27T15:00:00Z", horario_definido=False),
        _partida("2027-06-16T22:00:00Z", status="encerrada"),
    )

    assert janela_jogos.decidir_atualizacao(dados, "schedule", CRON_DIARIO, _utc(agora))[0] is esperado


def test_execucao_de_janela_depende_de_jogo_em_aberto():
    dados = _dados(_partida(status="encerrada"), _partida("2027-04-18T19:00:00Z"))

    assert janela_jogos.decidir_atualizacao(dados, "schedule", CRON_DE_JOGO, _utc("2027-04-11T20:10:00"))[0] is False
    assert janela_jogos.decidir_atualizacao(dados, "schedule", CRON_DE_JOGO, _utc("2027-04-18T20:10:00"))[0] is True


@pytest.mark.parametrize("dados", [None, [], {}, {"partidas": "invalidas"}, {"partidas": []}])
def test_snapshot_ilegivel_libera_a_atualizacao(dados):
    decisao, motivo = janela_jogos.decidir_atualizacao(dados, "schedule", CRON_DE_JOGO, _utc("2027-04-11T20:10:00"))

    assert decisao is True
    assert motivo


@pytest.mark.parametrize("conteudo", [None, "{invalido"])
def test_main_escreve_saida_mesmo_com_arquivo_ausente_ou_corrompido(monkeypatch, tmp_path, conteudo):
    arquivo = tmp_path / "brasileirao.json"
    if conteudo is not None:
        arquivo.write_text(conteudo, encoding="utf-8")
    saida = tmp_path / "saida.txt"
    monkeypatch.setenv("DATA_PATH", str(arquivo))
    monkeypatch.setenv("GITHUB_OUTPUT", str(saida))
    monkeypatch.setenv("EVENTO", "schedule")
    monkeypatch.setenv("CRON", CRON_DE_JOGO)

    janela_jogos.main()

    assert saida.read_text(encoding="utf-8") == "atualizar=true\n"


def test_main_dispensa_execucao_sem_jogo(monkeypatch, tmp_path):
    arquivo = tmp_path / "brasileirao.json"
    arquivo.write_text(json.dumps(_dados(_partida(status="encerrada"))), encoding="utf-8")
    saida = tmp_path / "saida.txt"
    monkeypatch.setenv("DATA_PATH", str(arquivo))
    monkeypatch.setenv("GITHUB_OUTPUT", str(saida))
    monkeypatch.setenv("EVENTO", "schedule")
    monkeypatch.setenv("CRON", CRON_DE_JOGO)

    janela_jogos.main()

    assert saida.read_text(encoding="utf-8") == "atualizar=false\n"


def test_prazo_de_resultado_usa_o_jogo_pendente_mais_antigo():
    dados = _dados(
        _partida("2027-04-04T19:00:00Z", status="encerrada"),
        _partida("2027-04-05T19:00:00Z", status="adiada"),
        _partida("2027-04-06T19:00:00Z", status="suspensa"),
        _partida("2027-04-18T19:00:00Z"),
        _partida("2027-04-11T19:00:00Z", status="em_andamento"),
    )

    assert janela_jogos.prazo_resultado_pendente(dados) == _utc("2027-04-11T23:00:00")


def test_prazo_com_horario_indefinido_espera_o_fim_do_dia():
    dados = _dados(_partida("2027-01-27T15:00:00Z", horario_definido=False))

    prazo = janela_jogos.prazo_resultado_pendente(dados)

    assert prazo == _utc("2027-01-28T03:00:00") + timedelta(hours=4)


def test_campeonato_encerrado_ou_sem_agenda_nao_tem_prazo():
    assert janela_jogos.prazo_resultado_pendente(_dados(_partida(), finalizado=True)) is None
    assert janela_jogos.prazo_resultado_pendente(_dados()) is None
    assert janela_jogos.prazo_resultado_pendente({}) is None
