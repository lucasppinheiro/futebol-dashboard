import json
from datetime import datetime

import pytest

import atualizar_dados
from api_client import TemporadaIndisponivelError
from clubes import ClubeDesconhecidoError
from tests.fabrica import CLUBES_2027, fabricar_temporada, gravar_site


@pytest.fixture(autouse=True)
def desativar_agenda_remota_por_padrao(monkeypatch):
    monkeypatch.delenv("FOOTBALL_DATA_TOKEN", raising=False)
    monkeypatch.setattr(atualizar_dados, "buscar_rodada_atual_cbf", lambda _: None, raising=False)
    monkeypatch.setattr(
        atualizar_dados,
        "buscar_classificacao_ge",
        lambda _: (_ for _ in ()).throw(ConnectionError("validacao externa desativada no teste")),
    )
    monkeypatch.setattr(
        atualizar_dados,
        "buscar_partidas_ge",
        lambda _: (_ for _ in ()).throw(ConnectionError("agenda ge desativada no teste")),
    )


def test_atualizar_substitui_arquivo_atomicamente(monkeypatch, tmp_path):
    output = tmp_path / "brasileirao.json"
    output.write_text('{"original": true}', encoding="utf-8")
    classificacao = [
        {
            "posicao": 1,
            "time": "Palmeiras",
            "sigla": "PAL",
            "estado": "SP",
            "cor": "#006437",
            "escudo": "",
            "jogos": 1,
            "vitorias": 1,
            "empates": 0,
            "derrotas": 0,
            "gols_pro": 1,
            "gols_contra": 0,
            "saldo": 1,
            "pontos": 3,
            "aproveitamento": 100.0,
        }
    ]
    artilharia = [{"jogador": "Jogador", "time": "Palmeiras", "sigla": "PAL", "posicao": "Atacante", "gols": 1}]

    monkeypatch.setattr(atualizar_dados, "OUTPUT_FILE", str(output))
    monkeypatch.setattr(atualizar_dados, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_cbf", lambda _: classificacao)
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia_cbf", lambda _: artilharia)

    atualizar_dados.atualizar("2026")

    dados = json.loads(output.read_text(encoding="utf-8"))
    assert dados["info"]["temporada"] == "2026"
    assert datetime.fromisoformat(dados["dados_atualizados_em"]).tzinfo is not None
    assert dados["fonte"] == "CBF"
    assert datetime.fromisoformat(dados["dados_verificados_em"]).tzinfo is not None
    assert list(tmp_path.glob("*.tmp")) == []


def test_atualizar_escreve_no_destino_informado(monkeypatch, tmp_path):
    destino = tmp_path / "custom" / "brasileirao.json"
    classificacao = [
        {
            "posicao": 1,
            "time": "Palmeiras",
            "sigla": "PAL",
            "estado": "SP",
            "cor": "#006437",
            "escudo": "",
            "jogos": 1,
            "vitorias": 1,
            "empates": 0,
            "derrotas": 0,
            "gols_pro": 1,
            "gols_contra": 0,
            "saldo": 1,
            "pontos": 3,
            "aproveitamento": 100.0,
        }
    ]
    artilharia = [{"jogador": "Jogador", "time": "Palmeiras", "sigla": "PAL", "posicao": "Atacante", "gols": 1}]

    monkeypatch.setattr(atualizar_dados, "OUTPUT_FILE", str(tmp_path / "padrao.json"))
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_cbf", lambda _: classificacao)
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia_cbf", lambda _: artilharia)

    atualizar_dados.atualizar("2026", destino=destino)

    assert destino.exists()
    assert not (tmp_path / "padrao.json").exists()

    primeira_data = json.loads(destino.read_text(encoding="utf-8"))["dados_atualizados_em"]
    atualizar_dados.atualizar("2026", destino=destino)
    assert json.loads(destino.read_text(encoding="utf-8"))["dados_atualizados_em"] == primeira_data


def test_atualizar_preserva_timestamp_quando_dados_nao_mudam(monkeypatch, tmp_path):
    output = tmp_path / "brasileirao.json"
    classificacao = [
        {
            "posicao": 1,
            "time": "Palmeiras",
            "sigla": "PAL",
            "estado": "SP",
            "cor": "#006437",
            "escudo": "",
            "jogos": 1,
            "vitorias": 1,
            "empates": 0,
            "derrotas": 0,
            "gols_pro": 1,
            "gols_contra": 0,
            "saldo": 1,
            "pontos": 3,
            "aproveitamento": 100.0,
        }
    ]
    artilharia = [{"jogador": "Jogador", "time": "Palmeiras", "sigla": "PAL", "posicao": "Atacante", "gols": 1}]
    timestamp = "2026-08-10T02:35:34+00:00"
    dados_existentes = {
        "classificacao": classificacao,
        "artilharia": artilharia,
        "dados_atualizados_em": timestamp,
        "info": atualizar_dados.montar_info(classificacao, artilharia, "2026"),
    }
    output.write_text(json.dumps(dados_existentes), encoding="utf-8")

    monkeypatch.setattr(atualizar_dados, "OUTPUT_FILE", str(output))
    monkeypatch.setattr(atualizar_dados, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_cbf", lambda _: classificacao)
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia_cbf", lambda _: artilharia)

    atualizar_dados.atualizar("2026")

    dados = json.loads(output.read_text(encoding="utf-8"))
    assert dados["dados_atualizados_em"] == timestamp


def test_atualizar_usa_football_data_como_fallback(monkeypatch, tmp_path):
    output = tmp_path / "brasileirao.json"
    classificacao = [
        {
            "posicao": 1,
            "time": "Palmeiras",
            "sigla": "PAL",
            "estado": "SP",
            "cor": "#006437",
            "escudo": "",
            "jogos": 1,
            "vitorias": 1,
            "empates": 0,
            "derrotas": 0,
            "gols_pro": 1,
            "gols_contra": 0,
            "saldo": 1,
            "pontos": 3,
            "aproveitamento": 100.0,
        }
    ]
    artilharia = [{"jogador": "Jogador", "time": "Palmeiras", "sigla": "PAL", "posicao": "Atacante", "gols": 1}]

    monkeypatch.setattr(atualizar_dados, "OUTPUT_FILE", str(output))
    monkeypatch.setattr(atualizar_dados, "DATA_DIR", str(tmp_path))

    def falhar_busca_cbf(_temporada):
        raise RuntimeError("cbf fora")

    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_cbf", falhar_busca_cbf)
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia_cbf", lambda _: [])
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao", lambda _: classificacao)
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia", lambda _: artilharia)

    atualizar_dados.atualizar("2026")

    dados = json.loads(output.read_text(encoding="utf-8"))
    assert dados["classificacao"][0]["sigla"] == "PAL"


def test_buscar_dados_prefere_validacao_ge_quando_tem_mais_jogos(monkeypatch):
    cbf = [{"sigla": "FLA", "jogos": 26}, {"sigla": "PAL", "jogos": 27}]
    ge = [{"sigla": "FLA", "jogos": 27}, {"sigla": "PAL", "jogos": 27}]
    artilharia = [{"jogador": "Pedro", "gols": 15}]
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_cbf", lambda _: cbf)
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_ge", lambda _: ge)
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia_cbf", lambda _: artilharia)

    classificacao, goleadores, fonte_classificacao, fonte_artilharia = atualizar_dados._buscar_dados("2026")

    assert classificacao == ge
    assert goleadores == artilharia
    assert fonte_classificacao == "ge"
    assert fonte_artilharia == "CBF"


def test_buscar_dados_mantem_cbf_quando_validacao_ge_nao_e_mais_recente(monkeypatch):
    cbf = [{"sigla": "FLA", "jogos": 27}, {"sigla": "PAL", "jogos": 27}]
    ge = [{"sigla": "FLA", "jogos": 26}, {"sigla": "PAL", "jogos": 27}]
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_cbf", lambda _: cbf)
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_ge", lambda _: ge)
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia_cbf", lambda _: [])

    classificacao, _, fonte_classificacao, _ = atualizar_dados._buscar_dados("2026")

    assert classificacao == cbf
    assert fonte_classificacao == "CBF"


def test_escrita_atomica_preserva_original_se_replace_falhar(monkeypatch, tmp_path):
    output = tmp_path / "brasileirao.json"
    output.write_text('{"original": true}', encoding="utf-8")
    monkeypatch.setattr(atualizar_dados.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("falha")))

    with pytest.raises(OSError, match="falha"):
        atualizar_dados._escrever_json_atomico(output, {"novo": True})

    assert json.loads(output.read_text(encoding="utf-8")) == {"original": True}


def test_atualizar_enriquece_snapshot_e_prioriza_rodada_cbf(monkeypatch, tmp_path):
    output = tmp_path / "brasileirao.json"
    classificacao = [
        {
            "posicao": 1,
            "time": "Palmeiras",
            "sigla": "PAL",
            "estado": "SP",
            "cor": "#006437",
            "escudo": "",
            "jogos": 1,
            "vitorias": 1,
            "empates": 0,
            "derrotas": 0,
            "gols_pro": 1,
            "gols_contra": 0,
            "saldo": 1,
            "pontos": 3,
            "aproveitamento": 100.0,
        },
        {
            "posicao": 2,
            "time": "Flamengo",
            "sigla": "FLA",
            "estado": "RJ",
            "cor": "#E11D1D",
            "escudo": "",
            "jogos": 1,
            "vitorias": 0,
            "empates": 0,
            "derrotas": 1,
            "gols_pro": 0,
            "gols_contra": 1,
            "saldo": -1,
            "pontos": 0,
            "aproveitamento": 0.0,
        },
    ]
    artilharia = [{"jogador": "Jogador", "time": "Palmeiras", "sigla": "PAL", "posicao": "Atacante", "gols": 1}]
    partidas = [
        {
            "id": 77,
            "rodada": 1,
            "inicio_em": "2026-04-25T20:00:00Z",
            "status": "encerrada",
            "mandante": "PAL",
            "visitante": "FLA",
            "placar": {"mandante": 1, "visitante": 0},
        }
    ]
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token")
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_cbf", lambda _: classificacao)
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia_cbf", lambda _: artilharia)
    monkeypatch.setattr(atualizar_dados, "buscar_rodada_atual_cbf", lambda _: 1)
    monkeypatch.setattr(atualizar_dados, "buscar_rodada_atual_football_data", lambda _: 2, raising=False)
    monkeypatch.setattr(atualizar_dados, "buscar_partidas", lambda _: partidas, raising=False)

    atualizar_dados.atualizar("2026", destino=output)

    dados = json.loads(output.read_text(encoding="utf-8"))
    assert dados["partidas"] == partidas
    assert dados["info"]["rodada_atual"] == 1
    assert dados["info"]["rodada_confirmada"] is True
    assert dados["fontes"] == {
        "classificacao": "CBF",
        "artilharia": "CBF",
        "partidas": "football-data.org",
    }
    assert dados["agenda_desatualizada"] is False
    assert datetime.fromisoformat(dados["agenda_atualizada_em"]).tzinfo is not None


def test_atualizar_preserva_agenda_anterior_quando_enriquecimento_falha(monkeypatch, tmp_path):
    output = tmp_path / "brasileirao.json"
    classificacao = [
        {
            "posicao": 1,
            "time": "Palmeiras",
            "sigla": "PAL",
            "estado": "SP",
            "cor": "#006437",
            "escudo": "",
            "jogos": 1,
            "vitorias": 1,
            "empates": 0,
            "derrotas": 0,
            "gols_pro": 1,
            "gols_contra": 0,
            "saldo": 1,
            "pontos": 3,
            "aproveitamento": 100.0,
        }
    ]
    artilharia = [{"jogador": "Jogador", "time": "Palmeiras", "sigla": "PAL", "posicao": "Atacante", "gols": 1}]
    partida_anterior = {
        "id": 77,
        "rodada": 1,
        "inicio_em": "2026-04-25T20:00:00Z",
        "status": "agendada",
        "mandante": "PAL",
        "visitante": "PAL",
        "placar": {"mandante": None, "visitante": None},
    }
    existentes = {
        "classificacao": classificacao,
        "artilharia": [{**artilharia[0], "jogador": "Artilheiro anterior"}],
        "partidas": [partida_anterior],
        "agenda_atualizada_em": "2026-09-10T10:00:00+00:00",
        "fontes": {"classificacao": "CBF", "artilharia": "CBF", "partidas": "football-data.org"},
        "info": atualizar_dados.montar_info(classificacao, artilharia, "2026", rodada_atual=1),
    }
    output.write_text(json.dumps(existentes), encoding="utf-8")
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_cbf", lambda _: classificacao)
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia_cbf", lambda _: artilharia)

    atualizar_dados.atualizar("2026", destino=output)

    dados = json.loads(output.read_text(encoding="utf-8"))
    assert dados["partidas"] == [partida_anterior]
    assert dados["agenda_atualizada_em"] == "2026-09-10T10:00:00+00:00"
    assert dados["agenda_desatualizada"] is True
    assert dados["fontes"]["partidas"] == "football-data.org"


def test_enriquecimento_descarta_agenda_com_clube_fora_da_classificacao(monkeypatch):
    agenda_salva = [
        {
            "id": 10,
            "rodada": 1,
            "inicio_em": "2026-04-25T20:00:00Z",
            "status": "agendada",
            "mandante": "PAL",
            "visitante": "FLA",
            "placar": {"mandante": None, "visitante": None},
        }
    ]
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token")
    monkeypatch.setattr(
        atualizar_dados,
        "buscar_partidas",
        lambda _: [{**agenda_salva[0], "visitante": "XYZ"}],
    )

    partidas, rodada, atualizado_em, desatualizada, _ = atualizar_dados._enriquecer_agenda(
        "2026",
        {"partidas": agenda_salva, "agenda_atualizada_em": "2026-09-10T10:00:00+00:00"},
        {"PAL", "FLA"},
    )

    assert partidas == agenda_salva
    assert rodada is None
    assert atualizado_em == "2026-09-10T10:00:00+00:00"
    assert desatualizada is True


def test_enriquecimento_preserva_agenda_se_football_data_estiver_indisponivel(monkeypatch):
    agenda_salva = [
        {
            "id": 10,
            "rodada": 1,
            "inicio_em": "2026-04-25T20:00:00Z",
            "status": "agendada",
            "mandante": "PAL",
            "visitante": "FLA",
            "placar": {"mandante": None, "visitante": None},
        }
    ]
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token")
    monkeypatch.setattr(
        atualizar_dados,
        "buscar_partidas",
        lambda _: (_ for _ in ()).throw(ConnectionError("servico indisponivel")),
    )

    partidas, rodada, atualizado_em, desatualizada, _ = atualizar_dados._enriquecer_agenda(
        "2026",
        {"partidas": agenda_salva, "agenda_atualizada_em": "2026-09-10T10:00:00+00:00"},
        {"PAL", "FLA"},
    )

    assert partidas == agenda_salva
    assert rodada is None
    assert atualizado_em == "2026-09-10T10:00:00+00:00"
    assert desatualizada is True


def test_enriquecimento_sem_token_usa_agenda_publica_do_ge(monkeypatch):
    partidas = [
        {
            "id": 10,
            "rodada": 27,
            "inicio_em": "2026-09-13T20:30:00Z",
            "status": "encerrada",
            "mandante": "FLA",
            "visitante": "COR",
            "placar": {"mandante": 2, "visitante": 1},
        }
    ]
    monkeypatch.delenv("FOOTBALL_DATA_TOKEN", raising=False)
    monkeypatch.setattr(atualizar_dados, "buscar_partidas_ge", lambda _: partidas)

    resultado, rodada, atualizado_em, desatualizada, fonte = atualizar_dados._enriquecer_agenda(
        "2026", {}, {"FLA", "COR"}
    )

    assert resultado == partidas
    assert rodada == 27
    assert atualizado_em
    assert desatualizada is False
    assert fonte == "ge"


@pytest.mark.parametrize("regressao", ["vazia", "truncada", "sem_placar_confirmado"])
def test_enriquecimento_preserva_agenda_em_caso_de_regressao(monkeypatch, regressao):
    jogo = {"id": 1, "rodada": 1, "mandante": "PAL", "visitante": "FLA", "status": "encerrada"}
    agenda = [jogo, {**jogo, "id": 2, "rodada": 20, "mandante": "FLA", "visitante": "PAL"}]
    respostas = {
        "vazia": [],
        "truncada": agenda[:1],
        "sem_placar_confirmado": [{**jogo, "status": "agendada"}, agenda[1]],
    }
    snapshot = {"partidas": agenda, "agenda_atualizada_em": "2026-05-01T20:00:00Z"}
    monkeypatch.setattr(atualizar_dados, "buscar_partidas_ge", lambda _: respostas[regressao])

    resultado = atualizar_dados._enriquecer_agenda("2026", snapshot, {"PAL", "FLA"})

    assert resultado == (agenda, None, snapshot["agenda_atualizada_em"], True, None)


def test_enriquecimento_tenta_ge_quando_football_data_regride(monkeypatch):
    jogo = {"id": 1, "rodada": 1, "mandante": "PAL", "visitante": "FLA", "status": "encerrada"}
    agenda_ge = [{**jogo, "id": 100}]
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token")
    monkeypatch.setattr(atualizar_dados, "buscar_partidas", lambda _: [])
    monkeypatch.setattr(atualizar_dados, "buscar_partidas_ge", lambda _: agenda_ge)

    partidas, _, _, desatualizada, fonte = atualizar_dados._enriquecer_agenda(
        "2026", {"partidas": [jogo]}, {"PAL", "FLA"}
    )

    assert partidas == [{**agenda_ge[0], "id": jogo["id"]}]
    assert not desatualizada
    assert fonte == "ge"


def _clube(posicao, nome, sigla, vitorias, derrotas, gols_pro, gols_contra):
    jogos = vitorias + derrotas
    return {
        "posicao": posicao,
        "time": nome,
        "sigla": sigla,
        "estado": "SP",
        "cor": "#006437",
        "escudo": "",
        "jogos": jogos,
        "vitorias": vitorias,
        "empates": 0,
        "derrotas": derrotas,
        "gols_pro": gols_pro,
        "gols_contra": gols_contra,
        "saldo": gols_pro - gols_contra,
        "pontos": vitorias * 3,
        "aproveitamento": round(vitorias / jogos * 100, 1),
    }


def _goleador(nome, gols=1):
    return {"jogador": nome, "time": "Palmeiras", "sigla": "PAL", "posicao": "Atacante", "gols": gols}


@pytest.fixture
def fontes(monkeypatch, tmp_path):
    """Fontes controladas: cada teste altera somente o que lhe interessa."""
    estado = {
        "classificacao": [_clube(1, "Palmeiras", "PAL", 1, 0, 2, 0), _clube(2, "Flamengo", "FLA", 0, 1, 0, 2)],
        "artilharia": [_goleador("Ana"), _goleador("Bia")],
        "partidas": [
            {
                "id": 77,
                "rodada": 1,
                "inicio_em": "2026-04-25T20:00:00Z",
                "status": "encerrada",
                "mandante": "PAL",
                "visitante": "FLA",
                "placar": {"mandante": 2, "visitante": 0},
            }
        ],
        "temporadas": [],
        "destino": tmp_path / "brasileirao.json",
    }

    def responder(chave):
        def buscar(temporada):
            estado["temporadas"].append(temporada)
            valor = estado[chave]
            if isinstance(valor, Exception):
                raise valor
            return json.loads(json.dumps(valor))

        return buscar

    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_cbf", responder("classificacao"))
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia_cbf", responder("artilharia"))
    monkeypatch.setattr(atualizar_dados, "buscar_partidas_ge", responder("partidas"))
    return estado


def test_dados_iguais_nao_alteram_nenhum_byte_do_arquivo(fontes):
    destino = fontes["destino"]
    atualizar_dados.atualizar("2026", destino=destino)
    anterior = destino.read_bytes()

    atualizar_dados.atualizar("2026", destino=destino)

    assert destino.read_bytes() == anterior


def test_ordem_dos_artilheiros_empatados_nao_conta_como_mudanca(fontes):
    destino = fontes["destino"]
    atualizar_dados.atualizar("2026", destino=destino)
    anterior = destino.read_bytes()

    fontes["artilharia"].reverse()
    atualizar_dados.atualizar("2026", destino=destino)

    assert destino.read_bytes() == anterior
    assert json.loads(anterior)["info"]["artilheiro"] == "Ana"


def test_agenda_fora_do_ar_com_dados_iguais_nao_altera_o_arquivo(fontes):
    destino = fontes["destino"]
    atualizar_dados.atualizar("2026", destino=destino)
    anterior = destino.read_bytes()

    fontes["partidas"] = ConnectionError("ge fora")
    atualizar_dados.atualizar("2026", destino=destino)

    assert destino.read_bytes() == anterior


def test_agenda_recuperada_limpa_o_sinal_salvo(fontes):
    destino = fontes["destino"]
    atualizar_dados.atualizar("2026", destino=destino)
    salvo = json.loads(destino.read_text(encoding="utf-8"))
    salvo["agenda_desatualizada"] = True
    destino.write_text(json.dumps(salvo), encoding="utf-8")

    atualizar_dados.atualizar("2026", destino=destino)

    assert json.loads(destino.read_text(encoding="utf-8"))["agenda_desatualizada"] is False


def test_mudanca_real_regrava_o_arquivo(fontes):
    destino = fontes["destino"]
    atualizar_dados.atualizar("2026", destino=destino)
    anterior = json.loads(destino.read_text(encoding="utf-8"))

    fontes["artilharia"][1]["gols"] = 2
    atualizar_dados.atualizar("2026", destino=destino)

    dados = json.loads(destino.read_text(encoding="utf-8"))
    assert dados["info"]["artilheiro"] == "Bia"
    assert dados["dados_atualizados_em"] > anterior["dados_atualizados_em"]


def test_sem_temporada_informada_continua_a_do_arquivo_apos_a_virada_do_ano(fontes, monkeypatch):
    destino = fontes["destino"]
    atualizar_dados.atualizar("2026", destino=destino)
    fontes["temporadas"].clear()
    monkeypatch.setattr(atualizar_dados, "temporada_brasileirao_atual", lambda: "2027")

    atualizar_dados.atualizar(destino=destino)

    assert set(fontes["temporadas"]) == {"2026"}


def test_sem_arquivo_usa_a_temporada_do_calendario(fontes, monkeypatch):
    monkeypatch.setattr(atualizar_dados, "temporada_brasileirao_atual", lambda: "2027")

    atualizar_dados.atualizar(destino=fontes["destino"])

    assert set(fontes["temporadas"]) == {"2027"}


@pytest.fixture
def virada(monkeypatch, tmp_path):
    """2026 encerrada no arquivo ativo e o calendario de 2027 publicado somente pelo ge."""
    calendario = fabricar_temporada("2027", rodadas=0, horario_definido=False)["partidas"]
    estado = {
        "destino": gravar_site(tmp_path, fabricar_temporada("2026")),
        "arquivo": tmp_path / "arquivo" / "2026.json",
        "calendario": calendario,
    }

    def buscar_partidas_ge(temporada):
        if temporada != "2027":
            return fabricar_temporada("2026")["partidas"]
        if isinstance(estado["calendario"], Exception):
            raise estado["calendario"]
        return json.loads(json.dumps(estado["calendario"]))

    def fonte_da_tabela(bloco):
        def buscar(temporada):
            if temporada != "2026":
                raise ValueError("pagina sem tabela")
            return fabricar_temporada("2026")[bloco]

        return buscar

    monkeypatch.setattr(atualizar_dados, "buscar_partidas_ge", buscar_partidas_ge)
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_cbf", fonte_da_tabela("classificacao"))
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia_cbf", fonte_da_tabela("artilharia"))
    return estado


def _ler(caminho):
    return json.loads(caminho.read_text(encoding="utf-8"))


def test_virada_arquiva_a_encerrada_e_ativa_o_novo_calendario(virada):
    antes = _ler(virada["destino"])

    atualizar_dados.atualizar(destino=virada["destino"], procurar_proxima=True)

    nova, arquivada = _ler(virada["destino"]), _ler(virada["arquivo"])
    assert arquivada == antes
    assert nova["info"]["temporada"] == "2027"
    assert nova["info"]["rodada_atual"] == 1
    assert (nova["info"]["lider"], nova["info"]["artilheiro"]) == (None, None)
    assert {clube["sigla"] for clube in nova["classificacao"]} == set(CLUBES_2027)
    assert len(nova["partidas"]) == 380
    assert nova["artilharia"] == []


def test_pre_temporada_sem_novidade_nao_regrava_o_arquivo(virada):
    atualizar_dados.atualizar(destino=virada["destino"], procurar_proxima=True)
    anterior = virada["destino"].read_bytes()

    atualizar_dados.atualizar(destino=virada["destino"], procurar_proxima=True)

    assert virada["destino"].read_bytes() == anterior


def test_pre_temporada_recebe_horario_confirmado_e_nao_volta_atras(virada):
    atualizar_dados.atualizar(destino=virada["destino"], procurar_proxima=True)
    jogo = virada["calendario"][0]
    data_base = dict(jogo)
    jogo.pop("horario_definido")
    jogo["inicio_em"] = "2027-01-28T23:30:00Z"

    atualizar_dados.atualizar(destino=virada["destino"])
    assert _ler(virada["destino"])["partidas"][-1]["rodada"] == 38
    salvo = next(p for p in _ler(virada["destino"])["partidas"] if p["id"] == jogo["id"])
    assert (salvo["inicio_em"], "horario_definido" in salvo) == ("2027-01-28T23:30:00Z", False)

    virada["calendario"][0] = data_base
    atualizar_dados.atualizar(destino=virada["destino"])
    salvo = next(p for p in _ler(virada["destino"])["partidas"] if p["id"] == jogo["id"])
    assert (salvo["inicio_em"], "horario_definido" in salvo) == ("2027-01-28T23:30:00Z", False)


def test_calendario_ainda_nao_publicado_mantem_a_temporada_encerrada(virada):
    virada["calendario"] = TemporadaIndisponivelError("ge ainda mostra 2026")
    anterior = virada["destino"].read_bytes()

    atualizar_dados.atualizar(destino=virada["destino"], procurar_proxima=True)

    assert _ler(virada["destino"])["info"]["temporada"] == "2026"
    assert _ler(virada["destino"])["classificacao"] == json.loads(anterior)["classificacao"]
    assert not virada["arquivo"].exists()


def test_execucao_agendada_nao_procura_a_proxima_temporada(virada):
    atualizar_dados.atualizar(destino=virada["destino"])

    assert _ler(virada["destino"])["info"]["temporada"] == "2026"
    assert not virada["arquivo"].exists()


def _sem_um_jogo(calendario):
    return calendario[:-1]


def _confronto_repetido(calendario):
    return [*calendario[:-1], {**calendario[0], "id": 9999, "rodada": 38}]


def _rodada_desigual(calendario):
    return [{**calendario[0], "rodada": 2}, *calendario[1:]]


@pytest.mark.parametrize("estragar", [_sem_um_jogo, _confronto_repetido, _rodada_desigual])
def test_calendario_incompleto_nao_troca_a_temporada(virada, estragar):
    virada["calendario"] = estragar(virada["calendario"])
    anterior = virada["destino"].read_bytes()

    with pytest.raises(ValueError, match="Calendario incompleto"):
        atualizar_dados.atualizar(destino=virada["destino"], procurar_proxima=True)

    assert virada["destino"].read_bytes() == anterior
    assert not virada["arquivo"].exists()


def test_clube_fora_do_cadastro_nao_troca_a_temporada(virada):
    virada["calendario"] = ClubeDesconhecidoError("Clube fora do cadastro: 'Operário'")
    anterior = virada["destino"].read_bytes()

    with pytest.raises(ClubeDesconhecidoError):
        atualizar_dados.atualizar(destino=virada["destino"], procurar_proxima=True)

    assert virada["destino"].read_bytes() == anterior


@pytest.mark.parametrize("ja_havia_arquivo", [False, True])
def test_falha_ao_gravar_a_nova_temporada_desfaz_o_arquivo(virada, monkeypatch, ja_havia_arquivo):
    if ja_havia_arquivo:
        virada["arquivo"].parent.mkdir()
        virada["arquivo"].write_text("versao anterior", encoding="utf-8")
    anterior = virada["destino"].read_bytes()
    escrever = atualizar_dados._escrever_json_atomico

    def falhar_no_ativo(destino, dados):
        if destino == virada["destino"]:
            raise OSError("disco cheio")
        escrever(destino, dados)

    monkeypatch.setattr(atualizar_dados, "_escrever_json_atomico", falhar_no_ativo)

    with pytest.raises(OSError, match="disco cheio"):
        atualizar_dados.atualizar(destino=virada["destino"], procurar_proxima=True)

    assert virada["destino"].read_bytes() == anterior
    assert virada["arquivo"].exists() is ja_havia_arquivo
    if ja_havia_arquivo:
        assert virada["arquivo"].read_text(encoding="utf-8") == "versao anterior"


@pytest.mark.parametrize("pedida", ["2025", "2028"])
def test_temporada_que_nao_sucede_a_ativa_e_recusada(virada, pedida):
    with pytest.raises(ValueError, match="recusada"):
        atualizar_dados.atualizar(pedida, destino=virada["destino"])


def test_temporada_em_curso_nao_pode_ser_trocada(virada, tmp_path):
    destino = gravar_site(tmp_path / "em-curso", fabricar_temporada("2026", rodadas=37))
    anterior = destino.read_bytes()

    with pytest.raises(ValueError, match="ainda nao terminou"):
        atualizar_dados.atualizar("2027", destino=destino)

    assert destino.read_bytes() == anterior


def test_primeiro_resultado_tira_o_painel_da_pre_temporada(virada, monkeypatch):
    atualizar_dados.atualizar(destino=virada["destino"], procurar_proxima=True)
    inicio = fabricar_temporada("2027", rodadas=0, parciais=1)
    virada["calendario"] = inicio["partidas"]
    monkeypatch.setattr(atualizar_dados, "buscar_classificacao_cbf", lambda _: inicio["classificacao"])
    monkeypatch.setattr(atualizar_dados, "buscar_artilharia_cbf", lambda _: [])

    atualizar_dados.atualizar(destino=virada["destino"])

    dados = _ler(virada["destino"])
    assert dados["info"]["lider"] == inicio["classificacao"][0]["time"]
    assert "classificacao_por_rodada" not in dados


def test_jogo_iniciado_sem_tabela_publicada_mantem_o_arquivo(virada):
    atualizar_dados.atualizar(destino=virada["destino"], procurar_proxima=True)
    anterior = virada["destino"].read_bytes()
    virada["calendario"][0].update(status="em_andamento", placar={"mandante": 0, "visitante": 0})

    with pytest.raises(ValueError, match="nenhuma fonte publicou"):
        atualizar_dados.atualizar(destino=virada["destino"])

    assert virada["destino"].read_bytes() == anterior
