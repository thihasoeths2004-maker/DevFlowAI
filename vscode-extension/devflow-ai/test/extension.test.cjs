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
    const commands = new Map();
    const values = new Map();
    const hooks = {};
    let provider;
    const disposable = { dispose() {} };
    class EventEmitter {
        listeners = [];
        event = listener => { this.listeners.push(listener); return disposable; };
        fire() { this.listeners.forEach(listener => listener()); }
        dispose() {}
    }
    const vscode = {
        EventEmitter,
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
        },
        lm: {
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
        workspaceState: { get: key => values.get(key), update: async (key, value) => values.set(key, value) },
    };
    const exports = {};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../out/extension.js'), 'utf8'), {
        exports, process,
        require: name => name === 'vscode' ? vscode : require(name),
    });
    exports.activate(context);
    return { root, python, state, context, provider, commands, hooks, folder };
}

test('registers MCP with the project separate from the DevFlow installation', t => {
    const h = activate(t);
    const [server] = h.provider.provideMcpServerDefinitions();
    assert.equal(server.command, h.python);
    assert.deepEqual(Array.from(server.args), ['-m', 'devflow.mcp_server']);
    assert.equal(server.cwd.fsPath, h.root);
    assert.equal(server.env.DEVFLOW_MCP_WORKSPACE, h.state.folders[0].uri.fsPath);
    assert.equal(server.env.DEVFLOW_INSTALLATION, h.root);
    assert.deepEqual([...h.commands.keys()], ['devflow-ai.selectProject']);
});

test('never starts a server in an untrusted workspace or without a local project', t => {
    const h = activate(t, { trusted: false });
    assert.equal(h.provider.provideMcpServerDefinitions().length, 0);
    h.state.trusted = true;
    h.state.folders = [{ uri: { scheme: 'vscode-remote', fsPath: '/remote' } }];
    assert.equal(h.provider.provideMcpServerDefinitions().length, 0);
});

test('multi-root workspaces require a selection and clear stale selections', async t => {
    const h = activate(t);
    h.state.folders.push(h.folder('second'));
    assert.equal(h.provider.provideMcpServerDefinitions().length, 0);
    h.state.pick = h.state.folders[1];
    await h.commands.get('devflow-ai.selectProject')();
    assert.equal(h.provider.provideMcpServerDefinitions()[0].env.DEVFLOW_MCP_WORKSPACE, h.state.pick.uri.fsPath);
    h.state.folders = [h.folder('third'), h.folder('fourth')];
    assert.equal(h.provider.provideMcpServerDefinitions().length, 0);
});

test('packaged extensions use a configured checkout and refresh on configuration changes', t => {
    const h = activate(t);
    h.context.extensionPath = path.join(h.root, 'installed-extension');
    assert.equal(h.provider.provideMcpServerDefinitions().length, 0);
    h.state.config.installationPath = h.root;
    assert.equal(h.provider.provideMcpServerDefinitions()[0].command, h.python);
    let changes = 0;
    h.provider.onDidChangeMcpServerDefinitions(() => changes++);
    h.hooks.config({ affectsConfiguration: name => name === 'devflow' });
    h.hooks.folders();
    assert.equal(changes, 2);
    h.state.config.pythonPath = 'relative/python';
    assert.equal(h.provider.provideMcpServerDefinitions().length, 0);
});
