import json
import logging
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Any

from flask import Flask, abort, jsonify, redirect, render_template, request
from werkzeug.exceptions import HTTPException

from dados_schema import DadosInvalidosError, validar_dados_dashboard
from env_config import carregar_env_local
from historico import acrescentar_historico
from janela_jogos import prazo_resultado_pendente
from normalizacao import normalizar_dados_dashboard
from painel import (
    BRASILIA,
    data_extensa,
    detalhe_da_temporada,
    lista_em_texto,
    montar_pagina,
    montar_pagina_do_clube,
    numero,
    tinta_sobre,
)
from temporada import temporada_brasileirao_atual

carregar_env_local()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.environ.get("DATA_PATH", os.path.join(BASE_DIR, "data", "brasileirao.json"))
_ABSOLUTE_URL_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def normalizar_site_base_path(base_path: str | None) -> str:
    valor = (base_path or "").strip()
    if not valor or valor == "/":
        return ""
    return "/" + valor.strip("/")


app = Flask(__name__)
app.config["SITE_BASE_PATH"] = normalizar_site_base_path(os.environ.get("SITE_BASE_PATH"))


def site_url(path: str = "") -> str:
    base_path = normalizar_site_base_path(app.config.get("SITE_BASE_PATH"))
    destino = (path or "").strip()

    if not destino:
        return f"{base_path}/" if base_path else "/"

    if _ABSOLUTE_URL_RE.match(destino) or destino.startswith("//"):
        return destino

    if destino.startswith("#"):
        raiz = f"{base_path}/" if base_path else "/"
        return f"{raiz}{destino}"

    destino_normalizado = destino.lstrip("/")
    url = f"{base_path}/{destino_normalizado}" if base_path else f"/{destino_normalizado}"
    if destino.endswith("/") and not url.endswith("/"):
        url = f"{url}/"
    return url


def public_url(path: str = "") -> str:
    destino = site_url(path)
    if _ABSOLUTE_URL_RE.match(destino) or destino.startswith("//"):
        return destino

    origem = (os.environ.get("SITE_ORIGIN") or "https://futebol-dashboard.vercel.app").strip().rstrip("/")
    return f"{origem}/{destino.lstrip('/')}"


def asset_url(path: str) -> str:
    """Retorna um asset local com versão baseada no arquivo para invalidar cache."""
    url = site_url(path)
    destino = (path or "").strip().lstrip("/")
    if not destino.startswith("static/"):
        return url

    caminho = os.path.join(BASE_DIR, *destino.split("/"))
    try:
        versao = format(os.stat(caminho).st_mtime_ns, "x")
    except OSError:
        return url
    separador = "&" if "?" in url else "?"
    return f"{url}{separador}v={versao}"


app.jinja_env.globals["site_url"] = site_url
app.jinja_env.globals["public_url"] = public_url
app.jinja_env.globals["asset_url"] = asset_url
app.jinja_env.filters["numero"] = numero
app.jinja_env.filters["data_extensa"] = data_extensa
app.jinja_env.filters["lista_em_texto"] = lista_em_texto
app.jinja_env.filters["tinta_sobre"] = tinta_sobre

_dados_cache: dict | None = None
_dados_cache_chave: tuple[str, int] | None = None
_dados_cache_lock = threading.Lock()
_ultimo_refresh_automatico: float = 0.0
_refresh_estado_lock = threading.Lock()
_refresh_em_andamento = False
_refresh_threads: set[threading.Thread] = set()
_consultas_concluidas: dict[str, float] = {}
_arquivo_cache: dict[tuple[str, int], dict[str, Any]] = {}


def limpar_cache() -> None:
    """Limpa o cache de dados."""
    global _dados_cache, _dados_cache_chave
    with _dados_cache_lock:
        _dados_cache = None
        _dados_cache_chave = None


def _caminho_dados(caminho: str | os.PathLike[str] | None = None) -> str:
    return os.path.abspath(os.fspath(caminho if caminho is not None else DATA_PATH))


def _ler_numero_env(nome: str, padrao: float) -> float:
    bruto = (os.environ.get(nome) or "").strip()
    if not bruto:
        return padrao
    try:
        return float(bruto)
    except ValueError:
        logger.warning("Valor invalido em %s=%r. Usando padrao %s.", nome, bruto, padrao)
        return padrao


def _refresh_automatico_horas() -> float:
    return max(0.0, _ler_numero_env("DATA_AUTO_REFRESH_HOURS", 6.0))


def _refresh_automatico_cooldown_segundos() -> float:
    minutos = max(0.0, _ler_numero_env("DATA_AUTO_REFRESH_COOLDOWN_MINUTES", 15.0))
    return minutos * 60.0


def _token_football_data_disponivel() -> bool:
    return bool((os.environ.get("FOOTBALL_DATA_TOKEN") or "").strip())


def _refresh_automatico_disponivel() -> bool:
    if _refresh_automatico_horas() <= 0:
        return False

    fonte = (os.environ.get("DATA_SOURCE") or "cbf").strip().lower()
    return fonte != "football-data" or _token_football_data_disponivel()


def _dados_estao_desatualizados(mtime: float, agora: float | None = None) -> bool:
    horas = _refresh_automatico_horas()
    if horas <= 0:
        return False
    idade_segundos = max(0.0, (time.time() if agora is None else agora) - mtime)
    return idade_segundos >= horas * 3600.0


def _timestamp_frescor_dados(dados: dict[str, Any], fallback_mtime: float | None = None) -> float | None:
    for campo in ("dados_verificados_em", "dados_atualizados_em"):
        valor = dados.get(campo)
        if not isinstance(valor, str):
            continue
        try:
            timestamp = datetime.fromisoformat(valor.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            return timestamp.timestamp()
        except ValueError:
            continue
    return fallback_mtime


def dados_dashboard_desatualizados(
    dados: dict[str, Any],
    *,
    fallback_mtime: float | None = None,
    agora: float | None = None,
) -> bool:
    """Indica apenas uma desatualizacao explicitamente confirmada.

    A idade do arquivo orienta o refresh automatico, mas nao basta para
    afirmar que o campeonato mudou. Sem um sinal explicito do fornecedor, a
    interface mostra a data da ultima atualizacao sem criar um alerta falso.
    """
    del fallback_mtime, agora
    return dados.get("dados_desatualizados") is True


def dados_dashboard_refresh_necessario(
    dados: dict[str, Any],
    *,
    fallback_mtime: float | None = None,
    agora: float | None = None,
) -> bool:
    """Indica se vale tentar consultar a fonte novamente por idade do snapshot."""
    timestamp = _timestamp_frescor_dados(dados, fallback_mtime=fallback_mtime)
    if timestamp is None:
        return True
    return _dados_estao_desatualizados(timestamp, agora=agora)


def _reservar_refresh(*, automatico: bool) -> bool:
    """Reserva o unico refresh do processo antes de qualquer trabalho externo."""
    global _ultimo_refresh_automatico, _refresh_em_andamento

    with _refresh_estado_lock:
        if _refresh_em_andamento:
            return False
        if automatico:
            cooldown = _refresh_automatico_cooldown_segundos()
            agora = time.time()
            if cooldown > 0 and _ultimo_refresh_automatico != 0.0:
                if agora - _ultimo_refresh_automatico < cooldown:
                    return False
            _ultimo_refresh_automatico = agora
        _refresh_em_andamento = True
        return True


def _liberar_refresh() -> None:
    global _refresh_em_andamento
    with _refresh_estado_lock:
        _refresh_em_andamento = False


def _executar_refresh(destino: str, temporada: str) -> None:
    from atualizar_dados import atualizar

    atualizar(temporada, destino=destino)
    _consultas_concluidas[destino] = time.time()
    limpar_cache()


def _refresh_em_backgroundo(
    destino: str,
    temporada: str,
    thread: threading.Thread | None = None,
) -> None:
    global _refresh_em_andamento

    try:
        _executar_refresh(destino, temporada)
        logger.info("Refresh automatico concluido com sucesso.")
    except Exception as e:
        logger.warning("Refresh automatico falhou. Mantendo cache local atual: %s", e)
    finally:
        with _refresh_estado_lock:
            _refresh_em_andamento = False
            _refresh_threads.discard(thread or threading.current_thread())


def _tentar_refresh_automatico(
    caminho: str | os.PathLike[str] | None = None,
    mtime_ns: int | None = None,
    *,
    dados: dict[str, Any] | None = None,
) -> None:
    """Agenda uma atualização daemon sem bloquear a requisição que leu o snapshot."""
    if app.config.get("TESTING"):
        return

    if not _refresh_automatico_disponivel():
        return

    destino = _caminho_dados(caminho)
    if mtime_ns is None:
        try:
            mtime_ns = os.stat(destino).st_mtime_ns
        except FileNotFoundError:
            logger.info("Arquivo de dados nao existe. Tentando gerar dados atualizados automaticamente.")
    if mtime_ns is not None:
        mtime = mtime_ns / 1_000_000_000
        refresh_necessario = (
            dados_dashboard_refresh_necessario(dados, fallback_mtime=mtime)
            if dados is not None
            else _dados_estao_desatualizados(mtime)
        )
        # Uma consulta sem novidade nao regrava o arquivo; o intervalo conta da consulta.
        consultado_em = _consultas_concluidas.get(destino)
        if consultado_em is not None and not _dados_estao_desatualizados(consultado_em):
            refresh_necessario = False
        if not refresh_necessario:
            return
        logger.info("Dados locais estao desatualizados. Agendando refresh automatico.")

    if not _reservar_refresh(automatico=True):
        return

    global _refresh_em_andamento
    thread: threading.Thread | None = None
    try:
        temporada = temporada_brasileirao_atual(destino)

        def executar_refresh(destino_capturado: str, temporada_capturada: str) -> None:
            _refresh_em_backgroundo(destino_capturado, temporada_capturada, thread)

        thread = threading.Thread(
            target=executar_refresh,
            args=(destino, temporada),
            daemon=True,
        )
        with _refresh_estado_lock:
            _refresh_threads.add(thread)
        thread.start()
    except Exception as e:
        with _refresh_estado_lock:
            _refresh_em_andamento = False
            if thread is not None:
                _refresh_threads.discard(thread)
        logger.warning("Nao foi possivel iniciar refresh automatico: %s", e)


def carregar_dados(*, permitir_refresh: bool = True) -> dict[str, Any]:
    global _dados_cache, _dados_cache_chave

    destino = _caminho_dados()
    try:
        stat = os.stat(destino)
    except FileNotFoundError as erro:
        if permitir_refresh:
            _tentar_refresh_automatico(destino)
        raise FileNotFoundError(
            f"Dados oficiais nao encontrados em {destino}. Execute: python atualizar_dados.py. "
            "Use python gerar_dados.py apenas para fixture local."
        ) from erro

    chave = (destino, stat.st_mtime_ns)
    with _dados_cache_lock:
        if _dados_cache is not None and _dados_cache_chave == chave:
            dados = _dados_cache
        else:
            try:
                with open(destino, encoding="utf-8") as arquivo:
                    arquivo_stat = os.fstat(arquivo.fileno())
                    data: Any = json.load(arquivo)
            except FileNotFoundError as erro:
                if permitir_refresh:
                    _tentar_refresh_automatico(destino)
                raise FileNotFoundError(
                    f"Dados oficiais nao encontrados em {destino}. Execute: python atualizar_dados.py. "
                    "Use python gerar_dados.py apenas para fixture local."
                ) from erro

            normalizar_dados_dashboard(data)
            validar_dados_dashboard(data)
            acrescentar_historico(data)
            chave = (destino, arquivo_stat.st_mtime_ns)
            try:
                chave_atual = (destino, os.stat(destino).st_mtime_ns)
            except FileNotFoundError:
                chave_atual = None
            if chave_atual == chave:
                _dados_cache = data
                _dados_cache_chave = chave
            dados = data

    if permitir_refresh:
        _tentar_refresh_automatico(*chave, dados=dados)
    return dados


def _is_api_request() -> bool:
    return bool(re.match(r"/(\d{4}/)?api/", request.path))


def _instante_atualizacao(dados: dict[str, Any] | None) -> datetime | None:
    valor_salvo = dados.get("dados_atualizados_em") if dados else None
    if not isinstance(valor_salvo, str):
        return None
    try:
        instante = datetime.fromisoformat(valor_salvo.replace("Z", "+00:00"))
    except ValueError:
        return None
    return instante if instante.tzinfo is not None else instante.replace(tzinfo=timezone.utc)


def status_dados_dashboard(dados: dict[str, Any]) -> dict[str, Any]:
    atualizado_em = _instante_atualizacao(dados)
    prazo = prazo_resultado_pendente(dados)
    return {
        "atualizado_em": atualizado_em.astimezone(BRASILIA) if atualizado_em else None,
        "prazo_resultado_ms": round(prazo.timestamp() * 1000) if prazo else None,
        "resultado_atrasado": prazo is not None and time.time() >= prazo.timestamp(),
        "desatualizados": dados_dashboard_desatualizados(dados),
        "refresh_necessario": dados_dashboard_refresh_necessario(dados),
        "fonte": dados.get("fonte") or "Fonte não informada",
    }


def carregar_arquivadas() -> list[dict[str, Any]]:
    """Le as temporadas encerradas de data/arquivo, da mais recente para a mais antiga."""
    diretorio = os.path.join(os.path.dirname(_caminho_dados()), "arquivo")
    try:
        nomes = sorted((nome for nome in os.listdir(diretorio) if re.fullmatch(r"\d{4}\.json", nome)), reverse=True)
    except FileNotFoundError:
        return []

    arquivadas = []
    for nome in nomes:
        caminho = os.path.join(diretorio, nome)
        chave = (caminho, os.stat(caminho).st_mtime_ns)
        dados = _arquivo_cache.get(chave)
        if dados is None:
            with open(caminho, encoding="utf-8") as arquivo:
                dados = normalizar_dados_dashboard(json.load(arquivo))
            validar_dados_dashboard(dados)
            acrescentar_historico(dados)
            _arquivo_cache[chave] = dados
        arquivadas.append(dados)
    return arquivadas


def carregar_temporadas(*, permitir_refresh: bool = True) -> list[dict[str, Any]]:
    """Devolve a temporada ativa seguida das arquivadas."""
    ativa = carregar_dados(permitir_refresh=permitir_refresh)
    ano_ativo = ativa["info"]["temporada"]
    return [ativa, *(dados for dados in carregar_arquivadas() if dados["info"]["temporada"] != ano_ativo)]


def _ano(dados: dict[str, Any]) -> str:
    return str(dados["info"]["temporada"])


def _campanha_do_clube(dados: dict[str, Any], sigla: str) -> dict[str, Any] | None:
    return next((clube for clube in dados["classificacao"] if clube["sigla"] == sigla), None)


def raiz_da_temporada(dados: dict[str, Any], temporadas: list[dict[str, Any]]) -> str:
    """A temporada ativa fica na raiz do site; as arquivadas, sob o proprio ano."""
    return "" if _ano(dados) == _ano(temporadas[0]) else f"{_ano(dados)}/"


def _contexto_base(
    dados: dict[str, Any], temporadas: list[dict[str, Any]], *, sigla: str | None = None
) -> dict[str, Any]:
    raiz = raiz_da_temporada(dados, temporadas)
    seletor = []
    for opcao in temporadas:
        # Trocar de temporada mantem o clube aberto quando ele disputou a outra.
        mesmo_clube = f"time/{sigla}/" if sigla and _campanha_do_clube(opcao, sigla) else ""
        seletor.append(
            {
                "ano": _ano(opcao),
                "detalhe": detalhe_da_temporada(opcao),
                "atual": opcao is dados,
                "url": site_url(raiz_da_temporada(opcao, temporadas) + mesmo_clube),
            }
        )
    return {
        "dados": dados,
        "temporada": _ano(dados),
        "raiz": raiz,
        "temporadas": seletor,
        "dados_status": status_dados_dashboard(dados),
    }


def renderizar_inicio(dados: dict[str, Any], temporadas: list[dict[str, Any]], rodada: int | None = None) -> str:
    anterior = next((opcao for opcao in temporadas if int(_ano(opcao)) == int(_ano(dados)) - 1), None)
    anteriores = {clube["sigla"] for clube in anterior["classificacao"]} if anterior else set()
    return render_template(
        "index.html",
        **_contexto_base(dados, temporadas),
        **montar_pagina(dados, rodada),
        promovidos=[clube["time"] for clube in dados["classificacao"] if anterior and clube["sigla"] not in anteriores],
        anterior={"ano": _ano(anterior), "url": site_url(raiz_da_temporada(anterior, temporadas))}
        if anterior
        else None,
    )


def renderizar_clube(dados: dict[str, Any], temporadas: list[dict[str, Any]], sigla: str) -> str:
    outras_campanhas = [
        {
            "ano": _ano(opcao),
            "clube": _campanha_do_clube(opcao, sigla),
            "encerrada": opcao["info"]["campeonato_finalizado"],
            "url": site_url(f"{raiz_da_temporada(opcao, temporadas)}time/{sigla}/"),
        }
        for opcao in temporadas
        if opcao is not dados and _campanha_do_clube(opcao, sigla) and opcao["info"]["lider"]
    ]
    return render_template(
        "clube.html",
        **_contexto_base(dados, temporadas, sigla=sigla),
        **montar_pagina_do_clube(dados, sigla, datetime.now(timezone.utc)),
        outras_campanhas=outras_campanhas,
    )


def renderizar_404(temporadas: list[dict[str, Any]]) -> str:
    contexto = _contexto_base(temporadas[0], temporadas) if temporadas else {"temporadas": [], "raiz": ""}
    return render_template("404.html", **contexto)


def renderizar_redirecionamento(destino: str) -> str:
    return render_template("redirecionamento.html", destino=destino)


def redirecionamentos_de_clubes(temporadas: list[dict[str, Any]]) -> dict[str, str]:
    """Clubes fora da temporada ativa levam a campanha arquivada mais recente."""
    ativos = {clube["sigla"] for clube in temporadas[0]["classificacao"]}
    destinos: dict[str, str] = {}
    for dados in temporadas[1:]:
        for clube in dados["classificacao"]:
            if clube["sigla"] not in ativos:
                destinos.setdefault(clube["sigla"], f"{_ano(dados)}/time/{clube['sigla']}/")
    return destinos


def _temporada_arquivada(ano: int, temporadas: list[dict[str, Any]]) -> dict[str, Any]:
    dados = next((opcao for opcao in temporadas[1:] if _ano(opcao) == str(ano)), None)
    return dados if dados is not None else abort(404)


@app.route("/")
def index():
    temporadas = carregar_temporadas()
    return renderizar_inicio(temporadas[0], temporadas, request.args.get("rodada", type=int))


@app.route("/<int:ano>/")
def inicio_arquivado(ano: int):
    temporadas = carregar_temporadas()
    if str(ano) == _ano(temporadas[0]):
        return redirect(site_url())
    dados = _temporada_arquivada(ano, temporadas)
    return renderizar_inicio(dados, temporadas, request.args.get("rodada", type=int))


@app.route("/time/<sigla>/")
def detalhe_time(sigla: str):
    temporadas = carregar_temporadas()
    sigla = sigla.upper()
    if _campanha_do_clube(temporadas[0], sigla):
        return renderizar_clube(temporadas[0], temporadas, sigla)
    destino = redirecionamentos_de_clubes(temporadas).get(sigla)
    return redirect(site_url(destino)) if destino else abort(404)


@app.route("/<int:ano>/time/<sigla>/")
def detalhe_time_arquivado(ano: int, sigla: str):
    temporadas = carregar_temporadas()
    dados = _temporada_arquivada(ano, temporadas)
    if not _campanha_do_clube(dados, sigla.upper()):
        abort(404)
    return renderizar_clube(dados, temporadas, sigla.upper())


# Recurso da API e o bloco correspondente do documento da temporada.
RECURSOS_API = {
    "classificacao": "classificacao",
    "classificacoes": "classificacao_por_rodada",
    "artilharia": "artilharia",
    "partidas": "partidas",
}


@app.route("/api/<any(classificacao, classificacoes, artilharia, partidas):recurso>")
def api_recurso(recurso: str):
    return jsonify(carregar_dados()[RECURSOS_API[recurso]])


@app.route("/<int:ano>/api/<any(classificacao, classificacoes, artilharia, partidas):recurso>")
def api_recurso_arquivado(ano: int, recurso: str):
    return jsonify(_temporada_arquivada(ano, carregar_temporadas())[RECURSOS_API[recurso]])


@app.route("/api/atualizar", methods=["POST"])
def api_atualizar():
    token = (os.environ.get("API_UPDATE_TOKEN") or "").strip()
    if not token:
        return jsonify({"erro": "Endpoint nao configurado", "codigo": "NAO_CONFIGURADO"}), 501
    auth = (request.headers.get("Authorization") or "").strip()
    if not secrets.compare_digest(auth, f"Bearer {token}"):
        return jsonify({"erro": "Nao autorizado", "codigo": "NAO_AUTORIZADO"}), 403

    if not _reservar_refresh(automatico=False):
        return jsonify({"erro": "Atualizacao ja em andamento", "codigo": "ATUALIZACAO_EM_ANDAMENTO"}), 409

    try:
        destino = _caminho_dados()
        temporada = temporada_brasileirao_atual(destino)
        _executar_refresh(destino, temporada)
        return jsonify({"status": "ok", "mensagem": "Dados atualizados com sucesso"})
    except (OSError, ConnectionError, ValueError) as e:
        logger.error("Falha ao atualizar dados: %s", e)
        return jsonify({"erro": "Falha ao atualizar dados", "codigo": "ATUALIZACAO_FALHOU"}), 500
    except Exception as e:
        logger.error("Erro inesperado ao atualizar dados: %s", e, exc_info=True)
        return jsonify({"erro": "Falha inesperada ao atualizar dados", "codigo": "ATUALIZACAO_FALHOU"}), 500
    finally:
        _liberar_refresh()


@app.route("/api/health")
def api_health():
    """Endpoint de health check."""
    status = {"status": "ok", "versao": "1.0.0"}
    try:
        dados = carregar_dados(permitir_refresh=False)
        mtime = os.path.getmtime(DATA_PATH)
        status["dados_atualizados_em"] = dados.get(
            "dados_atualizados_em", datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()
        )
        status["dados_verificados_em"] = dados.get("dados_verificados_em")
        status["dados_desatualizados"] = dados_dashboard_desatualizados(dados, fallback_mtime=mtime)
        status["dados_refresh_necessario"] = dados_dashboard_refresh_necessario(dados, fallback_mtime=mtime)
        status["fonte"] = dados.get("fonte") or "Fonte não informada"
    except OSError:
        status["dados_atualizados_em"] = None
        status["dados_verificados_em"] = None
        status["dados_desatualizados"] = True
        status["dados_refresh_necessario"] = True
        status["fonte"] = None
    status["refresh_automatico"] = _refresh_automatico_disponivel()
    status["temporada_padrao"] = temporada_brasileirao_atual(_caminho_dados())
    return jsonify(status)


@app.errorhandler(404)
def pagina_nao_encontrada(_erro):
    if _is_api_request():
        return jsonify({"erro": "Recurso nao encontrado", "codigo": "NAO_ENCONTRADO"}), 404

    try:
        temporadas = carregar_temporadas()
    except (FileNotFoundError, json.JSONDecodeError, DadosInvalidosError, KeyError):
        temporadas = []
    return renderizar_404(temporadas), 404


@app.errorhandler(FileNotFoundError)
def erro_arquivo_nao_encontrado(_erro: Exception):
    if _is_api_request():
        return jsonify({"erro": "Dados nao encontrados", "codigo": "DADOS_NAO_ENCONTRADOS"}), 503
    return (
        "<h1>Dados nao encontrados</h1>"
        "<p>Execute no terminal: <code>python atualizar_dados.py</code></p>"
        "<p><code>python gerar_dados.py</code> serve apenas para fixture local.</p>"
        "<p>Depois inicie o servidor novamente com <code>python app.py</code></p>",
        503,
    )


@app.errorhandler(json.JSONDecodeError)
def erro_json_invalido(e: Exception):
    if _is_api_request():
        return jsonify({"erro": "Arquivo de dados com JSON invalido", "codigo": "JSON_INVALIDO"}), 500
    return "<h1>Erro nos dados</h1><p>O arquivo de dados esta corrompido.</p>", 500


@app.errorhandler(DadosInvalidosError)
def erro_dados_invalidos(erro: Exception):
    logger.error("Dados invalidos: %s", erro)
    if _is_api_request():
        return jsonify({"erro": "Arquivo de dados invalido", "codigo": "DADOS_INVALIDOS"}), 500
    return "<h1>Dados invalidos</h1><p>O arquivo de dados nao atende ao formato esperado.</p>", 500


@app.errorhandler(KeyError)
def erro_chave_ausente(erro: Exception):
    logger.error("Chave ausente nos dados: %s", erro)
    if _is_api_request():
        return jsonify({"erro": "Arquivo de dados incompleto", "codigo": "CHAVE_AUSENTE"}), 500
    return "<h1>Erro interno</h1><p>O arquivo de dados esta incompleto.</p>", 500


@app.errorhandler(Exception)
def erro_inesperado(erro: Exception):
    logger.error("Erro inesperado na aplicacao: %s", erro, exc_info=True)
    if isinstance(erro, HTTPException):
        status_code = erro.code or 500
        if not _is_api_request():
            return erro
        resposta = jsonify(
            {
                "erro": "Metodo nao permitido" if status_code == 405 else "Requisicao invalida",
                "codigo": "METODO_NAO_PERMITIDO" if status_code == 405 else "REQUISICAO_INVALIDA",
            }
        )
        resposta.status_code = status_code
        allow = erro.get_response().headers.get("Allow")
        if allow:
            resposta.headers["Allow"] = allow
        return resposta

    if _is_api_request():
        return jsonify({"erro": "Erro interno do servidor", "codigo": "ERRO_INTERNO"}), 500
    return "<h1>Erro interno</h1><p>Ocorreu um erro inesperado.</p>", 500


def _flask_debug_habilitado() -> bool:
    valor = (os.environ.get("FLASK_DEBUG") or "0").strip().lower()
    return valor in {"1", "true", "yes", "on"}


if __name__ == "__main__":
    if not os.path.exists(DATA_PATH):
        raise SystemExit(
            "Dados oficiais nao encontrados. Execute 'python atualizar_dados.py' "
            "ou use 'python gerar_dados.py' apenas para fixture local."
        )

    limpar_cache()

    debug = _flask_debug_habilitado()
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))

    logger.info("Futebol Dashboard rodando em http://%s:%d", host, port)
    app.run(debug=debug, port=port, host=host, use_reloader=False)
