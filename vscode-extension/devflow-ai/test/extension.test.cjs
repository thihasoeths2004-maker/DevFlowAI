const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

function activate(t, options = {}) {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'devflow-extension-test-'));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const serverFile = path.join(root, 'src/devflow/mcp_server.py');
    const python = process.platform === 'win32'
        ? path.join(root, '.venv/Scripts/python.exe') : path.join(root, '.venv/bin/python');
    for (const file of [serverFile, python]) {
        fs.mkdirSync(path.dirname(file), { recursive: true });
        fs.writeFileSync(file, 'fixture');
    }
    const folder = name => ({ uri: { scheme: 'file', fsPath: path.join(root, name) } });
    const state = { trusted: true, folders: [folder('project')], config: {}, ...options };
    state.modelCalls = [];
    const commands = new Map();
    const values = new Map();
    const saved = options.saved ?? new Map();
    const hooks = {};
    let provider;
    const disposable = { dispose() {} };
    class EventEmitter {
        listeners = [];
        event = listener => { this.listeners.push(listener); return disposable; };
        fire() { this.listeners.forEach(listener => listener()); }
        dispose() {}
    }
    class CancellationTokenSource {
        listeners = [];
        token = {
            isCancellationRequested: false,
            onCancellationRequested: callback => {
                this.listeners.push(callback);
                return { dispose: () => { this.listeners = this.listeners.filter(item => item !== callback); } };
            },
        };
        cancel() {
            this.token.isCancellationRequested = true;
            this.listeners.forEach(listener => listener());
        }
        dispose() {}
    }
    class LanguageModelTextPart { constructor(value) { this.value = value; } }
    class LanguageModelToolCallPart {}
    const model = {
        id: 'available-model', name: 'Available Copilot model',
        async sendRequest(messages, options, token) {
            state.modelCalls.push({ messages, options, token });
            if (state.modelError) { throw state.modelError; }
            return { stream: (async function* () {
                if (state.hang) {
                    await new Promise(resolve => token.onCancellationRequested(resolve));
                    return;
                }
                if (state.nonText) { yield { tool: 'unexpected' }; return; }
                if (state.toolCall) { yield new LanguageModelToolCallPart(); return; }
                if (state.extraParts) { yield { kind: 'additional-data', value: 'must not enter answer' }; }
                const text = messages[0].content.includes('DEVFLOW_MODEL_OK')
                    ? 'DEVFLOW_MODEL_OK' : '{"summary":"Analyze login"}';
                yield new LanguageModelTextPart(text.slice(0, 5));
                if (state.extraParts) { yield { kind: 'additional-data' }; }
                yield new LanguageModelTextPart(text.slice(5));
            })() };
        },
    };
    const vscode = {
        EventEmitter,
        CancellationTokenSource,
        LanguageModelTextPart,
        LanguageModelToolCallPart,
        LanguageModelError: class extends Error {},
        LanguageModelChatMessage: { User: content => ({ role: 'user', content }) },
        Uri: { file: fsPath => ({ fsPath }) },
        McpStdioServerDefinition: class {
            constructor(label, command, args, env) { Object.assign(this, { label, command, args, env }); }
        },
        workspace: {
            get isTrusted() { return state.trusted; },
            get workspaceFolders() { return state.folders; },
            getConfiguration: () => ({ get: (key, fallback) => state.config[key] ?? fallback }),
            onDidChangeWorkspaceFolders: callback => { hooks.folders = callback; return disposable; },
            onDidGrantWorkspaceTrust: callback => { hooks.trust = callback; return disposable; },
            onDidChangeConfiguration: callback => { hooks.config = callback; return disposable; },
        },
        commands: { registerCommand: (name, callback) => { commands.set(name, callback); return disposable; } },
        window: {
            createOutputChannel: () => ({ appendLine() {}, dispose() {} }),
            showWorkspaceFolderPick: async () => state.pick,
            showWarningMessage: async () => {},
            showInformationMessage: async message => { state.info = message; },
            showErrorMessage: async message => { state.error = message; },
            showQuickPick: async items => state.cancelPick ? undefined : items[0],
        },
        lm: {
            selectChatModels: async selector => {
                assert.equal(selector.vendor, 'copilot');
                return state.noModels ? [] : [model];
            },
            registerMcpServerDefinitionProvider: (id, definition) => {
                assert.equal(id, 'devflow.projectTools');
                provider = definition;
                return disposable;
            },
            registerTool: () => { throw new Error('Native tools must not be registered'); },
        },
    };
    const context = {
        extensionPath: path.join(root, 'vscode-extension/devflow-ai'), subscriptions: [],
        globalState: { get: key => saved.get(key), update: async (key, value) => saved.set(key, value) },
        workspaceState: { get: key => values.get(key), update: async (key, value) => values.set(key, value) },
    };
    const exports = {};
    const connectorExports = {};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../out/copilotModel.js'), 'utf8'), {
        exports: connectorExports, Buffer, Error, setTimeout, clearTimeout,
        require: name => name === 'vscode' ? vscode : require(name),
    });
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../out/extension.js'), 'utf8'), {
        exports, process, Error,
        require: name => name === 'vscode' ? vscode : name === './copilotModel' ? connectorExports : require(name),
    });
    exports.activate(context);
    t.after(() => context.subscriptions.forEach(item => item.dispose()));
    return { root, python, state, context, provider, commands, hooks, folder };
}

test('registers MCP with the project separate from the DevFlow installation', async t => {
    const h = activate(t);
    const [server] = await h.provider.provideMcpServerDefinitions();
    assert.equal(server.command, h.python);
    assert.deepEqual(Array.from(server.args), ['-m', 'devflow.mcp_server']);
    assert.equal(server.cwd.fsPath, h.root);
    assert.equal(server.env.DEVFLOW_MCP_WORKSPACE, h.state.folders[0].uri.fsPath);
    assert.equal(server.env.DEVFLOW_INSTALLATION, h.root);
    assert.deepEqual([...h.commands.keys()], ['devflow-ai.connectCopilotModel', 'devflow-ai.selectProject']);
    assert.match(server.env.DEVFLOW_MODEL_ENDPOINT, /^http:\/\/127\.0\.0\.1:/);
    assert.equal(h.state.modelCalls.length, 0);
});

test('runs without selecting a model and restores the successful model after restart', async t => {
    const saved = new Map();
    for (let session = 0; session < 2; session++) {
        const h = activate(t, { saved, extraParts: true });
        const env = (await h.provider.provideMcpServerDefinitions())[0].env;
        assert.equal(h.state.modelCalls.length, 0);
        const response = await fetch(env.DEVFLOW_MODEL_ENDPOINT, {
            method: 'POST', headers: { Authorization: `Bearer ${env.DEVFLOW_MODEL_TOKEN}` },
            body: JSON.stringify({ prompt: 'Analyze login' }),
        });
        assert.equal(response.status, 200);
        assert.equal((await response.json()).model, 'available-model');
        assert.equal(saved.get('devflow.copilotModelId'), 'available-model');
        assert.equal(h.state.modelCalls.length, 1);
        h.context.subscriptions.forEach(item => item.dispose());
    }
});

test('does not substitute a different model when the remembered model is unavailable', async t => {
    const h = activate(t, { saved: new Map([['devflow.copilotModelId', 'removed-model']]) });
    const env = (await h.provider.provideMcpServerDefinitions())[0].env;
    const response = await fetch(env.DEVFLOW_MODEL_ENDPOINT, {
        method: 'POST', headers: { Authorization: `Bearer ${env.DEVFLOW_MODEL_TOKEN}` },
        body: JSON.stringify({ prompt: 'Analyze login' }),
    });
    assert.equal(response.status, 503);
    assert.equal(h.state.modelCalls.length, 0);
});

test('connects only after a real API request and forwards model text through authenticated HTTP', async t => {
    const h = activate(t);
    await h.commands.get('devflow-ai.connectCopilotModel')();
    assert.equal(h.state.error, undefined);
    assert.match(h.state.info, /connected and saved/);
    const env = (await h.provider.provideMcpServerDefinitions())[0].env;
    assert.match(env.DEVFLOW_MODEL_ENDPOINT, /^http:\/\/127\.0\.0\.1:\d+\/generate$/);
    const headers = { Authorization: `Bearer ${env.DEVFLOW_MODEL_TOKEN}`, 'Content-Type': 'application/json' };
    const post = extra => fetch(env.DEVFLOW_MODEL_ENDPOINT, {
        method: 'POST', headers: { ...headers, ...extra }, body: JSON.stringify({ prompt: 'Analyze login' }),
    });
    assert.equal((await post({ Authorization: 'Bearer wrong' })).status, 403);
    assert.equal((await post({ Origin: 'https://example.invalid' })).status, 403);
    assert.equal(h.state.modelCalls.length, 1); // Only the source-free connection probe.
    const response = await post();
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { model: 'available-model', content: '{"summary":"Analyze login"}' });
    assert.equal(h.state.modelCalls.length, 2);
    h.state.nonText = true;
    assert.equal((await post()).status, 502);
    h.state.nonText = false;
    h.state.modelError = new Error('secret provider payload');
    const failed = await post();
    assert.equal(failed.status, 502);
    assert.doesNotMatch(await failed.text(), /secret provider payload/);
    h.state.trusted = false;
    assert.equal((await post()).status, 503);
});

test('does not enable a connector for cancelled selection, no models, denied access, or untrusted workspace', async t => {
    for (const state of [{ cancelPick: true }, { noModels: true }, { modelError: new Error('Access denied') }, { trusted: false }]) {
        const h = activate(t, state);
        await h.commands.get('devflow-ai.connectCopilotModel')();
        const definitions = await h.provider.provideMcpServerDefinitions();
        assert.equal(h.state.info, undefined);
        if (!state.cancelPick) { assert.ok(h.state.error); }
    }
});

test('collects text across additional response parts for setup and agent requests', async t => {
    const h = activate(t, { extraParts: true });
    await h.commands.get('devflow-ai.connectCopilotModel')();
    assert.equal(h.state.error, undefined);
    assert.match(h.state.info, /DevFlow model connected/);
    const env = (await h.provider.provideMcpServerDefinitions())[0].env;
    const post = () => fetch(env.DEVFLOW_MODEL_ENDPOINT, {
        method: 'POST', headers: { Authorization: `Bearer ${env.DEVFLOW_MODEL_TOKEN}` },
        body: JSON.stringify({ prompt: 'Analyze login' }),
    });
    const response = await post();
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), {
        model: 'available-model', content: '{"summary":"Analyze login"}',
    });
    h.state.toolCall = true;
    assert.equal((await post()).status, 502);
});

test('does not enable the connector when the setup reply contains no text or requests a tool', async t => {
    for (const options of [{ nonText: true }, { toolCall: true }]) {
        const h = activate(t, options);
        await h.commands.get('devflow-ai.connectCopilotModel')();
        assert.ok(h.state.error);
        assert.equal(h.state.info, undefined);
    }
});

test('cancels an active model request when the Python client disconnects', async t => {
    const h = activate(t);
    await h.commands.get('devflow-ai.connectCopilotModel')();
    h.state.hang = true;
    const env = (await h.provider.provideMcpServerDefinitions())[0].env;
    const abort = new AbortController();
    const request = fetch(env.DEVFLOW_MODEL_ENDPOINT, {
        method: 'POST', signal: abort.signal,
        headers: { Authorization: `Bearer ${env.DEVFLOW_MODEL_TOKEN}` },
        body: JSON.stringify({ prompt: 'Analyze login' }),
    });
    const settled = request.catch(error => error);
    while (h.state.modelCalls.length < 2) { await new Promise(resolve => setTimeout(resolve, 5)); }
    const overlapping = await fetch(env.DEVFLOW_MODEL_ENDPOINT, {
        method: 'POST', headers: { Authorization: `Bearer ${env.DEVFLOW_MODEL_TOKEN}` },
        body: JSON.stringify({ prompt: 'Second request' }),
    });
    assert.equal(overlapping.status, 409);
    await h.commands.get('devflow-ai.connectCopilotModel')();
    assert.match(h.state.error, /busy or closed/);
    abort.abort();
    await settled;
    for (let i = 0; i < 100 && !h.state.modelCalls[1].token.isCancellationRequested; i++) {
        await new Promise(resolve => setTimeout(resolve, 5));
    }
    assert.equal(h.state.modelCalls[1].token.isCancellationRequested, true);
});

test('closing the extension cancels model work and removes the connection', async t => {
    const h = activate(t);
    await h.commands.get('devflow-ai.connectCopilotModel')();
    h.state.hang = true;
    const env = (await h.provider.provideMcpServerDefinitions())[0].env;
    const request = fetch(env.DEVFLOW_MODEL_ENDPOINT, {
        method: 'POST', headers: { Authorization: `Bearer ${env.DEVFLOW_MODEL_TOKEN}` },
        body: JSON.stringify({ prompt: 'Analyze login' }),
    }).catch(error => error);
    while (h.state.modelCalls.length < 2) { await new Promise(resolve => setTimeout(resolve, 5)); }
    h.context.subscriptions.forEach(item => item.dispose());
    await request;
    assert.equal(h.state.modelCalls[1].token.isCancellationRequested, true);
    assert.equal((await h.provider.provideMcpServerDefinitions())[0].env.DEVFLOW_MODEL_ENDPOINT, undefined);
});

test('never starts a server in an untrusted workspace or without a local project', async t => {
    const h = activate(t, { trusted: false });
    assert.equal((await h.provider.provideMcpServerDefinitions()).length, 0);
    h.state.trusted = true;
    h.state.folders = [{ uri: { scheme: 'vscode-remote', fsPath: '/remote' } }];
    assert.equal((await h.provider.provideMcpServerDefinitions()).length, 0);
});

test('multi-root workspaces require a selection and clear stale selections', async t => {
    const h = activate(t);
    h.state.folders.push(h.folder('second'));
    assert.equal((await h.provider.provideMcpServerDefinitions()).length, 0);
    h.state.pick = h.state.folders[1];
    await h.commands.get('devflow-ai.selectProject')();
    assert.equal((await h.provider.provideMcpServerDefinitions())[0].env.DEVFLOW_MCP_WORKSPACE, h.state.pick.uri.fsPath);
    h.state.folders = [h.folder('third'), h.folder('fourth')];
    assert.equal((await h.provider.provideMcpServerDefinitions()).length, 0);
});

test('packaged extensions use a configured checkout and refresh on configuration changes', async t => {
    const h = activate(t);
    h.context.extensionPath = path.join(h.root, 'installed-extension');
    assert.equal((await h.provider.provideMcpServerDefinitions()).length, 0);
    h.state.config.installationPath = h.root;
    assert.equal((await h.provider.provideMcpServerDefinitions())[0].command, h.python);
    let changes = 0;
    h.provider.onDidChangeMcpServerDefinitions(() => changes++);
    h.hooks.config({ affectsConfiguration: name => name === 'devflow' });
    h.hooks.folders();
    assert.equal(changes, 2);
    h.state.config.pythonPath = 'relative/python';
    assert.equal((await h.provider.provideMcpServerDefinitions()).length, 0);
});
