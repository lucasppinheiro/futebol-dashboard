const { JSDOM } = require('jsdom');
const fs = require('fs');
const path = require('path');

const dashboardJs = fs.readFileSync(path.resolve(__dirname, '../../static/js/dashboard.js'), 'utf-8');

const CLUBES = [
    { sigla: 'FLA', time: 'Flamengo', posicao: 1, pontos: 54, vitorias: 16, gols_pro: 51, gols_contra: 21 },
    { sigla: 'PAL', time: 'Palmeiras', posicao: 2, pontos: 53, vitorias: 16, gols_pro: 45, gols_contra: 20 },
    { sigla: 'SAN', time: 'Santos', posicao: 3, pontos: 30, vitorias: 8, gols_pro: 45, gols_contra: 40 }
].map((clube) => ({ ...clube, escudo: `/${clube.sigla}.png`, aproveitamento: clube.pontos / 0.81 }));

const JOGOS = { 1: ['FLA SAN'], 2: ['PAL FLA', 'SAN GRE'], 3: ['SAN PAL'] };

const opcoes = (selecionada) =>
    CLUBES.map(
        ({ sigla, time }) => `<option value="${sigla}"${sigla === selecionada ? ' selected' : ''}>${time}</option>`
    );

function abrir({ url = 'http://localhost/', prazo = Date.now() + 60_000, favoritos } = {}) {
    const dom = new JSDOM(
        `<!DOCTYPE html><body>
            <details data-temporadas open><summary>2027</summary></details>
            <nav class="menu"><a href="#rodada">Jogos</a><a href="#classificacao">Tabela</a></nav>
            <div data-regua>${[1, 2, 3]
                .map((n) => `<label><input type="radio" name="rodada" value="${n}" aria-label="Rodada ${n}"></label>`)
                .join('')}</div>
            <section id="rodada" data-rodadas data-rodada-atual="2">
                <button data-so-favoritos aria-pressed="false" hidden>Meus clubes</button>
                <button data-passo="-1"></button><button data-passo="1"></button>
                ${Object.entries(JOGOS)
                    .map(
                        ([n, jogos]) =>
                            `<div class="rodada" data-rodada="${n}">${jogos
                                .map((clubes) => `<h3>Dia</h3><ul><li data-clubes="${clubes}"></li></ul>`)
                                .join('')}</div>`
                    )
                    .join('')}
                <p data-anuncio></p>
            </section>
            <section id="classificacao">
                <p data-prazo="${prazo}" hidden></p>
                <button data-filtro="todos" aria-pressed="true"></button>
                <button data-filtro="libertadores" aria-pressed="false"></button>
                <button data-filtro="favoritos" aria-pressed="false" hidden></button>
                <div class="rolagem"><table data-tabela>
                    <thead><tr>
                        <th aria-sort="descending"><button data-ordem="pontos"></button></th>
                        <th aria-sort="none"><button data-ordem="gols_pro"></button></th>
                    </tr></thead>
                    <tbody>${CLUBES.map(
                        (clube) => `<tr data-sigla="${clube.sigla}" data-posicao="${clube.posicao}"
                            data-zona="${clube.posicao < 3 ? 'libertadores' : ''}" data-pontos="${clube.pontos}"
                            data-gols_pro="${clube.gols_pro}"><td><button data-favorito="${clube.sigla}"
                            aria-pressed="false"></button></td></tr>`
                    ).join('')}</tbody>
                </table></div>
            </section>
            <button id="seguir" data-favorito="PAL" aria-pressed="false"><span>Seguir clube</span></button>
            <section data-comparador>
                <img data-escudo="a"><select data-lado="a">${opcoes('FLA').join('')}</select>
                <img data-escudo="b"><select data-lado="b">${opcoes('PAL').join('')}</select>
                <div data-resultado></div>
                <script type="application/json" data-comparaveis>${JSON.stringify(CLUBES)}</script>
            </section>
        </body>`,
        { runScripts: 'outside-only', pretendToBeVisual: true, url }
    );
    if (favoritos !== undefined) dom.window.localStorage.setItem('favoritos', favoritos);
    dom.window.eval(dashboardJs);
    dom.window.document.dispatchEvent(new dom.window.Event('DOMContentLoaded'));
    const { document } = dom.window;
    return {
        window: dom.window,
        document,
        $: (seletor) => document.querySelector(seletor),
        $$: (seletor) => [...document.querySelectorAll(seletor)],
        clicar: (seletor) => document.querySelector(seletor).click(),
        escolher(seletor, valor) {
            const campo = document.querySelector(seletor);
            if (campo.type === 'radio') campo.checked = true;
            else campo.value = valor;
            campo.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
        },
        rodadasVisiveis: () =>
            [...document.querySelectorAll('.rodada')].filter((p) => !p.hidden).map((p) => p.dataset.rodada),
        linhas: () => [...document.querySelectorAll('tbody tr')].filter((l) => !l.hidden).map((l) => l.dataset.sigla)
    };
}

describe('rodadas', () => {
    test('abre na rodada atual sem mexer no endereço', () => {
        const pagina = abrir();
        expect(pagina.rodadasVisiveis()).toEqual(['2']);
        expect(pagina.$('[data-regua] input:checked').value).toBe('2');
        expect(pagina.window.location.search).toBe('');
    });

    test('abre na rodada pedida no endereço', () => {
        expect(abrir({ url: 'http://localhost/2026/?rodada=3' }).rodadasVisiveis()).toEqual(['3']);
    });

    test.each(['0', '4', '1.5', 'abc', ''])('rodada inválida (%s) abre a atual', (rodada) => {
        expect(abrir({ url: `http://localhost/?rodada=${rodada}` }).rodadasVisiveis()).toEqual(['2']);
    });

    test('régua troca os jogos e guarda a rodada no endereço', () => {
        const pagina = abrir({ url: 'http://localhost/2026/?time1=FLA' });
        pagina.escolher('[data-regua] input[value="1"]');
        expect(pagina.rodadasVisiveis()).toEqual(['1']);
        expect(pagina.window.location.pathname).toBe('/2026/');
        expect(pagina.window.location.search).toBe('?time1=FLA&rodada=1');

        pagina.escolher('[data-regua] input[value="2"]');
        expect(pagina.window.location.search).toBe('?time1=FLA');
    });

    test('setas param nas pontas e anunciam a rodada', () => {
        const pagina = abrir();
        pagina.clicar('[data-passo="1"]');
        expect(pagina.rodadasVisiveis()).toEqual(['3']);
        expect(pagina.$('[data-passo="1"]').disabled).toBe(true);
        expect(pagina.$('[data-passo="-1"]').disabled).toBe(false);
        expect(pagina.$('[data-anuncio]').textContent).toBe('Rodada 3');
    });
});

describe('tabela', () => {
    test('filtra por zona e volta para todos', () => {
        const pagina = abrir();
        pagina.clicar('[data-filtro="libertadores"]');
        expect(pagina.linhas()).toEqual(['FLA', 'PAL']);
        expect(pagina.$('[data-filtro="libertadores"]').getAttribute('aria-pressed')).toBe('true');
        expect(pagina.$('[data-filtro="todos"]').getAttribute('aria-pressed')).toBe('false');

        pagina.clicar('[data-filtro="todos"]');
        expect(pagina.linhas()).toEqual(['FLA', 'PAL', 'SAN']);
    });

    test('ordena nos dois sentidos e desempata pela classificação', () => {
        const pagina = abrir();
        pagina.clicar('[data-ordem="gols_pro"]');
        expect(pagina.linhas()).toEqual(['FLA', 'PAL', 'SAN']);
        pagina.clicar('[data-ordem="gols_pro"]');
        expect(pagina.linhas()).toEqual(['SAN', 'PAL', 'FLA']);
        expect(pagina.$$('th').map((th) => th.getAttribute('aria-sort'))).toEqual(['none', 'ascending']);

        pagina.clicar('[data-ordem="pontos"]');
        expect(pagina.linhas()).toEqual(['FLA', 'PAL', 'SAN']);
    });
});

describe('clubes seguidos', () => {
    test('seguir marca todos os botões do clube, os jogos e salva a escolha', () => {
        const pagina = abrir();
        expect(pagina.$('[data-so-favoritos]').hidden).toBe(true);

        pagina.clicar('#seguir');

        expect(pagina.$$('[data-favorito="PAL"]').map((b) => b.getAttribute('aria-pressed'))).toEqual(['true', 'true']);
        expect(pagina.$('#seguir span').textContent).toBe('Seguindo');
        expect(pagina.$$('li.is-favorito').map((jogo) => jogo.dataset.clubes)).toEqual(['PAL FLA', 'SAN PAL']);
        expect(pagina.$('[data-so-favoritos]').hidden).toBe(false);
        expect(JSON.parse(pagina.window.localStorage.getItem('favoritos'))).toEqual(['PAL']);
    });

    test('Meus clubes esconde os outros jogos e os dias que ficam vazios', () => {
        const pagina = abrir({ favoritos: '["PAL"]' });
        pagina.clicar('[data-so-favoritos]');
        const [dia1, dia2] = pagina.$$('[data-rodada="2"] h3');
        expect([dia1.hidden, dia2.hidden]).toEqual([false, true]);

        pagina.clicar('#seguir');
        expect(dia2.hidden).toBe(false);
        expect(pagina.$('[data-so-favoritos]').hidden).toBe(true);
    });

    test('deixar de seguir o último clube desfaz o filtro da tabela', () => {
        const pagina = abrir({ favoritos: '["PAL"]' });
        pagina.clicar('[data-filtro="favoritos"]');
        expect(pagina.linhas()).toEqual(['PAL']);

        pagina.clicar('#seguir');
        expect(pagina.linhas()).toEqual(['FLA', 'PAL', 'SAN']);
        expect(pagina.$('[data-filtro="favoritos"]').hidden).toBe(true);
    });

    test('clube que não disputa esta temporada continua salvo', () => {
        const pagina = abrir({ favoritos: '["BOT"]' });
        expect(pagina.$('[data-filtro="favoritos"]').hidden).toBe(true);
        pagina.clicar('#seguir');
        expect(JSON.parse(pagina.window.localStorage.getItem('favoritos'))).toEqual(['BOT', 'PAL']);
    });

    test.each(['{invalido', '{"a":1}', 'null'])('escolha salva ilegível (%s) não quebra a página', (favoritos) => {
        expect(abrir({ favoritos }).linhas()).toEqual(['FLA', 'PAL', 'SAN']);
    });
});

describe('comparador', () => {
    const lados = (pagina) => [pagina.$('[data-lado="a"]').value, pagina.$('[data-lado="b"]').value];
    const melhores = (pagina) =>
        pagina
            .$$('[data-resultado] > div')
            .map((linha) => [...linha.querySelectorAll('b')].map((b) => b.classList.contains('is-melhor')));

    test('começa com os dois primeiros e destaca o melhor de cada linha', () => {
        const pagina = abrir();
        expect(lados(pagina)).toEqual(['FLA', 'PAL']);
        // Vitorias empatadas nao tem melhor; menos gols sofridos e melhor.
        expect(melhores(pagina)).toEqual([
            [true, false],
            [false, false],
            [true, false],
            [false, true],
            [true, false]
        ]);
    });

    test('recupera a comparação compartilhada', () => {
        expect(lados(abrir({ url: 'http://localhost/?time1=SAN&time2=FLA#comparador' }))).toEqual(['SAN', 'FLA']);
    });

    test.each([
        ['time1=PAL', ['PAL', 'FLA']],
        ['time1=SAN', ['SAN', 'PAL']],
        ['time1=XXX&time2=YYY', ['FLA', 'PAL']],
        ['time1=SAN&time2=SAN', ['SAN', 'PAL']]
    ])('%s nunca compara um clube com ele mesmo', (busca, esperado) => {
        expect(lados(abrir({ url: `http://localhost/?${busca}` }))).toEqual(esperado);
    });

    test('trocar o clube atualiza escudo, endereço e opções disponíveis', () => {
        const pagina = abrir({ url: 'http://localhost/?rodada=3' });
        pagina.escolher('[data-lado="b"]', 'SAN');
        expect(pagina.$('[data-escudo="b"]').getAttribute('src')).toBe('/SAN.png');
        expect(pagina.window.location.search).toBe('?rodada=3&time1=FLA&time2=SAN');
        expect(pagina.$('[data-lado="a"] option[value="SAN"]').disabled).toBe(true);
        expect(pagina.$('[data-lado="a"] option[value="PAL"]').disabled).toBe(false);
    });
});

test('aviso de atraso aparece quando o prazo vence depois da publicação', () => {
    expect(abrir({ prazo: Date.now() + 60_000 }).$('[data-prazo]').hidden).toBe(true);
    expect(abrir({ prazo: Date.now() - 1 }).$('[data-prazo]').hidden).toBe(false);
});

test('seletor de temporadas fecha ao clicar fora e com Escape', () => {
    const pagina = abrir();
    const seletor = pagina.$('[data-temporadas]');
    pagina.document.body.click();
    expect(seletor.open).toBe(false);

    seletor.open = true;
    seletor.dispatchEvent(new pagina.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(seletor.open).toBe(false);
});

test('página sem rodadas, tabela nem comparador carrega sem erro', () => {
    const dom = new JSDOM('<!DOCTYPE html><body><h1>Bola fora</h1></body>', { runScripts: 'outside-only' });
    expect(() => {
        dom.window.eval(dashboardJs);
        dom.window.document.dispatchEvent(new dom.window.Event('DOMContentLoaded'));
    }).not.toThrow();
});
