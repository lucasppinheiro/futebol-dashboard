const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync, spawn } = require('child_process');

const workspace = path.resolve(__dirname, '../..');
const python =
    process.env.PYTHON ||
    (process.platform === 'win32'
        ? path.join(workspace, '.venv', 'Scripts', 'python.exe')
        : path.join(workspace, '.venv', 'bin', 'python'));

// Um servidor por estado da temporada, com dados sinteticos relativos a hoje.
const SERVIDORES = { pre: 5179, andamento: 5180 };

async function esperarServidor(server, output, porta) {
    const deadline = Date.now() + 30_000;
    while (Date.now() < deadline) {
        if (server.exitCode !== null) {
            throw new Error(`Servidor Flask encerrou antes dos testes.\n${output.join('')}`);
        }
        try {
            const response = await fetch(`http://127.0.0.1:${porta}/api/health`);
            if (response.ok) return;
        } catch {
            // O processo ainda está inicializando.
        }
        await new Promise((resolve) => setTimeout(resolve, 100));
    }
    throw new Error(`Servidor Flask não respondeu em 30 segundos.\n${output.join('')}`);
}

async function encerrarServidor(server) {
    if (server.exitCode !== null) return;
    server.kill();
    await Promise.race([
        new Promise((resolve) => server.once('exit', resolve)),
        new Promise((resolve) => setTimeout(resolve, 1_000))
    ]);
    if (server.exitCode !== null) return;
    if (process.platform === 'win32') {
        try {
            execFileSync('taskkill', ['/pid', String(server.pid), '/T', '/F'], { stdio: 'ignore', windowsHide: true });
        } catch {
            // O sinal anterior já pode ter encerrado o processo antes do taskkill.
        }
    } else {
        server.kill('SIGKILL');
    }
}

async function iniciarServidor(estado, porta, diretorio) {
    const dados = path.join(diretorio, estado);
    execFileSync(python, ['-m', 'tests.fabrica', dados, estado], { cwd: workspace, windowsHide: true });
    const output = [];
    const server = spawn(python, ['app.py'], {
        cwd: workspace,
        env: {
            ...process.env,
            DATA_PATH: path.join(dados, 'brasileirao.json'),
            DATA_AUTO_REFRESH_HOURS: '0',
            FLASK_DEBUG: '0',
            FLASK_HOST: '127.0.0.1',
            FLASK_PORT: String(porta)
        },
        stdio: ['ignore', 'pipe', 'pipe'],
        windowsHide: true
    });
    server.stdout.on('data', (chunk) => output.push(chunk.toString()));
    server.stderr.on('data', (chunk) => output.push(chunk.toString()));
    try {
        await esperarServidor(server, output, porta);
    } catch (error) {
        await encerrarServidor(server);
        throw error;
    }
    return server;
}

module.exports = async () => {
    if (!fs.existsSync(python)) throw new Error(`Python do ambiente virtual não encontrado: ${python}`);
    const diretorio = fs.mkdtempSync(path.join(os.tmpdir(), 'brasileirao-e2e-'));
    const resultados = await Promise.allSettled(
        Object.entries(SERVIDORES).map(([estado, porta]) => iniciarServidor(estado, porta, diretorio))
    );
    const encerrar = async () => {
        await Promise.all(resultados.filter(({ value }) => value).map(({ value }) => encerrarServidor(value)));
        fs.rmSync(diretorio, { recursive: true, force: true });
    };
    const falha = resultados.find(({ status }) => status === 'rejected');
    if (falha) {
        await encerrar();
        throw falha.reason;
    }
    return encerrar;
};
