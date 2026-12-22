import json
import os
import shutil
from pathlib import Path
from xml.sax.saxutils import escape

import app as app_module

BASE_DIR = Path(__file__).resolve().parent
DIST_DIR = BASE_DIR / "dist"
STATIC_DIR = BASE_DIR / "static"


def _copiar_estaticos() -> None:
    destino = DIST_DIR / "static"
    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(STATIC_DIR, destino)


def _escrever_arquivo(rel_path: str, conteudo: str) -> None:
    destino = DIST_DIR / rel_path
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(conteudo, encoding="utf-8")


def _escrever_json(rel_path: str, payload: object) -> None:
    destino = DIST_DIR / rel_path
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _resolver_site_base_path(site_base_path: str | None = None) -> str:
    if site_base_path is not None:
        return app_module.normalizar_site_base_path(site_base_path)

    configurado = os.environ.get("SITE_BASE_PATH")
    if configurado is not None:
        return app_module.normalizar_site_base_path(configurado)

    return ""


def _escrever_temporada(dados: dict, temporadas: list[dict]) -> list[str]:
    """Gera paginas e API de uma temporada; devolve os caminhos publicos."""
    raiz = app_module.raiz_da_temporada(dados, temporadas)
    paginas = [raiz]
    _escrever_arquivo(f"{raiz}index.html", app_module.renderizar_inicio(dados, temporadas))
    for clube in dados["classificacao"]:
        caminho = f"{raiz}time/{clube['sigla']}/"
        _escrever_arquivo(f"{caminho}index.html", app_module.renderizar_clube(dados, temporadas, clube["sigla"]))
        paginas.append(caminho)
    for recurso, bloco in app_module.RECURSOS_API.items():
        _escrever_json(f"{raiz}api/{recurso}.json", dados[bloco])
    return paginas


def _escrever_redirecionamento(origem: str, destino: str) -> None:
    _escrever_arquivo(f"{origem}index.html", app_module.renderizar_redirecionamento(destino))


def _escrever_health(dados: dict) -> None:
    _escrever_json(
        "api/health.json",
        {
            "status": "ok",
            "versao": "1.0.0",
            "dados_atualizados_em": dados.get("dados_atualizados_em"),
            "dados_verificados_em": dados.get("dados_verificados_em"),
            "dados_desatualizados": app_module.dados_dashboard_desatualizados(dados),
            "dados_refresh_necessario": app_module.dados_dashboard_refresh_necessario(dados),
            "fonte": dados.get("fonte") or "Fonte não informada",
            "refresh_automatico": False,
            "temporada_padrao": dados["info"]["temporada"],
        },
    )


def _escrever_indexacao(paginas: list[str]) -> None:
    sitemap_url = app_module.public_url("sitemap.xml")
    _escrever_arquivo("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {sitemap_url}\n")
    urls = "\n".join(f"  <url><loc>{escape(app_module.public_url(caminho))}</loc></url>" for caminho in paginas)
    _escrever_arquivo(
        "sitemap.xml",
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}\n</urlset>\n',
    )


def build(site_base_path: str | None = None) -> None:
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    previous_site_base_path = app_module.app.config.get("SITE_BASE_PATH", "")
    app_module.app.config["SITE_BASE_PATH"] = _resolver_site_base_path(site_base_path)
    app_module.limpar_cache()
    try:
        temporadas = app_module.carregar_temporadas(permitir_refresh=False)
        ativa = temporadas[0]
        _copiar_estaticos()
        _escrever_arquivo(".nojekyll", "")
        with app_module.app.test_request_context("/"):
            paginas = [caminho for dados in temporadas for caminho in _escrever_temporada(dados, temporadas)]
            _escrever_arquivo("404.html", app_module.renderizar_404(temporadas))
            _escrever_redirecionamento(f"{ativa['info']['temporada']}/", "")
            for sigla, destino in app_module.redirecionamentos_de_clubes(temporadas).items():
                _escrever_redirecionamento(f"time/{sigla}/", destino)
        _escrever_health(ativa)
        _escrever_indexacao(paginas)
    finally:
        app_module.app.config["SITE_BASE_PATH"] = previous_site_base_path


if __name__ == "__main__":
    build()
