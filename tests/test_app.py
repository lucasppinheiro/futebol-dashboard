import json
import os
import re
import threading
from datetime import datetime, timezone

import pytest

import app as app_module
from app import app as flask_app
from tests.fabrica import fabricar_temporada, gravar_site, site_no_estado


@pytest.fixture(scope="session")
def sites(tmp_path_factory):
    """Um site gravado para cada estado da temporada ativa, com 2026 no arquivo."""
    return {
        estado: str(gravar_site(tmp_path_factory.mktemp(estado), *site_no_estado(estado)))
        for estado in ("pre", "andamento", "encerrada")
    }


@pytest.fixture(autouse=True)
def _limpar_cache(monkeypatch, sites):
    monkeypatch.setattr(app_module, "DATA_PATH", sites["andamento"])
    for thread in list(getattr(app_module, "_refresh_threads", ())):
        thread.join(timeout=5)
    app_module._dados_cache = None
    app_module._ultimo_refresh_automatico = 0.0
    if hasattr(app_module, "_dados_cache_chave"):
        app_module._dados_cache_chave = None
    if hasattr(app_module, "_refresh_em_andamento"):
        app_module._refresh_em_andamento = False
    yield
    for thread in list(getattr(app_module, "_refresh_threads", ())):
        thread.join(timeout=5)
    app_module._dados_cache = None
    app_module._ultimo_refresh_automatico = 0.0
    if hasattr(app_module, "_dados_cache_chave"):
        app_module._dados_cache_chave = None
    if hasattr(app_module, "_refresh_em_andamento"):
        app_module._refresh_em_andamento = False


@pytest.fixture
def client():
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as c:
        yield c


@pytest.fixture
def dados_json_validos():
    return fabricar_temporada("2026", rodadas=10)


class TestConfiguracao:
    def test_debug_desligado_por_padrao_mas_ativavel_explicitamente(self, monkeypatch):
        monkeypatch.delenv("FLASK_DEBUG", raising=False)
        assert app_module._flask_debug_habilitado() is False

        monkeypatch.setenv("FLASK_DEBUG", "1")
        assert app_module._flask_debug_habilitado() is True

    def test_status_de_desatualizacao_exige_sinal_explicito(self, monkeypatch):
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "6")
        dados = {
            "dados_atualizados_em": "2026-09-01T00:00:00+00:00",
            "dados_verificados_em": "2026-09-10T12:00:00+00:00",
        }

        assert app_module.dados_dashboard_desatualizados(dados, agora=1789041600) is False
        assert app_module.dados_dashboard_desatualizados({"dados_desatualizados": True}) is True

    def test_refresh_automatico_continua_usando_idade_do_snapshot(self, monkeypatch):
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "6")
        dados = {"dados_atualizados_em": "2026-09-01T00:00:00+00:00"}

        assert app_module.dados_dashboard_refresh_necessario(dados, agora=1789041600) is True

    def test_public_url_respeita_origem_e_base_path(self, monkeypatch):
        monkeypatch.setenv("SITE_ORIGIN", "https://dashboard.example/")
        monkeypatch.setitem(app_module.app.config, "SITE_BASE_PATH", "/futebol-dashboard")

        assert app_module.public_url("time/PAL/") == "https://dashboard.example/futebol-dashboard/time/PAL/"
        assert app_module.public_url() == "https://dashboard.example/futebol-dashboard/"

    def test_public_url_preserva_url_absoluta(self, monkeypatch):
        monkeypatch.setenv("SITE_ORIGIN", "https://dashboard.example")
        assert app_module.public_url("https://cdn.example/arquivo.png") == "https://cdn.example/arquivo.png"


class TestAPIClassificacao:
    def test_retorna_json_lista(self, client):
        resp = client.get("/api/classificacao")
        assert resp.status_code == 200
        assert resp.content_type == "application/json"
        data = resp.get_json()
        assert isinstance(data, list)
        assert len(data) == 20

    def test_campos_minimos(self, client):
        resp = client.get("/api/classificacao")
        time = resp.get_json()[0]
        campos = {"posicao", "time", "sigla", "pontos", "jogos", "vitorias", "empates", "derrotas"}
        assert campos.issubset(time.keys())


class TestAPIArtilharia:
    def test_retorna_json_lista(self, client):
        resp = client.get("/api/artilharia")
        assert resp.status_code == 200
        gols = [jogador["gols"] for jogador in resp.get_json()]
        assert gols
        assert gols == sorted(gols, reverse=True)

    def test_campos_minimos(self, client):
        resp = client.get("/api/artilharia")
        jogador = resp.get_json()[0]
        campos = {"jogador", "time", "sigla", "gols"}
        assert campos.issubset(jogador.keys())

    def test_normaliza_posicoes_em_ingles_ao_carregar_json(self, client, monkeypatch, tmp_path, dados_json_validos):
        dados_json_validos["artilharia"][0]["posicao"] = "Centre-Forward"
        dados_json_validos["artilharia"][1]["posicao"] = "Defensive Midfield"
        arquivo = tmp_path / "dados_mistos.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))

        resp = client.get("/api/artilharia")

        assert resp.status_code == 200
        data = resp.get_json()
        assert data[0]["posicao"] == "Centroavante"
        assert data[1]["posicao"] == "Volante"


class TestAPIPartidas:
    def test_retorna_lista_vazia_para_snapshot_legado(self, client, monkeypatch, tmp_path, dados_json_validos):
        dados_json_validos.pop("partidas", None)
        arquivo = tmp_path / "snapshot_legado.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))

        resp = client.get("/api/partidas")

        assert resp.status_code == 200
        assert resp.content_type == "application/json"
        assert resp.get_json() == []


class TestErros:
    def test_arquivo_ausente_api_retorna_json(self, client, monkeypatch, tmp_path):
        caminho_falso = str(tmp_path / "nao_existe.json")
        monkeypatch.setattr(app_module, "DATA_PATH", caminho_falso)
        resp = client.get("/api/classificacao")
        assert resp.status_code == 503
        data = resp.get_json()
        assert data["codigo"] == "DADOS_NAO_ENCONTRADOS"
        assert caminho_falso not in data["erro"]

    def test_arquivo_ausente_web_retorna_html(self, client, monkeypatch, tmp_path):
        caminho_falso = str(tmp_path / "nao_existe.json")
        monkeypatch.setattr(app_module, "DATA_PATH", caminho_falso)
        resp = client.get("/")
        assert resp.status_code == 503
        assert b"<h1>" in resp.data

    def test_json_invalido_api(self, client, monkeypatch, tmp_path):
        arquivo = tmp_path / "ruim.json"
        arquivo.write_text("{invalido", encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        resp = client.get("/api/classificacao")
        assert resp.status_code == 500
        data = resp.get_json()
        assert data["codigo"] == "JSON_INVALIDO"

    def test_json_com_raiz_invalida_api_retorna_erro_de_dados(self, client, monkeypatch, tmp_path):
        arquivo = tmp_path / "lista.json"
        arquivo.write_text("[]", encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))

        resp = client.get("/api/classificacao")

        assert resp.status_code == 500
        assert resp.get_json() == {"erro": "Arquivo de dados invalido", "codigo": "DADOS_INVALIDOS"}

    def test_dados_invalidos_api(self, client, monkeypatch, tmp_path):
        arquivo = tmp_path / "vazio.json"
        arquivo.write_text('{"classificacao":[],"artilharia":[],"info":{}}', encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        resp = client.get("/api/classificacao")
        assert resp.status_code == 500
        data = resp.get_json()
        assert data["codigo"] == "DADOS_INVALIDOS"
        assert "classificacao" not in data["erro"]

    def test_dados_invalidos_web_nao_expoe_detalhes(self, client, monkeypatch, tmp_path):
        arquivo = tmp_path / "vazio.json"
        arquivo.write_text('{"classificacao":[],"artilharia":[],"info":{}}', encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))

        resp = client.get("/")

        assert resp.status_code == 500
        assert "classificacao deve ser" not in resp.get_data(as_text=True)
        assert "O arquivo de dados nao atende ao formato esperado." in resp.get_data(as_text=True)

    def test_falha_inesperada_em_api_retorna_json(self, client, monkeypatch):
        monkeypatch.setattr(app_module, "carregar_dados", lambda: (_ for _ in ()).throw(RuntimeError("segredo")))
        app_module.app.config["TESTING"] = False
        try:
            resp = client.get("/api/classificacao")
        finally:
            app_module.app.config["TESTING"] = True

        assert resp.status_code == 500
        assert resp.content_type == "application/json"
        assert resp.get_json() == {"erro": "Erro interno do servidor", "codigo": "ERRO_INTERNO"}

    def test_metodo_invalido_em_api_preserva_405_e_allow(self, client):
        resp = client.post("/api/classificacao")

        assert resp.status_code == 405
        assert set(resp.headers["Allow"].split(", ")) == {"GET", "HEAD", "OPTIONS"}
        assert resp.get_json() == {"erro": "Metodo nao permitido", "codigo": "METODO_NAO_PERMITIDO"}


class TestCacheInvalidacao:
    def test_recarrega_quando_arquivo_muda(self, client, monkeypatch, tmp_path, dados_json_validos):
        arquivo = tmp_path / "dados.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))

        resp1 = client.get("/api/artilharia")
        assert resp1.status_code == 200

        dados_json_validos["artilharia"][0]["jogador"] = "Outro Nome"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")

        os.utime(str(arquivo), (arquivo.stat().st_mtime + 10, arquivo.stat().st_mtime + 10))

        resp2 = client.get("/api/artilharia")
        assert resp2.status_code == 200
        assert resp2.get_json()[0]["jogador"] == "Outro Nome"

    def test_refresh_automatico_responde_snapshot_antes_da_rede(
        self, client, monkeypatch, tmp_path, dados_json_validos
    ):
        arquivo = tmp_path / "dados.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token_teste")
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "1")
        monkeypatch.setenv("DATA_AUTO_REFRESH_COOLDOWN_MINUTES", "0")

        dados_atualizados = json.loads(json.dumps(dados_json_validos))
        dados_atualizados["artilharia"][0]["jogador"] = "Outro Nome"
        os.utime(str(arquivo), (1, 1))

        chamadas = []

        iniciou = threading.Event()
        liberar = threading.Event()

        def fake_atualizar(_temporada=None, **kwargs):
            chamadas.append(kwargs)
            iniciou.set()
            assert liberar.wait(timeout=5)
            arquivo.write_text(json.dumps(dados_atualizados, ensure_ascii=False), encoding="utf-8")
            os.utime(str(arquivo), None)

        import atualizar_dados as atu

        monkeypatch.setattr(atu, "atualizar", fake_atualizar)

        app_module.app.config["TESTING"] = False
        try:
            resp = client.get("/api/artilharia")
        finally:
            liberar.set()
            app_module.app.config["TESTING"] = True

        assert resp.status_code == 200
        assert resp.get_json()[0]["jogador"] != "Outro Nome"
        assert iniciou.wait(timeout=1)
        liberar.set()
        for thread in list(app_module._refresh_threads):
            thread.join(timeout=5)
        assert client.get("/api/artilharia").get_json()[0]["jogador"] == "Outro Nome"
        assert chamadas == [{"destino": str(arquivo)}]

    def test_refresh_automatico_single_flight_com_cooldown_zero(
        self, client, monkeypatch, tmp_path, dados_json_validos
    ):
        arquivo = tmp_path / "dados.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token_teste")
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "1")
        monkeypatch.setenv("DATA_AUTO_REFRESH_COOLDOWN_MINUTES", "0")
        os.utime(str(arquivo), (1, 1))

        iniciou = threading.Event()
        liberar = threading.Event()
        chamadas = []

        def fake_atualizar(_temporada=None, **kwargs):
            chamadas.append(kwargs)
            iniciou.set()
            assert liberar.wait(timeout=5)

        import atualizar_dados as atu

        monkeypatch.setattr(atu, "atualizar", fake_atualizar)
        respostas = [None, None]
        barreira = threading.Barrier(2)

        def fazer_requisicao(indice):
            barreira.wait(timeout=5)
            with flask_app.test_client() as cliente:
                respostas[indice] = cliente.get("/api/classificacao")

        requisicoes = [threading.Thread(target=fazer_requisicao, args=(indice,)) for indice in range(2)]
        app_module.app.config["TESTING"] = False
        try:
            for requisicao in requisicoes:
                requisicao.start()
            assert iniciou.wait(timeout=1)
            for requisicao in requisicoes:
                requisicao.join(timeout=5)
        finally:
            liberar.set()
            app_module.app.config["TESTING"] = True

        liberar.set()
        for thread in list(app_module._refresh_threads):
            thread.join(timeout=5)

        assert all(resposta is not None and resposta.status_code == 200 for resposta in respostas)
        assert len(chamadas) == 1

    def test_refresh_automatico_falha_respeita_cooldown(self, client, monkeypatch, tmp_path, dados_json_validos):
        arquivo = tmp_path / "dados.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token_teste")
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "1")
        monkeypatch.setenv("DATA_AUTO_REFRESH_COOLDOWN_MINUTES", "10")
        os.utime(str(arquivo), (1, 1))

        chamadas = []

        def falhar(_temporada=None, **_kwargs):
            chamadas.append(True)
            raise OSError("fonte indisponivel")

        import atualizar_dados as atu

        monkeypatch.setattr(atu, "atualizar", falhar)
        app_module.app.config["TESTING"] = False
        try:
            assert client.get("/api/classificacao").status_code == 200
            for thread in list(app_module._refresh_threads):
                thread.join(timeout=5)
            assert client.get("/api/classificacao").status_code == 200
        finally:
            app_module.app.config["TESTING"] = True

        assert len(chamadas) == 1

    def test_arquivo_ausente_agenda_refresh_e_responde_503_ate_recuperar(
        self, client, monkeypatch, tmp_path, dados_json_validos
    ):
        arquivo = tmp_path / "ausente.json"
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token_teste")
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "1")
        monkeypatch.setenv("DATA_AUTO_REFRESH_COOLDOWN_MINUTES", "0")

        iniciou = threading.Event()
        liberar = threading.Event()

        def fake_atualizar(_temporada=None, **kwargs):
            iniciou.set()
            assert liberar.wait(timeout=5)
            arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")

        import atualizar_dados as atu

        monkeypatch.setattr(atu, "atualizar", fake_atualizar)
        app_module.app.config["TESTING"] = False
        try:
            resposta = client.get("/api/classificacao")
        finally:
            liberar.set()
            app_module.app.config["TESTING"] = True

        assert resposta.status_code == 503
        assert iniciou.wait(timeout=1)
        liberar.set()
        for thread in list(app_module._refresh_threads):
            thread.join(timeout=5)
        assert client.get("/api/classificacao").status_code == 200

    def test_json_invalido_nao_usa_cache_valido_anterior(self, client, monkeypatch, tmp_path, dados_json_validos):
        arquivo = tmp_path / "dados.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "0")

        assert client.get("/api/classificacao").status_code == 200
        arquivo.write_text("{invalido", encoding="utf-8")
        os.utime(arquivo, (arquivo.stat().st_mtime + 10, arquivo.stat().st_mtime + 10))

        resposta = client.get("/api/classificacao")

        assert resposta.status_code == 500
        assert resposta.get_json()["codigo"] == "JSON_INVALIDO"

    def test_cache_considera_caminho_mesmo_com_mesmo_mtime(self, monkeypatch, tmp_path, dados_json_validos):
        arquivo_um = tmp_path / "um.json"
        arquivo_dois = tmp_path / "dois.json"
        dados_dois = json.loads(json.dumps(dados_json_validos))
        dados_dois["artilharia"][0]["jogador"] = "Outro Nome"
        arquivo_um.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        arquivo_dois.write_text(json.dumps(dados_dois, ensure_ascii=False), encoding="utf-8")
        timestamp_ns = 1234567890000000000
        os.utime(arquivo_um, ns=(timestamp_ns, timestamp_ns))
        os.utime(arquivo_dois, ns=(timestamp_ns, timestamp_ns))
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "0")

        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo_um))
        primeiro = app_module.carregar_dados()
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo_dois))
        segundo = app_module.carregar_dados()

        assert primeiro["artilharia"][0]["jogador"] != segundo["artilharia"][0]["jogador"]

    def test_refresh_captura_destino_e_temporada_antes_de_iniciar(
        self, client, monkeypatch, tmp_path, dados_json_validos
    ):
        arquivo_um = tmp_path / "um.json"
        arquivo_dois = tmp_path / "dois.json"
        arquivo_um.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        arquivo_dois.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo_um))
        monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token_teste")
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "1")
        monkeypatch.setenv("DATA_AUTO_REFRESH_COOLDOWN_MINUTES", "0")
        os.utime(arquivo_um, (1, 1))

        iniciou = threading.Event()
        liberar = threading.Event()
        chamadas = []

        def fake_atualizar(temporada=None, **kwargs):
            chamadas.append((temporada, kwargs))
            iniciou.set()
            assert liberar.wait(timeout=5)

        import atualizar_dados as atu

        monkeypatch.setattr(atu, "atualizar", fake_atualizar)
        monkeypatch.setattr(app_module, "temporada_brasileirao_atual", lambda _destino: "2026")
        app_module.app.config["TESTING"] = False
        try:
            assert client.get("/api/classificacao").status_code == 200
            assert iniciou.wait(timeout=1)
            monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo_dois))
        finally:
            liberar.set()
            app_module.app.config["TESTING"] = True

        liberar.set()
        for thread in list(app_module._refresh_threads):
            thread.join(timeout=5)

        assert chamadas == [("2026", {"destino": os.path.abspath(arquivo_um)})]

    def test_carregar_dados_pode_pular_refresh_automatico(self, monkeypatch, tmp_path, dados_json_validos):
        arquivo = tmp_path / "dados.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        monkeypatch.setattr(
            app_module,
            "_tentar_refresh_automatico",
            lambda: (_ for _ in ()).throw(RuntimeError("refresh")),
        )

        dados = app_module.carregar_dados(permitir_refresh=False)

        assert dados["info"]["temporada"] == "2026"


class TestAPIAtualizar:
    def test_sem_token_retorna_501(self, client, monkeypatch):
        monkeypatch.delenv("API_UPDATE_TOKEN", raising=False)
        resp = client.post("/api/atualizar", headers={"Authorization": "Bearer "})
        assert resp.status_code == 501
        data = resp.get_json()
        assert data.get("codigo") == "NAO_CONFIGURADO"

    def test_token_errado_retorna_403(self, client, monkeypatch):
        monkeypatch.setenv("API_UPDATE_TOKEN", "segredo")
        resp = client.post("/api/atualizar", headers={"Authorization": "Bearer token_errado"})
        assert resp.status_code == 403
        data = resp.get_json()
        assert data.get("codigo") == "NAO_AUTORIZADO"

    def test_com_token_retorna_200(self, client, monkeypatch, tmp_path, dados_json_validos):
        arquivo = tmp_path / "dados.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        monkeypatch.setenv("API_UPDATE_TOKEN", "segredo")

        chamadas = []

        def fake_atualizar(_temporada=None, **kwargs):
            chamadas.append(kwargs)

        import atualizar_dados as atu

        monkeypatch.setattr(atu, "atualizar", fake_atualizar)

        resp = client.post("/api/atualizar", headers={"Authorization": "Bearer segredo"})
        assert resp.status_code == 200
        data = resp.get_json()
        assert data.get("status") == "ok"
        assert chamadas == [{"destino": str(arquivo)}]

    def test_falha_de_atualizacao_nao_expoe_excecao(self, client, monkeypatch):
        monkeypatch.setenv("API_UPDATE_TOKEN", "segredo")

        def falhar(*_args, **_kwargs):
            raise OSError("caminho-secreto")

        import atualizar_dados as atu

        monkeypatch.setattr(atu, "atualizar", falhar)

        resp = client.post("/api/atualizar", headers={"Authorization": "Bearer segredo"})

        assert resp.status_code == 500
        assert resp.get_json() == {"erro": "Falha ao atualizar dados", "codigo": "ATUALIZACAO_FALHOU"}

    def test_manual_retorna_409_quando_refresh_automatico_esta_em_andamento(
        self, client, monkeypatch, tmp_path, dados_json_validos
    ):
        arquivo = tmp_path / "dados.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token_teste")
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "1")
        monkeypatch.setenv("DATA_AUTO_REFRESH_COOLDOWN_MINUTES", "0")
        monkeypatch.setenv("API_UPDATE_TOKEN", "segredo")
        os.utime(arquivo, (1, 1))

        iniciou = threading.Event()
        liberar = threading.Event()

        def fake_atualizar(_temporada=None, **_kwargs):
            iniciou.set()
            assert liberar.wait(timeout=5)

        import atualizar_dados as atu

        monkeypatch.setattr(atu, "atualizar", fake_atualizar)
        app_module.app.config["TESTING"] = False
        try:
            assert client.get("/api/classificacao").status_code == 200
            assert iniciou.wait(timeout=1)
            resposta = client.post("/api/atualizar", headers={"Authorization": "Bearer segredo"})
        finally:
            liberar.set()
            app_module.app.config["TESTING"] = True

        liberar.set()
        for thread in list(app_module._refresh_threads):
            thread.join(timeout=5)

        assert resposta.status_code == 409
        assert resposta.get_json()["codigo"] == "ATUALIZACAO_EM_ANDAMENTO"

    def test_falha_ao_iniciar_thread_libera_refresh(self, monkeypatch, tmp_path, dados_json_validos):
        arquivo = tmp_path / "dados.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token_teste")
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "1")
        monkeypatch.setenv("DATA_AUTO_REFRESH_COOLDOWN_MINUTES", "10")
        os.utime(arquivo, (1, 1))

        inicios = []

        class ThreadQueFalha:
            daemon = False

            def __init__(self, **_kwargs):
                pass

            def start(self):
                inicios.append(True)
                raise RuntimeError("start falhou")

        monkeypatch.setattr(app_module.threading, "Thread", ThreadQueFalha)
        app_module.app.config["TESTING"] = False
        try:
            app_module._tentar_refresh_automatico(os.path.abspath(arquivo), arquivo.stat().st_mtime_ns)
            app_module._tentar_refresh_automatico(os.path.abspath(arquivo), arquivo.stat().st_mtime_ns)
        finally:
            app_module.app.config["TESTING"] = True

        assert app_module._refresh_em_andamento is False
        assert len(inicios) == 1


class TestAPIHealth:
    def test_health_indica_refresh_automatico_da_cbf_sem_token(self, client, monkeypatch):
        monkeypatch.setenv("DATA_SOURCE", "cbf")
        monkeypatch.delenv("FOOTBALL_DATA_TOKEN", raising=False)
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "6")

        resp = client.get("/api/health")

        assert resp.status_code == 200
        data = resp.get_json()
        assert data["refresh_automatico"] is True
        assert "temporada_padrao" in data

    def test_health_exige_token_apenas_para_football_data(self, client, monkeypatch):
        monkeypatch.setenv("DATA_SOURCE", "football-data")
        monkeypatch.delenv("FOOTBALL_DATA_TOKEN", raising=False)
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "6")

        sem_token = client.get("/api/health").get_json()
        assert sem_token["refresh_automatico"] is False

        monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "token_teste")
        com_token = client.get("/api/health").get_json()
        assert com_token["refresh_automatico"] is True

    def test_health_expoe_fonte_e_frescor_do_snapshot(self, client, monkeypatch, tmp_path, dados_json_validos):
        dados_json_validos["fonte"] = "CBF"
        dados_json_validos["dados_atualizados_em"] = "2026-09-01T00:00:00+00:00"
        arquivo = tmp_path / "dados.json"
        arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(app_module, "DATA_PATH", str(arquivo))
        monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "6")

        resposta = client.get("/api/health")

        assert resposta.status_code == 200
        dados = resposta.get_json()
        assert dados["fonte"] == "CBF"
        assert dados["dados_desatualizados"] is False
        assert dados["dados_refresh_necessario"] is True


def test_refresh_bem_sucedido_sem_mudanca_nao_se_repete_antes_do_intervalo(monkeypatch, tmp_path, dados_json_validos):
    arquivo = tmp_path / "dados.json"
    arquivo.write_text(json.dumps(dados_json_validos, ensure_ascii=False), encoding="utf-8")
    os.utime(arquivo, (1, 1))
    monkeypatch.setenv("DATA_SOURCE", "cbf")
    monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "1")
    monkeypatch.setenv("DATA_AUTO_REFRESH_COOLDOWN_MINUTES", "0")
    chamadas = []

    import atualizar_dados as atu

    monkeypatch.setattr(atu, "atualizar", lambda _temporada=None, **_kwargs: chamadas.append(True))
    monkeypatch.setitem(app_module.app.config, "TESTING", False)

    for _ in range(2):
        app_module._tentar_refresh_automatico(str(arquivo), arquivo.stat().st_mtime_ns)
        for thread in list(app_module._refresh_threads):
            thread.join(timeout=5)

    assert len(chamadas) == 1


def _html(client, rota):
    resposta = client.get(rota)
    assert resposta.status_code == 200, rota
    return resposta.get_data(as_text=True)


def _texto(html):
    sem_scripts = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", sem_scripts))


class TestTemporadas:
    def test_pre_temporada_mostra_calendario_sem_dados_que_ainda_nao_existem(self, client, monkeypatch, sites):
        monkeypatch.setattr(app_module, "DATA_PATH", sites["pre"])

        html = _html(client, "/")
        texto = _texto(html)

        assert "O Brasileirão 2027 começa em" in texto
        assert "Fortaleza, Juventude, Novorizontino e Vila Nova chegam da Série B." in texto
        assert "Tabela de classificação" in texto
        assert "Dias e horários dos jogos ainda serão confirmados." in texto
        assert "16:00" not in texto
        assert 'href="/2026/"' in html
        for ausente in ('id="artilharia"', 'id="desempenho"', 'id="comparador"', "data-filtro", "data-ordem", "None"):
            assert ausente not in html

    def test_temporada_em_andamento_mostra_lider_tabela_e_avisos(self, client):
        html = _html(client, "/")
        texto = _texto(html)
        lider = app_module.carregar_dados()["classificacao"][0]

        assert f"{lider['time']} lidera com {lider['pontos']} pontos" in texto
        for secao in ("rodada", "classificacao", "artilharia", "desempenho", "comparador"):
            assert f'id="{secao}"' in html
        for zona in ("Libertadores", "Pré-Libertadores", "Sul-Americana", "Rebaixamento"):
            assert zona in texto
        assert "Ao vivo" in texto
        assert "Adiado" in texto
        assert "None" not in texto

    def test_temporada_encerrada_mostra_campeao_e_rebaixados(self, client):
        texto = _texto(_html(client, "/2026/"))
        tabela = app_module.carregar_temporadas()[1]["classificacao"]

        assert f"{tabela[0]['time']} campeão de 2026" in texto
        assert "Tabela de classificação" in texto
        assert all(clube["time"] in texto for clube in tabela[-4:])

    def test_seletor_lista_as_temporadas_e_marca_a_aberta(self, client):
        html = _html(client, "/2026/")
        seletor = html.split("data-temporadas", 1)[1].split("</details>", 1)[0]

        assert re.findall(r'<a href="([^"]+)"( aria-current="true")?', seletor) == [
            ("/", ""),
            ("/2026/", ' aria-current="true"'),
        ]

    @pytest.mark.parametrize("caminho", ["/", "/2026/", "/time/FLA/", "/2026/time/BOT/"])
    def test_marca_leva_sempre_a_temporada_ativa(self, client, caminho):
        assert '<a class="marca" href="/">' in _html(client, caminho)

    @pytest.mark.parametrize("caminho", ["/", "/2026/", "/time/FLA/", "/endereco-inexistente"])
    def test_rodape_avisa_que_o_site_nao_e_oficial(self, client, caminho):
        assert "Site independente, sem vínculo com a CBF." in client.get(caminho).get_data(as_text=True)

    def test_trajetoria_do_clube_promovido_nao_depende_de_token(self, client, monkeypatch):
        monkeypatch.delenv("FOOTBALL_DATA_TOKEN", raising=False)
        html = _html(client, "/time/NOV/")

        pontos = re.search(r'<polyline points="([^"]+)"', html)[1].split()
        assert [int(ponto.split(",")[0]) for ponto in pontos] == list(range(15))

    def test_seletor_na_pagina_do_clube_mantem_o_clube_quando_ele_disputou(self, client):
        assert 'href="/2026/time/PAL/"' in _html(client, "/time/PAL/")
        assert 'href="/2026/time/FOR/"' not in _html(client, "/time/FOR/")

    def test_links_da_temporada_arquivada_ficam_no_mesmo_ano(self, client):
        html = _html(client, "/2026/")
        principal = html.split("<main", 1)[1]

        assert 'href="/2026/time/BOT/"' in principal
        assert 'href="/time/' not in principal

    def test_ano_da_temporada_ativa_leva_a_raiz(self, client):
        resposta = client.get("/2027/")
        assert (resposta.status_code, resposta.headers["Location"]) == (302, "/")

    def test_clube_rebaixado_leva_a_campanha_arquivada(self, client):
        resposta = client.get("/time/BOT/")
        assert (resposta.status_code, resposta.headers["Location"]) == (302, "/2026/time/BOT/")

    @pytest.mark.parametrize("rota", ["/2019/", "/2019/time/PAL/", "/2026/time/FOR/", "/time/XXX/", "/nada"])
    def test_endereco_inexistente_usa_pagina_404(self, client, rota):
        resposta = client.get(rota)
        assert resposta.status_code == 404
        assert "Esta página não existe." in resposta.get_data(as_text=True)

    def test_api_da_temporada_arquivada(self, client):
        assert client.get("/2026/api/classificacao").get_json()[0]["jogos"] == 38
        assert len(client.get("/2026/api/partidas").get_json()) == 380
        assert client.get("/2019/api/partidas").status_code == 404
        assert client.get("/2019/api/partidas").get_json()["codigo"]

    def test_arquivo_com_o_ano_da_temporada_ativa_e_ignorado(self, monkeypatch, tmp_path):
        ativa = fabricar_temporada("2026", rodadas=10)
        caminho = gravar_site(tmp_path, ativa, fabricar_temporada("2026"))
        monkeypatch.setattr(app_module, "DATA_PATH", str(caminho))

        assert [dados["info"]["rodada_atual"] for dados in app_module.carregar_temporadas()] == [10]

    def test_site_sem_arquivo_continua_funcionando(self, client, monkeypatch, tmp_path):
        caminho = gravar_site(tmp_path, fabricar_temporada("2027", rodadas=0))
        monkeypatch.setattr(app_module, "DATA_PATH", str(caminho))

        html = _html(client, "/")

        assert "Série B" not in html
        assert "Rever a temporada" not in html


class TestPaginaInicial:
    def test_rodada_da_url_abre_no_servidor(self, client):
        html = _html(client, "/?rodada=3")
        visiveis = re.findall(r'data-rodada="(\d+)">', html)

        assert visiveis == ["3"]
        assert re.search(r'value="3"[^>]*checked', html)

    @pytest.mark.parametrize("rodada", ["0", "39", "abc", "-1"])
    def test_rodada_invalida_abre_a_atual(self, client, rodada):
        assert re.findall(r'data-rodada="(\d+)">', _html(client, f"/?rodada={rodada}")) == ["15"]

    def test_todas_as_rodadas_vem_do_servidor(self, client):
        html = _html(client, "/")
        assert len(re.findall(r'<div class="rodada"', html)) == 38
        assert len(re.findall(r'<li class="jogo"', html)) == 380

    def test_tabelas_mostram_somente_o_nome_do_clube(self, client):
        html = _html(client, "/")
        celulas = re.findall(r'<th class="t-clube" scope="row">.*?</th>', html, re.S)

        assert len(celulas) == 20
        nomes = [_texto(celula).strip() for celula in celulas]
        assert nomes == [clube["time"] for clube in app_module.carregar_dados()["classificacao"]]

    def _em(self, client, monkeypatch, dados, agora):
        monkeypatch.setattr(app_module, "carregar_dados", lambda **_kwargs: dados)
        monkeypatch.setattr(app_module.time, "time", lambda: agora)
        return _html(client, "/")

    def test_avisa_quando_resultado_passa_de_quatro_horas(self, client, monkeypatch, dados_json_validos):
        pendente = next(partida for partida in dados_json_validos["partidas"] if partida["status"] == "agendada")
        pendente["inicio_em"] = "2026-03-20T19:00:00Z"
        dados_json_validos["dados_atualizados_em"] = "2026-03-20T15:00:00+00:00"
        prazo = datetime(2026, 3, 20, 23, tzinfo=timezone.utc).timestamp()

        antes = self._em(client, monkeypatch, dados_json_validos, prazo - 1)
        depois = self._em(client, monkeypatch, dados_json_validos, prazo)

        assert f'data-prazo="{int(prazo * 1000)}" hidden>' in antes
        assert f'data-prazo="{int(prazo * 1000)}">' in depois
        assert "Resultados podem estar atrasados." in depois
        assert "20/03 às 12:00" in depois

    def test_campeonato_encerrado_nunca_avisa_atraso(self, client, monkeypatch):
        dados = fabricar_temporada("2026")
        html = self._em(client, monkeypatch, dados, datetime(2027, 1, 20, tzinfo=timezone.utc).timestamp())
        assert "data-prazo" not in html


class TestPaginaDoClube:
    def test_pre_temporada_mostra_estreia_e_campanha_anterior(self, client, monkeypatch, sites):
        monkeypatch.setattr(app_module, "DATA_PATH", sites["pre"])

        html = _html(client, "/time/PAL/")
        texto = _texto(html)

        assert "Estreia" in texto
        assert "horário a definir" in texto
        assert "Outras temporadas" in texto
        assert "Campanha</h2>" not in html
        assert "Último jogo" not in texto

    def test_em_andamento_mostra_proximo_ultimo_e_comparador(self, client):
        html = _html(client, "/time/PAL/")

        assert html.index("Próximo jogo") < html.index("Último jogo") < html.index("Campanha</h2>")
        assert 'href="/?time1=PAL#comparador"' in html
        assert "Posição a cada rodada" in html

    def test_encerrada_nao_promete_proximo_jogo(self, client):
        dados = app_module.carregar_temporadas()[1]
        campeao = dados["classificacao"][0]
        html = _html(client, f"/2026/time/{campeao['sigla']}/")

        assert f"Campeão de 2026 com {campeao['pontos']} pontos" in html
        assert "Próximo jogo" not in html
        assert f'href="/2026/?time1={campeao["sigla"]}#comparador"' in html

    def test_endereco_sem_barra_e_sigla_minuscula(self, client):
        assert client.get("/time/PAL", follow_redirects=True).status_code == 200
        assert client.get("/time/pal/").status_code == 200
