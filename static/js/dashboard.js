(function () {
    'use strict';

    const CHAVE_FAVORITOS = 'favoritos';

    function lerFavoritos() {
        try {
            const salvos = JSON.parse(window.localStorage.getItem(CHAVE_FAVORITOS) || '[]');
            return new Set(Array.isArray(salvos) ? salvos : []);
        } catch {
            return new Set();
        }
    }

    function salvarFavoritos(favoritos) {
        try {
            window.localStorage.setItem(CHAVE_FAVORITOS, JSON.stringify([...favoritos]));
        } catch {
            // Sem armazenamento, a escolha vale ate fechar a pagina.
        }
    }

    function atualizarEndereco(mudancas) {
        const url = new URL(window.location.href);
        Object.entries(mudancas).forEach(([chave, valor]) => {
            if (valor === null) url.searchParams.delete(chave);
            else url.searchParams.set(chave, String(valor));
        });
        window.history.replaceState({}, '', `${url.pathname}${url.search}${url.hash}`);
    }

    function iniciarEscudos() {
        const trocar = (imagem) => {
            if (imagem.dataset.reserva || !window.escudoReserva) return;
            imagem.dataset.reserva = 'sim';
            imagem.src = window.escudoReserva;
        };
        document.addEventListener(
            'error',
            (evento) => evento.target instanceof HTMLImageElement && trocar(evento.target),
            true
        );
        document.querySelectorAll('img').forEach((imagem) => {
            if (imagem.complete && imagem.naturalWidth === 0 && imagem.currentSrc) trocar(imagem);
        });
    }

    function iniciarTemporadas() {
        const seletor = document.querySelector('[data-temporadas]');
        if (!seletor) return;
        document.addEventListener('click', (evento) => {
            if (!seletor.contains(evento.target)) seletor.open = false;
        });
        seletor.addEventListener('keydown', (evento) => {
            if (evento.key !== 'Escape' || !seletor.open) return;
            seletor.open = false;
            seletor.querySelector('summary').focus();
        });
    }

    function iniciarMenu() {
        const links = [...document.querySelectorAll('.menu a[href^="#"]')];
        const secoes = links.map((link) => document.querySelector(link.getAttribute('href'))).filter(Boolean);
        if (!secoes.length || !('IntersectionObserver' in window)) return;
        const visiveis = new Set();
        const marcar = () => {
            // Secoes lado a lado ficam visiveis juntas: vale a que a pessoa escolheu.
            const naTela = secoes.filter((secao) => visiveis.has(secao));
            const atual = naTela.find((secao) => `#${secao.id}` === window.location.hash) || naTela[0];
            links.forEach((link) => link.classList.toggle('is-atual', link.getAttribute('href') === `#${atual?.id}`));
        };
        window.addEventListener('hashchange', marcar);
        const observador = new IntersectionObserver(
            (entradas) => {
                entradas.forEach((entrada) => {
                    if (entrada.isIntersecting) visiveis.add(entrada.target);
                    else visiveis.delete(entrada.target);
                });
                marcar();
            },
            { rootMargin: '-20% 0px -65% 0px' }
        );
        secoes.forEach((secao) => observador.observe(secao));
    }

    function iniciarRodadas() {
        const secao = document.querySelector('[data-rodadas]');
        const regua = document.querySelector('[data-regua]');
        if (!secao || !regua) return null;
        const paineis = [...secao.querySelectorAll('[data-rodada]')];
        const opcoes = [...regua.querySelectorAll('input')];
        const setas = [...secao.querySelectorAll('[data-passo]')];
        const anuncio = secao.querySelector('[data-anuncio]');
        const total = paineis.length;
        const atual = Number(secao.dataset.rodadaAtual);
        let aberta = atual;

        function mostrar(rodada, { endereco = true, anunciar = false } = {}) {
            aberta = Math.min(Math.max(rodada, 1), total);
            paineis.forEach((painel) => {
                painel.hidden = Number(painel.dataset.rodada) !== aberta;
            });
            const opcao = opcoes[aberta - 1];
            opcao.checked = true;
            const coluna = opcao.parentElement;
            regua.scrollLeft = coluna.offsetLeft - regua.offsetLeft - (regua.clientWidth - coluna.offsetWidth) / 2;
            setas.forEach((seta) => {
                const destino = aberta + Number(seta.dataset.passo);
                seta.disabled = destino < 1 || destino > total;
            });
            if (endereco) atualizarEndereco({ rodada: aberta === atual ? null : aberta });
            if (anunciar) anuncio.textContent = opcao.getAttribute('aria-label');
        }

        regua.addEventListener('change', (evento) => mostrar(Number(evento.target.value)));
        setas.forEach((seta) =>
            seta.addEventListener('click', () => mostrar(aberta + Number(seta.dataset.passo), { anunciar: true }))
        );
        const pedida = Number(new URL(window.location.href).searchParams.get('rodada'));
        const valida = Number.isInteger(pedida) && pedida >= 1 && pedida <= total;
        mostrar(valida ? pedida : atual, { endereco: false });
        return { mostrar, rodadaAberta: () => aberta };
    }

    function iniciarTabela() {
        const tabela = document.querySelector('[data-tabela]');
        if (!tabela) return () => {};
        const corpo = tabela.tBodies[0];
        const filtros = [...document.querySelectorAll('[data-filtro]')];
        let filtro = 'todos';

        function filtrar() {
            [...corpo.rows].forEach((linha) => {
                linha.hidden =
                    filtro === 'favoritos'
                        ? !linha.classList.contains('is-favorito')
                        : filtro !== 'todos' && linha.dataset.zona !== filtro;
            });
            filtros.forEach((botao) => botao.setAttribute('aria-pressed', String(botao.dataset.filtro === filtro)));
        }

        filtros.forEach((botao) =>
            botao.addEventListener('click', () => {
                filtro = botao.dataset.filtro;
                filtrar();
            })
        );

        const cabecalhos = [...tabela.querySelectorAll('th[aria-sort]')];
        cabecalhos.forEach((cabecalho) => {
            const campo = cabecalho.firstElementChild.dataset.ordem;
            cabecalho.addEventListener('click', () => {
                const crescente = cabecalho.getAttribute('aria-sort') === 'descending';
                cabecalhos.forEach((outro) => outro.setAttribute('aria-sort', 'none'));
                cabecalho.setAttribute('aria-sort', crescente ? 'ascending' : 'descending');
                const sinal = crescente ? 1 : -1;
                // No empate vale a classificacao, no mesmo sentido escolhido.
                corpo.append(
                    ...[...corpo.rows].sort(
                        (a, b) =>
                            sinal * (Number(a.dataset[campo]) - Number(b.dataset[campo])) ||
                            -sinal * (Number(a.dataset.posicao) - Number(b.dataset.posicao))
                    )
                );
            });
        });

        return (haFavoritos) => {
            if (!haFavoritos && filtro === 'favoritos') filtro = 'todos';
            filtrar();
        };
    }

    function iniciarRolagem() {
        // Esmaece a borda direita enquanto houver colunas fora da tela.
        document.querySelectorAll('.rolagem').forEach((area) => {
            const medir = () =>
                area.classList.toggle('tem-mais', area.scrollWidth - area.clientWidth - area.scrollLeft > 4);
            area.addEventListener('scroll', medir, { passive: true });
            window.addEventListener('resize', medir);
            medir();
        });
    }

    function iniciarFavoritos(atualizarTabela) {
        const favoritos = lerFavoritos();
        const botoes = [...document.querySelectorAll('[data-favorito]')];
        const linhas = [...document.querySelectorAll('tr[data-sigla]')];
        const jogos = [...document.querySelectorAll('[data-clubes]')];
        const filtroDaTabela = document.querySelector('[data-filtro="favoritos"]');
        const filtroDosJogos = document.querySelector('[data-so-favoritos]');
        let soFavoritos = false;

        function pintar() {
            botoes.forEach((botao) => {
                const seguido = favoritos.has(botao.dataset.favorito);
                botao.setAttribute('aria-pressed', String(seguido));
                const rotulo = botao.querySelector('span');
                if (rotulo) rotulo.textContent = seguido ? 'Seguindo' : 'Seguir clube';
            });
            linhas.forEach((linha) => linha.classList.toggle('is-favorito', favoritos.has(linha.dataset.sigla)));
            // Clubes de outra temporada continuam salvos, mas nao contam nesta.
            const haFavoritos = linhas.some((linha) => linha.classList.contains('is-favorito'));
            if (!haFavoritos) soFavoritos = false;
            if (filtroDaTabela) filtroDaTabela.hidden = !haFavoritos;
            if (filtroDosJogos) {
                filtroDosJogos.hidden = !haFavoritos;
                filtroDosJogos.setAttribute('aria-pressed', String(soFavoritos));
            }
            jogos.forEach((jogo) => {
                const favorito = jogo.dataset.clubes.split(' ').some((sigla) => favoritos.has(sigla));
                jogo.classList.toggle('is-favorito', favorito);
                jogo.hidden = soFavoritos && !favorito;
            });
            document.querySelectorAll('.rodada h3').forEach((titulo) => {
                titulo.hidden = [...titulo.nextElementSibling.children].every((jogo) => jogo.hidden);
            });
            atualizarTabela(haFavoritos);
        }

        botoes.forEach((botao) =>
            botao.addEventListener('click', () => {
                const sigla = botao.dataset.favorito;
                if (!favoritos.delete(sigla)) favoritos.add(sigla);
                salvarFavoritos(favoritos);
                pintar();
            })
        );
        filtroDosJogos?.addEventListener('click', () => {
            soFavoritos = !soFavoritos;
            pintar();
        });
        pintar();
    }

    const METRICAS = [
        ['Pontos', 'pontos'],
        ['Vitórias', 'vitorias'],
        ['Gols marcados', 'gols_pro'],
        ['Gols sofridos', 'gols_contra', 'menor'],
        ['Aproveitamento', 'aproveitamento']
    ];

    function criar(tag, classe, texto) {
        const elemento = document.createElement(tag);
        if (classe) elemento.className = classe;
        if (texto !== undefined) elemento.textContent = texto;
        return elemento;
    }

    function linhaDoComparador(a, b, [rotulo, campo, melhorE]) {
        const maior = Math.max(a[campo], b[campo], 1);
        const vence = (x, y) => (melhorE === 'menor' ? x[campo] < y[campo] : x[campo] > y[campo]);
        const valor = (clube) => (campo === 'aproveitamento' ? `${Math.round(clube[campo])}%` : String(clube[campo]));
        const barra = (clube, outro) => {
            const elemento = criar('i', vence(clube, outro) ? 'is-melhor' : '');
            elemento.style.setProperty('--parte', `${(clube[campo] / maior) * 100}%`);
            return elemento;
        };
        const linha = criar('div', 'comparador-linha');
        linha.append(
            barra(a, b),
            criar('b', vence(a, b) ? 'is-melhor' : '', valor(a)),
            criar('span', '', rotulo),
            criar('b', vence(b, a) ? 'is-melhor' : '', valor(b)),
            barra(b, a)
        );
        return linha;
    }

    function iniciarComparador() {
        const secao = document.querySelector('[data-comparador]');
        if (!secao) return;
        const clubes = new Map(
            JSON.parse(secao.querySelector('[data-comparaveis]').textContent).map((clube) => [clube.sigla, clube])
        );
        const seletores = { a: secao.querySelector('[data-lado="a"]'), b: secao.querySelector('[data-lado="b"]') };
        const resultado = secao.querySelector('[data-resultado]');

        function comparar() {
            Object.entries(seletores).forEach(([lado, seletor]) => {
                secao.querySelector(`[data-escudo="${lado}"]`).src = clubes.get(seletor.value).escudo;
                const outro = seletores[lado === 'a' ? 'b' : 'a'].value;
                [...seletor.options].forEach((opcao) => {
                    opcao.disabled = opcao.value === outro;
                });
            });
            const [a, b] = [clubes.get(seletores.a.value), clubes.get(seletores.b.value)];
            resultado.replaceChildren(...METRICAS.map((metrica) => linhaDoComparador(a, b, metrica)));
        }

        const parametros = new URL(window.location.href).searchParams;
        const pedidos = [parametros.get('time1'), parametros.get('time2')];
        if (clubes.has(pedidos[0])) {
            if (pedidos[0] === seletores.b.value) seletores.b.value = seletores.a.value;
            seletores.a.value = pedidos[0];
        }
        if (clubes.has(pedidos[1]) && pedidos[1] !== seletores.a.value) seletores.b.value = pedidos[1];
        Object.values(seletores).forEach((seletor) =>
            seletor.addEventListener('change', () => {
                comparar();
                atualizarEndereco({ time1: seletores.a.value, time2: seletores.b.value });
            })
        );
        comparar();
    }

    function iniciarAvisoDeAtraso() {
        const aviso = document.querySelector('[data-prazo]');
        if (aviso && Date.now() >= Number(aviso.dataset.prazo)) aviso.hidden = false;
    }

    function iniciar() {
        iniciarEscudos();
        iniciarTemporadas();
        iniciarMenu();
        iniciarRodadas();
        iniciarFavoritos(iniciarTabela());
        iniciarRolagem();
        iniciarComparador();
        iniciarAvisoDeAtraso();
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar);
    else iniciar();
})();
