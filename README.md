# Brasileirão Dashboard

[![Data refresh](https://img.shields.io/github/actions/workflow/status/lucasppinheiro/futebol-dashboard/refresh-data.yml?label=data%20refresh)](https://github.com/lucasppinheiro/futebol-dashboard/actions)
[![CI](https://img.shields.io/github/actions/workflow/status/lucasppinheiro/futebol-dashboard/ci.yml?label=CI)](https://github.com/lucasppinheiro/futebol-dashboard/actions/workflows/ci.yml)
[![Live Demo](https://img.shields.io/badge/demo-Vercel-000000)](https://futebol-dashboard.vercel.app/)

Jogos, tabela, artilharia, comparador e páginas por clube do Campeonato Brasileiro Série A. A temporada ativa fica na página inicial e as encerradas continuam completas no próprio ano, como em [`/2026/`](https://futebol-dashboard.vercel.app/2026/). O projeto combina dados oficiais da CBF, geração estática e uma interface feita para acompanhar o campeonato rodada a rodada.

**[Abrir demonstração](https://futebol-dashboard.vercel.app/)**

## O que o projeto demonstra

- Produto web completo: coleta de dados, validação, build estático, publicação e interface responsiva.
- Automação confiável: GitHub Actions atualiza os dados, roda testes e só publica informações versionadas quando a validação passa.
- Cuidado com dados reais: a CBF é a fonte principal; o ge valida o frescor da classificação e mantém a agenda disponível quando football-data.org não está configurado.
- Engenharia de portfólio: rotas estáticas, páginas por clube, APIs JSON, sitemap, robots, página 404 e deploy na Vercel.

## Funcionalidades

- Régua das 38 rodadas: cada barra mostra os gols da rodada e abre os jogos dela. Funciona com mouse, toque e teclado, e a escolha fica na URL.
- Três momentos do campeonato: contagem regressiva e calendário antes da estreia, líder e tabela durante, campeão e rebaixados no fim. Enquanto a CBF divulga só a data-base, o site avisa que dias e horários ainda serão confirmados.
- Seletor de temporadas: 2027 ativa e 2026 completa, com páginas de clube e API próprias.
- Tabela com zonas de classificação, ordenação, últimos cinco jogos e destaque para melhor ataque e melhor defesa.
- "Meus clubes": os clubes seguidos ficam destacados na tabela e filtram os jogos.
- Artilharia, mapa de ataque e defesa, melhores campanhas em casa e fora e comparador com seleção preservada na URL.
- Páginas por clube com próximo e último jogo, campanha em casa e fora, posição a cada rodada e calendário completo.
- Endpoints JSON em `dist/api/` e `dist/<ano>/api/` para classificação, classificações por rodada, artilharia e partidas, além de `dist/api/health.json`.

## Arquitetura

```text
CBF oficial -------- classificação principal + artilharia + rodada
ge ----------------- validação de frescor + contingência das partidas
football-data.org -- calendário e placares das partidas (com token)
              \       /
             atualizar_dados.py
    |
validacao + escrita atomica
    |
data/brasileirao.json (temporada ativa)
data/arquivo/<ano>.json (temporadas encerradas)
    |
historico.py (classificação após cada rodada, calculada dos jogos)
    |
painel.py + templates
    |
build_static.py
    |
dist/ -> Vercel
```

O GitHub Actions só roda durante o campeonato: uma verificação por dia e tentativas a cada 30 minutos nos horários de jogo. Um job inicial (`janela_jogos.py`) encerra a execução em segundos quando nenhuma partida está na janela, que vai de 10 minutos antes a 8 horas depois do início. A verificação diária vale da estreia até dois dias depois do último jogo.

De 9 de dezembro a 24 de janeiro não há nenhum agendamento. Nesse período, use **Actions > Refresh Competition Data > Run workflow** para atualizar sob demanda. Os limites ficam em `.github/workflows/refresh-data.yml` e devem ser conferidos quando a CBF publicar um novo calendário.

Quando há o que buscar, o workflow consulta a CBF, compara o frescor da classificação com o ge e valida o JSON. O arquivo só é regravado se classificação, partidas, artilharia ou rodada mudarem; sem mudança, não há testes, commit nem deploy. A integração Git da Vercel publica `main` automaticamente quando há novo commit.

## Troca de temporada

Com o campeonato encerrado, uma execução manual de `python atualizar_dados.py` (ou do workflow) procura o calendário do ano seguinte. A troca só acontece com os 380 jogos e os 20 clubes confirmados: a temporada encerrada vai para `data/arquivo/<ano>.json` e a nova assume `data/brasileirao.json`. Se algo falhar no caminho, os dois arquivos ficam como estavam. Execuções agendadas nunca trocam de temporada.

Antes da troca, confira dois pontos no código:

1. Clubes promovidos: cadastre nome, sigla, UF, cor e grafias em `clubes.py` e adicione o escudo (veja abaixo). Um clube fora do cadastro interrompe a atualização em vez de aparecer errado.
2. Vagas: os campeões das copas mudam quantos clubes do Brasileirão vão à Libertadores e à Sul-Americana. Registre as faixas finais da temporada encerrada em `ZONAS_POR_TEMPORADA`, em `temporada.py`, e em `VAGAS_POR_COPA` quem se classificou por uma copa. Sem registro, valem as faixas do regulamento.

Endereços de clubes que saíram da Série A, como `/time/BOT/`, levam à última campanha arquivada.

## Desenvolvimento local

Requisitos: Python 3.10+ e Node.js 24+.

```bash
git clone https://github.com/lucasppinheiro/futebol-dashboard.git
cd futebol-dashboard
python -m venv .venv
```

Windows:

```powershell
.\.venv\Scripts\Activate.ps1
Copy-Item .env.example .env
```

macOS/Linux:

```bash
source .venv/bin/activate
cp .env.example .env
```

Instale e execute:

```bash
pip install -r requirements.txt --group dev
npm ci
npx playwright install chromium
python app.py
```

A aplicação estará em [http://127.0.0.1:5000](http://127.0.0.1:5000). Para buscar dados novos, execute `python atualizar_dados.py`. O calendário usa football-data.org quando `FOOTBALL_DATA_TOKEN` está configurado e recorre às rodadas públicas do ge quando o token não existe ou a API falha. Casa e fora, últimos jogos e gols por rodada são calculados somente a partir de partidas encerradas; a interface nunca inventa valores. O comando `python gerar_dados.py` gera apenas um fixture sintético para desenvolvimento e nunca deve ser usado como atualização oficial.

Durante o atendimento, as páginas e APIs leem e validam primeiro o snapshot local. Quando ele está desatualizado e a atualização automática está habilitada, a resposta usa esse snapshot e uma atualização daemon é iniciada em segundo plano; assim, a consulta não espera a fonte externa. Se o arquivo ainda não existir e a atualização automática estiver habilitada, a aplicação agenda a tentativa e responde `503` até que uma atualização consiga criá-lo. JSON ou schema inválidos continuam sendo reportados como erro explícito.

O `POST /api/atualizar` permanece síncrono quando consegue reservar a atualização. Se já houver uma atualização automática ou manual em andamento, ele responde `409` com o código `ATUALIZACAO_EM_ANDAMENTO`. O cooldown começa ao reservar uma tentativa automática e também vale quando o worker não consegue iniciar. A coordenação e o cooldown valem somente para o processo atual, e o worker daemon pode ser encerrado junto com o servidor; a atualização periódica durável continua sendo responsabilidade do GitHub Actions.

## Qualidade e build

Os testes usam temporadas sintéticas de `tests/fabrica.py`. Para ver o site em outro momento do campeonato, gere os dados e aponte `DATA_PATH` para eles:

```bash
python -m tests.fabrica .local/andamento andamento   # ou pre, encerrada
```

```bash
ruff check .
npm run test:python
npm test
npm run test:e2e
npm run lint
npm run format:check
npm run audit
npm run build
```

`npm run format:check` verifica tanto a formatação Python com Ruff quanto JavaScript com Prettier, igual ao job de lint do CI.

Para gerar exatamente o conteúdo servido pela Vercel:

```bash
python build_static.py
```

O resultado é escrito em `dist/`, incluindo páginas dos clubes de cada temporada, APIs JSON, `404.html`, `robots.txt` e `sitemap.xml`.

## Escudos dos clubes

Os arquivos recebidos da CBF ficam preservados, sem alterações, em `static/img/escudos/cbf/`. O site usa as versões de exibição em `static/img/escudos/normalizados/`, com fundo transparente, tela quadrada e margem proporcional para equilibrar formatos redondos, largos e verticais.

A normalização remove somente o fundo claro e neutro conectado às bordas. Áreas brancas internas, estrelas e demais elementos oficiais são mantidos. A arte não é recortada, esticada nem reamostrada durante o processo.

Para recriar os PNGs depois de substituir algum original da CBF:

```bash
pip install "Pillow>=12,<13"
python scripts/normalize_crests.py
```

O script gera novamente os PNGs de todos os JPGs da pasta. Os escudos de clubes de temporadas arquivadas precisam continuar lá. Não edite os arquivos normalizados manualmente.

## Dados e configuração

As variáveis disponíveis estão documentadas em `.env.example`. A fonte padrão é `DATA_SOURCE=cbf`; classificação, artilharia e calendário continuam atualizando sem token. Para usar football-data.org como fonte preferencial do calendário e dos placares, mantenha `FOOTBALL_DATA_TOKEN` apenas no servidor e em **Settings > Secrets and variables > Actions** — nunca no HTML ou no JavaScript enviado ao navegador.

A classificação de cada rodada não é gravada nem consultada: `historico.py` a calcula dos jogos, com pontos, vitórias, saldo, gols marcados e confronto direto. Os cartões, último critério da CBF, não estão nos dados; nesse caso raro vale a ordem da classificação oficial. Jogos adiados contam na rodada de origem.

O painel informa quando os dados mudaram pela última vez e avisa "Resultados podem estar atrasados" se uma partida começou há mais de quatro horas e segue sem desfecho. Com o campeonato encerrado, não há aviso. A coleta preserva a agenda anterior se a nova resposta perder jogos ou resultados confirmados.

Uma falha da fonte de dados nunca sobrescreve o dataset válido existente. Nas execuções de horário de jogo ela gera apenas um aviso, porque a próxima tentativa vem em 30 minutos. Na verificação diária e nas execuções manuais (`workflow_dispatch`), o workflow falha para que o problema apareça.

Sem `--temporada`, `python atualizar_dados.py` continua a temporada registrada em `data/brasileirao.json`, mesmo depois da virada do ano.

## Observações técnicas

- A aplicação é estática por escolha arquitetural: os dados são atualizados pelo GitHub Actions e publicados automaticamente pela Vercel.
- A CBF é usada como fonte principal; caso o formato da fonte mude, a rotina de coleta pode precisar de manutenção.
- Campos indisponíveis na fonte oficial não são inventados pela aplicação.

## Publicação na Vercel

1. Importe `lucasppinheiro/futebol-dashboard` no painel da Vercel.
2. Mantenha o diretório raiz como `.`; o `vercel.json` já define o build e a saída `dist`.
3. Use `main` como branch de produção.
4. Configure `SITE_ORIGIN` caso o domínio final seja diferente de `https://futebol-dashboard.vercel.app`.

Não é necessário cadastrar tokens na Vercel: a atualização ocorre no GitHub Actions e o JSON validado é versionado.

Nunca registre tokens no código, no histórico Git ou em arquivos versionados.
