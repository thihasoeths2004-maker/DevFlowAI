import * as vscode from 'vscode';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { CopilotModelConnector } from './copilotModel';

const providerId = 'devflow.projectTools';
const selectedProjectKey = 'devflow.selectedProject';

function installationPaths(extensionPath: string): { root: string; python: string } {
    const config = vscode.workspace.getConfiguration('devflow');
    const configuredRoot = config.get<string>('installationPath', '').trim();
    if (configuredRoot && !path.isAbsolute(configuredRoot)) {
        throw new Error('devflow.installationPath must be an absolute folder path.');
    }
    const root = configuredRoot || path.resolve(extensionPath, '..', '..');
    const configuredPython = config.get<string>('pythonPath', '').trim();
    const python = configuredPython || (process.platform === 'win32'
        ? path.join(root, '.venv', 'Scripts', 'python.exe')
        : path.join(root, '.venv', 'bin', 'python'));
    if (configuredPython && !path.isAbsolute(configuredPython)) {
        throw new Error('devflow.pythonPath must be an absolute interpreter path.');
    }
    if (!fs.existsSync(path.join(root, 'src', 'devflow', 'mcp_server.py'))
        || !fs.statSync(python, { throwIfNoEntry: false })?.isFile()) {
        throw new Error('Configure devflow.installationPath to your DevFlow checkout and install its Python dependencies. See the DevFlow AI README.');
    }
    return { root, python };
}

export function activate(context: vscode.ExtensionContext): void {
    const output = vscode.window.createOutputChannel('DevFlow AI');
    const changed = new vscode.EventEmitter<void>();
    const modelConnector = new CopilotModelConnector(context.globalState);
    context.subscriptions.push(output, changed, modelConnector);

    // Copilot calls Python tools through MCP; the connector handles model replies only.
    context.subscriptions.push(
        vscode.commands.registerCommand('devflow-ai.connectCopilotModel', async () => {
            try {
                if (await modelConnector.connect()) {
                    changed.fire();
                    output.appendLine('Copilot model connection tested and enabled for Python agents.');
                    await vscode.window.showInformationMessage('DevFlow model connected and saved. Python agents will use it automatically.');
                }
            } catch (error: unknown) {
                const message = error instanceof Error ? error.message : 'Unknown model connection error.';
                output.appendLine(`Copilot model connection failed: ${message}`);
                await vscode.window.showErrorMessage(message);
            }
        }),
        vscode.workspace.onDidChangeWorkspaceFolders(() => changed.fire()),
        vscode.workspace.onDidGrantWorkspaceTrust(() => changed.fire()),
        vscode.workspace.onDidChangeConfiguration(event => {
            if (event.affectsConfiguration('devflow')) {
                changed.fire();
            }
        }),
        vscode.commands.registerCommand('devflow-ai.selectProject', async () => {
            if (!vscode.workspace.isTrusted) {
                await vscode.window.showWarningMessage('Trust this workspace before selecting a DevFlow project.');
                return;
            }
            const folder = await vscode.window.showWorkspaceFolderPick({ placeHolder: 'Choose the project for DevFlow MCP tools' });
            if (folder?.uri.scheme === 'file') {
                await context.workspaceState.update(selectedProjectKey, folder.uri.fsPath);
                changed.fire();
                output.appendLine(`Selected project: ${folder.uri.fsPath}`);
            }
        }),
        vscode.lm.registerMcpServerDefinitionProvider(providerId, {
            onDidChangeMcpServerDefinitions: changed.event,
            async provideMcpServerDefinitions() {
                if (!vscode.workspace.isTrusted) {
                    return [];
                }
                const folders = (vscode.workspace.workspaceFolders ?? []).filter(folder => folder.uri.scheme === 'file');
                const selected = context.workspaceState.get<string>(selectedProjectKey);
                const folder = folders.length === 1 ? folders[0] : folders.find(item => item.uri.fsPath === selected);
                if (!folder) {
                    output.appendLine('Open a local project folder. For a multi-root workspace, run DevFlow AI: Select Project.');
                    return [];
                }
                try {
                    const { root, python } = installationPaths(context.extensionPath);
                    await modelConnector.start();
                    const server = new vscode.McpStdioServerDefinition(
                        'devflow-workflows', python,
                        ['-m', 'devflow.mcp_server'],
                        {
                            PYTHONPATH: path.join(root, 'src'),
                            PYTHONIOENCODING: 'utf-8',
                            PYTHONUTF8: '1',
                            DEVFLOW_INSTALLATION: root,
                            DEVFLOW_MCP_WORKSPACE: folder.uri.fsPath,
                            ...modelConnector.environment
                        }
                    );
                    server.cwd = vscode.Uri.file(root);
                    output.appendLine(`Configured DevFlow MCP for ${folder.uri.fsPath}`);
                    return [server];
                } catch (error: unknown) {
                    output.appendLine(`Could not configure DevFlow MCP: ${error instanceof Error ? error.message : String(error)}`);
                    return [];
                }
            }
        })
    );
}

export function deactivate(): void {}
