import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import janela_jogos

WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "refresh-data.yml"
VERCEL_CONFIG = Path(__file__).parents[1] / "vercel.json"


def _bash_disponivel() -> bool:
    if shutil.which("bash") is None:
        return False
    try:
        return (
            subprocess.run(
                ["bash", "-c", ":"],
                capture_output=True,
                check=False,
                timeout=5,
            ).returncode
            == 0
        )
    except OSError:
        return False


def _refresh_step_script() -> str:
    conteudo = WORKFLOW.read_text(encoding="utf-8")
    inicio = conteudo.index("        run: |", conteudo.index("- name: Refresh competition data"))
    linhas = []
    for linha in conteudo[inicio:].splitlines()[1:]:
        if linha.startswith("      - name:"):
            break
        if linha.startswith("          "):
            linhas.append(linha[10:])
    return "\n".join(linhas)


def test_workflow_valida_dados_antes_do_commit():
    conteudo = WORKFLOW.read_text(encoding="utf-8")

    assert "schedule:" in conteudo
    assert "workflow_dispatch:" in conteudo
    assert "cancel-in-progress: false" in conteudo
    assert "python -m pytest tests -q" in conteudo
    assert "npm test" in conteudo
    assert conteudo.index("python build_static.py") < conteudo.index("git commit")


def test_workflow_limita_tempo_e_permissoes_por_job():
    conteudo = WORKFLOW.read_text(encoding="utf-8")

    assert conteudo.count("timeout-minutes:") == 2
    assert "\npermissions:" not in conteudo
    assert conteudo.count("    permissions:") == 2
    assert conteudo.count("contents: write") == 1


def test_porteiro_decide_antes_do_job_principal():
    conteudo = WORKFLOW.read_text(encoding="utf-8")

    assert "run: python3 janela_jogos.py" in conteudo
    assert "needs: porteiro" in conteudo
    assert "if: needs.porteiro.outputs.atualizar == 'true'" in conteudo


def test_nenhum_agendamento_roda_fora_do_periodo_do_campeonato():
    conteudo = WORKFLOW.read_text(encoding="utf-8")
    crons = [linha.split('"')[1] for linha in conteudo.splitlines() if linha.strip().startswith("- cron:")]

    assert crons == [
        f"{horario} {periodo}"
        for horario in (janela_jogos.HORARIO_DIARIO, "10,40 14-23,0-4")
        for periodo in ("25-31 1 *", "* 2-11 *", "1-8 12 *")
    ]
    assert f'"{janela_jogos.HORARIO_DIARIO} "*' in _refresh_step_script()


def test_porteiro_e_atualizador_dispensam_dependencias_instaladas():
    # O workflow executa os dois antes do pip install; -S esconde os pacotes instalados.
    processo = subprocess.run(
        [sys.executable, "-S", "-c", "import atualizar_dados, janela_jogos"],
        cwd=WORKFLOW.parents[2],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )

    assert processo.returncode == 0, processo.stderr


def test_etapas_caras_so_rodam_quando_os_dados_mudam():
    conteudo = WORKFLOW.read_text(encoding="utf-8")
    depois = conteudo[conteudo.index("      - name: Set up Node.js") :]
    etapas = depois.count("      - name:")

    assert etapas == 6
    assert depois.count("if: steps.refresh.outputs.mudou == 'true'") == etapas
    assert "git add data" in depois


def test_workflow_usa_cbf_e_nao_falha_refresh_agendado_por_api():
    conteudo = WORKFLOW.read_text(encoding="utf-8")

    assert 'DATA_SOURCE: "cbf"' in conteudo
    assert 'if [ -z "${FOOTBALL_DATA_TOKEN:-}" ]; then' not in conteudo
    assert "keeping the current dataset" in conteudo
    assert "Competition data refresh failed" in conteudo


def _rodar_refresh(tmp_path, comando, evento, cron=""):
    repositorio = tmp_path / "repo"
    (repositorio / "data").mkdir(parents=True)
    (repositorio / "data" / "brasileirao.json").write_text("{}\n", encoding="utf-8")
    saida = tmp_path / "saida.txt"
    ambiente = {
        **os.environ,
        "EVENTO": evento,
        "CRON": cron,
        "GITHUB_OUTPUT": saida.as_posix(),
    }
    preparo = (
        "git init -q . && git add -A && "
        "git -c user.name=t -c user.email=t@example.com -c core.autocrlf=false commit -qm base\n"
    )
    script = preparo + _refresh_step_script().replace("python atualizar_dados.py", comando)
    processo = subprocess.run(
        ["bash", "-c", script], cwd=repositorio, env=ambiente, capture_output=True, text=True, check=False, timeout=20
    )
    return processo.returncode, saida.read_text(encoding="utf-8") if saida.exists() else ""


@pytest.mark.skipif(not _bash_disponivel(), reason="bash indisponivel")
@pytest.mark.parametrize(
    ("evento", "cron", "codigo"),
    [
        ("workflow_dispatch", "", 7),
        ("schedule", f"{janela_jogos.HORARIO_DIARIO} * 2-11 *", 7),
        ("schedule", "10,40 14-23,0-4 * 2-11 *", 0),
    ],
)
def test_falha_manual_ou_diaria_reprova_e_falha_de_janela_so_avisa(tmp_path, evento, cron, codigo):
    assert _rodar_refresh(tmp_path, "(exit 7)", evento, cron)[0] == codigo


@pytest.mark.skipif(not _bash_disponivel(), reason="bash indisponivel")
@pytest.mark.parametrize(
    ("comando", "mudou"),
    [
        ("true", "false"),
        ("echo novo > data/brasileirao.json", "true"),
        ("mkdir data/arquivo && echo {} > data/arquivo/2026.json", "true"),
        ("echo ruido > fora.txt", "false"),
    ],
)
def test_refresh_sinaliza_mudanca_em_arquivo_alterado_ou_novo(tmp_path, comando, mudou):
    codigo, saida = _rodar_refresh(tmp_path, comando, "workflow_dispatch")

    assert codigo == 0
    assert saida == f"mudou={mudou}\n"


def test_vercel_publica_o_build_estatico_sem_detectar_flask():
    config = json.loads(VERCEL_CONFIG.read_text(encoding="utf-8"))

    assert config["framework"] is None
    assert config["outputDirectory"] == "dist"
    assert config["buildCommand"] == "python3 build_static.py"
