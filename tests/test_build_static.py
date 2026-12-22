import json
import re

import pytest

import build_static
from tests.fabrica import CLUBES_2026, CLUBES_2027, gravar_site, site_no_estado


@pytest.fixture(scope="module")
def dados_pre(tmp_path_factory):
    return gravar_site(tmp_path_factory.mktemp("pre"), *site_no_estado("pre"))


@pytest.fixture
def construir(monkeypatch, tmp_path, dados_pre):
    """Gera o site em uma pasta temporaria a partir de dados sinteticos."""
    dist = tmp_path / "dist"
    monkeypatch.setattr(build_static, "DIST_DIR", dist)

    def executar(base_path=None, dados=dados_pre):
        monkeypatch.setattr(build_static.app_module, "DATA_PATH", str(dados))
        build_static.build(base_path)
        return dist

    return executar


def _links_quebrados(dist, base):
    """Devolve os enderecos internos citados no HTML que nao existem no site gerado."""
    quebrados = set()
    for pagina in dist.rglob("*.html"):
        for endereco in re.findall(r'(?:href|src)="([^"]+)"', pagina.read_text(encoding="utf-8")):
            if endereco.startswith(("http", "data:", "#")):
                continue
            caminho = re.split(r"[?#]", endereco)[0]
            assert caminho.startswith(base), (pagina.name, endereco)
            alvo = dist / caminho.removeprefix(base)
            if not (alvo.is_file() or (alvo / "index.html").is_file()):
                quebrados.add(endereco)
    return quebrados


def test_gera_a_temporada_ativa_na_raiz_e_a_encerrada_no_proprio_ano(construir):
    dist = construir()

    assert {pasta.name for pasta in (dist / "2026" / "time").iterdir()} == set(CLUBES_2026)
    paginas_ativas = {
        pasta.name
        for pasta in (dist / "time").iterdir()
        if "http-equiv" not in (pasta / "index.html").read_text(encoding="utf-8")
    }
    assert paginas_ativas == set(CLUBES_2027)
    assert "O Brasileirão 2027 começa em" in (dist / "index.html").read_text(encoding="utf-8")
    assert "campeão de 2026</h1>" in (dist / "2026" / "index.html").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("origem", "destino"),
    [(f"time/{sigla}", f"/2026/time/{sigla}/") for sigla in ("BOT", "INT", "REM", "CHA")] + [("2027", "/")],
)
def test_enderecos_que_mudaram_redirecionam(construir, origem, destino):
    html = (construir() / origem / "index.html").read_text(encoding="utf-8")

    assert f'http-equiv="refresh" content="0; url={destino}"' in html
    assert 'name="robots" content="noindex"' in html


@pytest.mark.parametrize("base", ["", "/futebol-dashboard"])
def test_nenhum_link_interno_quebrado(construir, base):
    assert _links_quebrados(construir(base), f"{base}/") == set()


def test_dados_publicados_geram_um_site_integro(construir):
    projeto = build_static.Path(build_static.app_module.BASE_DIR)
    dist = construir(dados=projeto / "data" / "brasileirao.json")

    assert _links_quebrados(dist, "/") == set()
    assert "None" not in re.sub(r"<[^>]+>", " ", (dist / "index.html").read_text(encoding="utf-8"))


def test_api_estatica_por_temporada(construir, dados_pre):
    dist = construir()
    ativa = json.loads(dados_pre.read_text(encoding="utf-8"))

    def api(caminho):
        return json.loads((dist / caminho).read_text(encoding="utf-8"))

    assert api("api/partidas.json") == ativa["partidas"]
    assert api("api/classificacoes.json") == {}
    assert api("api/artilharia.json") == []
    assert len(api("2026/api/classificacoes.json")) == 38
    assert api("2026/api/classificacao.json")[0]["jogos"] == 38
    health = api("api/health.json")
    assert (health["status"], health["temporada_padrao"], health["refresh_automatico"]) == ("ok", "2027", False)


def test_arquivos_de_apoio(construir):
    dist = construir()

    for caminho in (".nojekyll", "404.html", "static/css/dashboard.css", "static/js/dashboard.js"):
        assert (dist / caminho).exists(), caminho
    assert (dist / "static" / "img" / "og-brasileirao.png").exists()
    assert not (dist / "prototipos").exists()
    pagina_404 = (dist / "404.html").read_text(encoding="utf-8")
    assert "Esta página não existe." in pagina_404
    assert 'content="noindex, nofollow"' in pagina_404


def test_sitemap_lista_as_duas_temporadas_sem_os_redirecionamentos(construir, monkeypatch):
    monkeypatch.setenv("SITE_ORIGIN", "https://dashboard.example")
    dist = construir()
    enderecos = re.findall(r"<loc>(.*?)</loc>", (dist / "sitemap.xml").read_text(encoding="utf-8"))

    assert len(enderecos) == len(set(enderecos)) == 42
    assert "https://dashboard.example/time/FOR/" in enderecos
    assert "https://dashboard.example/2026/time/BOT/" in enderecos
    assert "https://dashboard.example/time/BOT/" not in enderecos
    assert "Sitemap: https://dashboard.example/sitemap.xml" in (dist / "robots.txt").read_text(encoding="utf-8")


def test_sitemap_escapa_enderecos(construir, monkeypatch):
    monkeypatch.setattr(
        build_static.app_module, "public_url", lambda path="": f"https://dashboard.example/{path}?q=a&x=<b>"
    )
    sitemap = (construir() / "sitemap.xml").read_text(encoding="utf-8")

    assert "https://dashboard.example/time/PAL/?q=a&amp;x=&lt;b&gt;" in sitemap


def test_build_nao_consulta_fontes_e_restaura_a_configuracao(construir, monkeypatch):
    app_module = build_static.app_module
    tentativas = []
    monkeypatch.setenv("DATA_AUTO_REFRESH_HOURS", "1")
    monkeypatch.setattr(app_module, "_tentar_refresh_automatico", lambda *_a, **_k: tentativas.append(True))
    monkeypatch.setitem(app_module.app.config, "TESTING", False)
    anterior = app_module.app.config.get("SITE_BASE_PATH")

    construir("/futebol-dashboard")

    assert tentativas == []
    assert app_module.app.config.get("SITE_BASE_PATH") == anterior
