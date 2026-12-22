const { test, expect } = require('@playwright/test');
const AxeBuilder = require('@axe-core/playwright').default;

// global-setup.js: a porta padrao tem 2027 em andamento; esta, 2027 antes da estreia.
const PRE_TEMPORADA = 'http://127.0.0.1:5179';

test.beforeEach(async ({ page }) => {
    await page.route('https://fonts.googleapis.com/**', (route) =>
        route.fulfill({ contentType: 'text/css', body: '' })
    );
    await page.route('https://fonts.gstatic.com/**', (route) => route.fulfill({ body: '' }));
});

const telas = {
    desktop: { width: 1440, height: 900 },
    tablet: { width: 1024, height: 768 },
    celular: { width: 390, height: 844 },
    'celular pequeno': { width: 320, height: 568 }
};
const paginas = {
    'início em andamento': '/',
    'início encerrado': '/2026/',
    'início em pré-temporada': `${PRE_TEMPORADA}/`,
    'clube em andamento': '/time/NOV/',
    'clube encerrado': '/2026/time/BOT/',
    'clube em pré-temporada': `${PRE_TEMPORADA}/time/MIR/`,
    404: '/endereco-inexistente'
};

async function nomesCortados(page) {
    return page.evaluate(() => {
        const seletores = ['.jogo-clube span', '.t-clube a span', '.calendario a span', '.mandos a span'];
        const alvos = [...document.querySelectorAll(seletores.join())].filter((alvo) => alvo.offsetParent);
        const originais = alvos.map((alvo) => alvo.textContent);
        const cortados = new Set();
        // Os nomes mais longos do cadastro passam por todos os lugares, com a fonte reserva, que e mais larga.
        for (const nome of ['Novorizontino', 'Internacional', 'Chapecoense', 'Athletico-PR']) {
            alvos.forEach((alvo) => (alvo.textContent = nome));
            alvos.forEach((alvo) => {
                const caixa = alvo.getBoundingClientRect();
                const pai = alvo.parentElement.getBoundingClientRect();
                const vaza = caixa.left < pai.left - 1 || caixa.right > pai.right + 1;
                if (vaza || alvo.scrollWidth > alvo.clientWidth + 1) {
                    cortados.add(
                        `${nome} em ${alvo.closest('li, tr').className || alvo.closest('ol, table').className}`
                    );
                }
            });
        }
        alvos.forEach((alvo, indice) => (alvo.textContent = originais[indice]));
        return [...cortados];
    });
}

async function problemasDeAcessibilidade(page) {
    // As rodadas escondidas nao sao avaliadas; sem elas a varredura leva um terco do tempo.
    await page.evaluate(() => document.querySelectorAll('.rodada[hidden]').forEach((rodada) => rodada.remove()));
    const { violations } = await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
        .analyze();
    return violations.map(({ id, nodes }) => [id, nodes.slice(0, 3).map((node) => node.html)]);
}

for (const [nome, endereco] of Object.entries(paginas)) {
    test(`${nome}: nada vaza e nenhum nome é cortado em qualquer tela`, async ({ page }) => {
        const erros = [];
        page.on('pageerror', (erro) => erros.push(String(erro)));
        await page.goto(endereco);
        for (const [tela, tamanho] of Object.entries(telas)) {
            await page.setViewportSize(tamanho);
            const sobra = await page.evaluate(
                () => document.documentElement.scrollWidth - document.documentElement.clientWidth
            );
            expect(sobra, tela).toBeLessThanOrEqual(1);
            expect(await nomesCortados(page), tela).toEqual([]);
        }
        expect(erros).toEqual([]);
    });

    for (const tela of ['desktop', 'celular pequeno']) {
        test(`${nome} em ${tela} atende WCAG AA`, async ({ page }) => {
            await page.setViewportSize(telas[tela]);
            await page.goto(endereco);
            await expect(page.locator('h1')).toBeVisible();
            expect(await problemasDeAcessibilidade(page)).toEqual([]);
        });
    }
}

test('régua funciona por teclado e as setas acompanham', async ({ page }) => {
    await page.goto('/?rodada=20');
    await expect(page.getByRole('heading', { name: 'Rodada 20' })).toBeVisible();

    await page.locator('[data-regua] input:checked').focus();
    await page.keyboard.press('ArrowRight');
    await expect(page).toHaveURL(/rodada=21/);
    await expect(page.getByRole('heading', { name: 'Rodada 21' })).toBeVisible();

    await page.getByRole('button', { name: 'Próxima rodada' }).click();
    await expect(page.getByRole('radio', { name: /^Rodada 22,/ })).toBeChecked();
    await expect(page.locator('.rodada:visible')).toHaveCount(1);
});

test('régua rola até a rodada aberta no celular', async ({ page }) => {
    await page.setViewportSize(telas.celular);
    await page.goto('/2026/');
    await expect(page.locator('[data-regua] input[value="38"]')).toBeInViewport();
});

test('clubes seguidos valem para jogos, tabela, página do clube e outra temporada', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: 'Seguir Palmeiras' }).click();
    await page.locator('[data-filtro="favoritos"]').click();
    await expect(page.locator('tbody tr:visible')).toHaveCount(1);

    await page.locator('[data-so-favoritos]').click();
    await expect(page.locator('.jogo:visible')).toHaveCount(1);

    await page.goto('/2026/time/PAL/');
    await expect(page.getByRole('button', { name: 'Seguindo' })).toHaveAttribute('aria-pressed', 'true');
});

test('comparador guarda a escolha no endereço', async ({ page }) => {
    await page.goto('/time/PAL/');
    await page.getByRole('link', { name: 'Comparar com outro clube' }).click();
    await expect(page.getByLabel('Primeiro clube')).toHaveValue('PAL');

    await page.getByLabel('Segundo clube').selectOption('SAN');
    await expect(page).toHaveURL(/time1=PAL&time2=SAN#comparador$/);
    await page.reload();
    await expect(page.getByLabel('Segundo clube')).toHaveValue('SAN');
});

test('seletor troca de temporada e mantém o clube', async ({ page }) => {
    await page.goto('/time/PAL/');
    await page.locator('[data-temporadas] summary').click();
    await page.getByRole('link', { name: /2026 .+ campeão/ }).click();
    await expect(page).toHaveURL(/\/2026\/time\/PAL\/$/);

    await page.goto('/time/BOT/');
    await expect(page).toHaveURL(/\/2026\/time\/BOT\/$/);
});

for (const [tela, tamanho] of Object.entries(telas)) {
    test(`lista de temporadas fica por cima do menu em ${tela}`, async ({ page }) => {
        await page.setViewportSize(tamanho);
        for (const [origem, destino] of [
            ['/2026/', '/'],
            ['/2026/time/PAL/', '/time/PAL/'],
            ['/2026/time/BOT/', '/']
        ]) {
            await page.goto(origem);
            await page.locator('[data-temporadas] summary').click();
            const opcao = page.locator('[data-temporadas] a', { hasText: '2027' });
            const { x, y, width, height } = await opcao.boundingBox();
            // Clique no topo da opcao, onde o menu de duas linhas passava por cima.
            await page.mouse.click(x + width / 2, y + height / 4);
            await expect(page).toHaveURL(new RegExp(`:\\d+${destino}$`));
        }
    });
}

for (const [tela, tamanho] of Object.entries(telas)) {
    test(`comparador fica alinhado e o mapa não corta escudos em ${tela}`, async ({ page }) => {
        await page.setViewportSize(tamanho);
        await page.goto('/2026/');
        const desvios = await page.evaluate(() => {
            const caixa = (elemento) => elemento.getBoundingClientRect();
            const secao = caixa(document.querySelector('.comparador-linhas'));
            const centro = secao.left + secao.width / 2;
            return [...document.querySelectorAll('.comparador-linha')].flatMap((linha) => {
                const [barraA, a, rotulo, b, barraB] = [...linha.children].map(caixa);
                return [
                    Math.abs(rotulo.left + rotulo.width / 2 - centro),
                    Math.abs(centro - a.right - (b.left - centro)),
                    Math.abs(barraA.width - barraB.width),
                    ...[...linha.querySelectorAll('b')].map((valor) =>
                        Math.max(valor.scrollWidth - valor.clientWidth, 0)
                    )
                ];
            });
        });
        expect(desvios).toHaveLength(25);
        expect(Math.max(...desvios)).toBeLessThan(1);

        const foraDoMapa = await page.evaluate(() => {
            const area = document.querySelector('.mapa-area').getBoundingClientRect();
            return [...document.querySelectorAll('.mapa-area img')]
                .filter((escudo) => {
                    const { left, right, top, bottom } = escudo.getBoundingClientRect();
                    return left < area.left || right > area.right || top < area.top || bottom > area.bottom;
                })
                .map((escudo) => escudo.alt);
        });
        expect(foraDoMapa).toEqual([]);
    });
}

test('pré-temporada conta os dias e não inventa horário', async ({ page }) => {
    await page.goto(`${PRE_TEMPORADA}/`);
    await expect(page.locator('h1')).toHaveText(/^Faltam (29|30|31) dias para o Brasileirão 2027$/);
    await expect(page.locator('.rodada:visible')).not.toContainText(/\d{2}:\d{2}/);
    await expect(page.locator('.rodada:visible')).toContainText('Dias e horários dos jogos ainda serão confirmados.');
});

test('contagem chega à véspera, à estreia e some depois dela', async ({ page }) => {
    await page.goto(`${PRE_TEMPORADA}/`);
    const estreia = await page.locator('h1').getAttribute('data-estreia');
    for (const [deslocamento, texto] of [
        [-1, 'O Brasileirão 2027 começa amanhã'],
        [0, 'O Brasileirão 2027 começa hoje'],
        [1, 'Brasileirão 2027']
    ]) {
        // 23h em Brasilia ja e o dia seguinte em UTC.
        await page.clock.setFixedTime(new Date(Date.parse(`${estreia}T23:00:00-03:00`) + deslocamento * 864e5));
        await page.reload();
        await expect(page.locator('h1')).toHaveText(texto);
    }
});

test('menu marca a seção que está na tela', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 700 });
    await page.goto('/#desempenho');
    await expect(page.locator('.menu a[href="#desempenho"]')).toHaveClass(/is-atual/);
    await expect(page.locator('.menu .is-atual')).toHaveCount(1);
});
