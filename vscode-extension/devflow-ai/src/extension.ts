import * as vscode from 'vscode';
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as os from 'node:os';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';

import { runPythonCopilotBridge } from './bridge/pythonBridge';

// --------------------------------------------------
// DevFlow AI installation detection
// --------------------------------------------------

function getDevFlowInstallationRoot(extensionPath: string): string {
    const root = path.resolve(extensionPath, '..', '..');

    const pythonPath = devFlowPythonPath(root);

    if (
        !fs.existsSync(path.join(root, 'pyproject.toml')) ||
        !fs.existsSync(pythonPath)
    ) {
        throw new Error(
            'DevFlow AI installation is invalid. Could not find pyproject.toml or its Python virtual environment.'
        );
    }

    return root;
}

function devFlowPythonPath(root: string): string {
    return process.platform === 'win32'
        ? path.join(root, '.venv', 'Scripts', 'python.exe')
        : path.join(root, '.venv', 'bin', 'python');
}

function registerProjectMcpServer(context: vscode.ExtensionContext, output: vscode.OutputChannel): void {
    const definitionsChanged = new vscode.EventEmitter<void>();
    context.subscriptions.push(
        definitionsChanged,
        vscode.workspace.onDidChangeWorkspaceFolders(() => definitionsChanged.fire()),
        vscode.workspace.onDidGrantWorkspaceTrust(() => definitionsChanged.fire()),
        vscode.lm.registerMcpServerDefinitionProvider('devflow.projectTools', {
            onDidChangeMcpServerDefinitions: definitionsChanged.event,
            provideMcpServerDefinitions() {
                const folders = vscode.workspace.workspaceFolders ?? [];
                if (!vscode.workspace.isTrusted || folders.length !== 1 || folders[0].uri.scheme !== 'file') {
                    return [];
                }

                try {
                    const installation = getDevFlowInstallationRoot(context.extensionPath);
                    const sourceRoot = path.join(installation, 'src');
                    if (!fs.existsSync(path.join(sourceRoot, 'devflow', 'execution', 'github_actions_mcp.py'))) {
                        output.appendLine('DevFlow MCP server is missing. Install src/devflow/execution/github_actions_mcp.py.');
                        return [];
                    }

                    const server = new vscode.McpStdioServerDefinition(
                        'devflow-workflows',
                        devFlowPythonPath(installation),
                        ['-m', 'devflow.execution.github_actions_mcp'],
                        {
                            PYTHONPATH: sourceRoot,
                            DEVFLOW_MCP_WORKSPACE: folders[0].uri.fsPath
                        }
                    );
                    server.cwd = vscode.Uri.file(installation);
                    return [server];
                } catch (error: unknown) {
                    output.appendLine(`Could not configure DevFlow MCP: ${error instanceof Error ? error.message : String(error)}`);
                    return [];
                }
            }
        })
    );
}

interface ProjectAnalysisProfile {
    workspace?: string;
    codeIndex?: string;
}

function readProjectAnalysisProfile(
    installationRoot: string,
    targetWorkspace: string
): ProjectAnalysisProfile {
    const configPath = path.join(installationRoot, 'devflow-projects.json');
    if (!fs.existsSync(configPath)) {
        return {};
    }

    let content: unknown;
    try {
        content = JSON.parse(fs.readFileSync(configPath, 'utf8').replace(/^\uFEFF/, ''));
    } catch (error: unknown) {
        const message = error instanceof Error ? error.message : String(error);
        throw new Error(`Could not read ${configPath}. ${message}`);
    }

    const profiles = asObject(content);
    if (profiles !== content) {
        throw new Error(`${configPath} must be a JSON object keyed by absolute project folder paths.`);
    }

    const entry = Object.entries(profiles).find(([folder]) =>
        path.isAbsolute(folder) && path.relative(targetWorkspace, folder) === ''
    );
    if (!entry) {
        return {};
    }

    const profile = asObject(entry[1]);
    const { workspace, codeIndex } = profile;
    if (profile !== entry[1]
        || (workspace !== undefined && (typeof workspace !== 'string' || !workspace.trim()))
        || (codeIndex !== undefined && (typeof codeIndex !== 'string' || !codeIndex.trim()))) {
        throw new Error(`Invalid analysis profile for ${targetWorkspace}. Use non-empty path strings for workspace and codeIndex.`);
    }
    return { workspace, codeIndex };
}

function requirementAnalystArguments(
    installationRoot: string,
    targetWorkspace: string,
    prompt: string
): string[] {
    const profile = readProjectAnalysisProfile(installationRoot, targetWorkspace);
    const sourceRoot = fs.realpathSync(targetWorkspace);
    const workspace = profile.workspace === undefined
        ? sourceRoot
        : fs.realpathSync(path.resolve(sourceRoot, profile.workspace));
    const relativeWorkspace = path.relative(sourceRoot, workspace);
    if (relativeWorkspace === '..' || relativeWorkspace.startsWith(`..${path.sep}`)
        || path.isAbsolute(relativeWorkspace) || !fs.statSync(workspace).isDirectory()) {
        throw new Error(`Analysis workspace must be a folder inside the selected project: ${sourceRoot}`);
    }

    const codeIndex = profile.codeIndex === undefined ? undefined : path.resolve(installationRoot, profile.codeIndex);
    if (codeIndex && !fs.statSync(codeIndex, { throwIfNoEntry: false })?.isFile()) {
        throw new Error(`Code index file not found: ${codeIndex}`);
    }

    return [
        '-m',
        'devflow.run_agent',
        '--agent-id',
        'requirement-analyst',
        `--prompt=${prompt}`,
        '--workspace',
        workspace,
        ...(relativeWorkspace ? ['--source-root', sourceRoot] : []),
        ...(codeIndex ? ['--code-index', codeIndex] : [])
    ];
}

async function confirmSourceSharing(targetWorkspace: string): Promise<boolean> {
    const consent = await vscode.window.showWarningMessage(
        'DevFlow AI will inspect and send selected project source excerpts to GitHub Copilot.',
        {
            modal: true,
            detail:
                `Project: ${targetWorkspace}\n\n` +
                'DevFlow AI will inspect up to 12 source files, with a maximum of 50,000 characters of collected excerpts. ' +
                'Common sensitive files are excluded and basic secret-pattern redaction is applied, but this cannot guarantee that every secret is detected.\n\n' +
                'The selected excerpts, project metadata, and your requirement will be sent to your selected Copilot model. Review your project and organizational data-sharing policies before continuing.'
        },
        'Continue and send excerpts',
        'Cancel'
    );
    return consent === 'Continue and send excerpts';
}

const executeFile = promisify(execFile);

interface AnalysisInput {
    requirement: string;
}

interface WorkflowInspectionInput {
    scope?: 'local' | 'remote_default';
    remote?: string;
}

function registerNativeChatTools(
    context: vscode.ExtensionContext,
    output: vscode.OutputChannel
): void {
    context.subscriptions.push(
        vscode.lm.registerTool<AnalysisInput>('devflow_project_context', {
            prepareInvocation: () => ({
                invocationMessage: 'Reading DevFlow project context'
            }),
            async invoke({ input, tokenizationOptions }, token) {
                const requirement = input.requirement.trim();
                if (!requirement) {
                    return toolResult({ status: 'needs_input', message: 'Enter a requirement to analyze.' });
                }
                return runWorkspaceTool(context, token, async (installation, project) => {
                    if (!await confirmSourceSharing(project) || token.isCancellationRequested) {
                        return { status: 'cancelled', message: 'Source sharing was cancelled.' };
                    }

                    const directory = await fs.promises.mkdtemp(path.join(os.tmpdir(), 'devflow-context-'));
                    const contextFile = path.join(directory, 'project.json');
                    try {
                        await runLocalPython(installation, [
                            ...requirementAnalystArguments(installation, project, requirement),
                            '--context-file',
                            contextFile
                        ], output, token);
                        const evidence: unknown = JSON.parse(await fs.promises.readFile(contextFile, 'utf8'));
                        return fitChatEvidence(project, evidence, tokenizationOptions, token);
                    } finally {
                        try {
                            await fs.promises.rm(directory, { recursive: true, force: true, maxRetries: 2 });
                        } catch {
                            output.appendLine(`Could not remove temporary project evidence from ${directory}`);
                        }
                    }
                });
            }
        }),
        vscode.lm.registerTool<WorkflowInspectionInput>('devflow_workflow_files', {
            prepareInvocation: ({ input }) => ({
                invocationMessage: input.scope === 'remote_default'
                    ? 'Inspecting the GitHub default branch over SSH'
                    : 'Inspecting local GitHub workflow files'
            }),
            invoke({ input }, token) {
                return runWorkspaceTool(context, token, async (installation, project) => {
                    const remoteDefault = input.scope === 'remote_default';
                    const raw = await runLocalPython(installation, [
                        '-m', 'devflow.execution.github_actions',
                        '--workspace', project,
                        remoteDefault ? '--remote-default-ssh' : '--local-only',
                        ...(remoteDefault && input.remote ? [`--remote=${input.remote}`] : [])
                    ], output, token);
                    const inspection: unknown = JSON.parse(raw);
                    return { status: 'succeeded', project, inspection };
                });
            }
        })
    );
}

function asObject(value: unknown): Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value)
        ? value as Record<string, unknown>
        : {};
}

async function fitChatEvidence(
    project: string,
    evidence: unknown,
    budget: vscode.LanguageModelToolTokenizationOptions | undefined,
    token: vscode.CancellationToken
): Promise<unknown> {
    const report = asObject(evidence);
    const inspection = asObject(report.source_inspection);
    const records = Array.isArray(inspection.inspected_files) ? inspection.inspected_files : [];
    const files = records.map(asObject).flatMap(file =>
        typeof file.path === 'string' && typeof file.content === 'string' && file.content.trim()
            ? [{ path: file.path, content: file.content, truncated: file.truncated === true }]
            : []
    );
    if (!files.length) {
        return { status: 'needs_input', message: 'DevFlow found no source excerpts for this question.' };
    }

    const semantic = asObject(report.semantic_code_context);
    const symbols = Array.isArray(semantic.matched_symbols) ? semantic.matched_symbols.map(asObject) : [];
    const selected = files.slice(0, 6).map(file => {
        const header = `File: ${file.path}\n`;
        const content = file.content.startsWith(header) ? file.content.slice(header.length) : file.content;
        return { ...file, content, focus: methodExcerptStart(file.path, content, symbols) };
    });

    // The host may supply a tokenizer. Keep a byte limit for sessions that omit it.
    const maxResultBytes = 8_192;
    let excerptLimit = Math.floor(7_000 / selected.length);
    while (selected.length && !token.isCancellationRequested) {
        const excerpts = selected.map(file => {
            if (file.content.length <= excerptLimit) {
                return { path: file.path, content: file.content, truncated: file.truncated };
            }
            const end = file.focus + excerptLimit;
            const window = file.content.slice(file.focus, end);
            const lineEnd = end < file.content.length ? window.lastIndexOf('\n') : -1;
            return {
                path: file.path,
                content: lineEnd > 0 ? window.slice(0, lineEnd) : window,
                truncated: true
            };
        });
        const result = {
            status: 'succeeded',
            project,
            evidence: {
                source_inspection: {
                    inspected_files: excerpts,
                    files_omitted: files.length - excerpts.length
                }
            }
        };
        const serialized = JSON.stringify(result);
        if (Buffer.byteLength(serialized, 'utf8') <= maxResultBytes
            && (!budget || await budget.countTokens(serialized, token) <= budget.tokenBudget)) {
            return result;
        }

        if (excerptLimit > 256) {
            excerptLimit = Math.max(256, Math.floor(excerptLimit * 0.7));
        } else {
            selected.pop();
        }
    }
    return {
        status: 'needs_input',
        message: 'The current Chat budget is too small for these excerpts. Start a new Chat and retry.'
    };
}

function methodExcerptStart(
    filePath: string,
    content: string,
    symbols: Record<string, unknown>[]
): number {
    const normalizedPath = filePath.replaceAll('\\', '/').toLowerCase();
    for (const symbol of symbols) {
        if (typeof symbol.kind !== 'string' || symbol.kind.toLowerCase() !== 'method'
            || typeof symbol.file_path !== 'string'
            || typeof symbol.start_line !== 'number' || !Number.isSafeInteger(symbol.start_line)
            || symbol.start_line < 1) {
            continue;
        }
        const symbolPath = symbol.file_path.replaceAll('\\', '/').toLowerCase();
        if (symbolPath !== normalizedPath
            && !symbolPath.endsWith(`/${normalizedPath}`)
            && !normalizedPath.endsWith(`/${symbolPath}`)) {
            continue;
        }
        const match = new RegExp(`^L${symbol.start_line}:`, 'm').exec(content);
        if (match) {
            return match.index ?? 0;
        }
    }
    return 0;
}

async function runWorkspaceTool(
    context: vscode.ExtensionContext,
    token: vscode.CancellationToken,
    run: (installation: string, project: string) => Promise<unknown>
): Promise<vscode.LanguageModelToolResult> {
    const cancelled = () => toolResult({ status: 'cancelled', message: 'The request was cancelled.' });
    if (token.isCancellationRequested) {
        return cancelled();
    }

    try {
        const folders = vscode.workspace.workspaceFolders ?? [];
        if (!folders.length) {
            return toolResult({
                status: 'needs_input',
                message: 'Open the target project folder in this VS Code window, then send your request again.'
            });
        }
        const folder = folders.length === 1
            ? folders[0]
            : await vscode.window.showWorkspaceFolderPick({ placeHolder: 'Choose a target project from this workspace' });
        if (!folder || token.isCancellationRequested) {
            return cancelled();
        }
        if (folder.uri.scheme !== 'file') {
            return toolResult({ status: 'needs_input', message: 'Open a local project folder in this window.' });
        }
        const result = await run(getDevFlowInstallationRoot(context.extensionPath), folder.uri.fsPath);
        return token.isCancellationRequested ? cancelled() : toolResult(result);
    } catch (error: unknown) {
        return token.isCancellationRequested
            ? cancelled()
            : toolResult({ status: 'failed', message: error instanceof Error ? error.message : String(error) });
    }
}

function toolResult(result: unknown): vscode.LanguageModelToolResult {
    return new vscode.LanguageModelToolResult([
        new vscode.LanguageModelTextPart(JSON.stringify(result))
    ]);
}

async function runLocalPython(
    installation: string,
    args: string[],
    output: vscode.OutputChannel,
    token: vscode.CancellationToken
): Promise<string> {
    const controller = new AbortController();
    const subscription = token.onCancellationRequested(() => controller.abort());
    if (token.isCancellationRequested) {
        controller.abort();
    }

    try {
        const { stdout, stderr } = await executeFile(devFlowPythonPath(installation), args, {
            cwd: installation,
            encoding: 'utf8',
            windowsHide: true,
            signal: controller.signal,
            maxBuffer: 1024 * 1024
        });
        if (stderr.trim()) {
            output.appendLine(stderr.trim());
        }
        return stdout;
    } catch (error: unknown) {
        if (typeof error === 'object' && error !== null && 'stderr' in error
            && typeof error.stderr === 'string' && error.stderr.trim()) {
            output.appendLine(error.stderr.trim());
        }
        throw new Error('DevFlow Python could not complete the request. See DevFlow AI Bridge in Output.');
    } finally {
        subscription.dispose();
    }
}

// --------------------------------------------------
// Extension activation
// --------------------------------------------------

export function activate(context: vscode.ExtensionContext) {

    const output = vscode.window.createOutputChannel('DevFlow AI');

    const bridgeOutput = vscode.window.createOutputChannel(
        'DevFlow AI Bridge'
    );

    context.subscriptions.push(output, bridgeOutput);
    registerNativeChatTools(context, bridgeOutput);
    registerProjectMcpServer(context, bridgeOutput);

    // --------------------------------------------------
    // Command 1: Test direct Copilot connection
    // --------------------------------------------------

    const testCopilotCommand = vscode.commands.registerCommand(
        'devflow-ai.testCopilotConnection',
        async () => {
            try {
                const models = await vscode.lm.selectChatModels({
                    vendor: 'copilot'
                });

                if (models.length === 0) {
                    await vscode.window.showWarningMessage(
                        'No Copilot models found. Check your GitHub sign-in and Copilot access.'
                    );
                    return;
                }

                const selectedModel = await vscode.window.showQuickPick(
                    models.map(model => ({
                        label: model.name,
                        description: `${model.vendor} · ${model.family}`,
                        detail: `Model ID: ${model.id}`,
                        model
                    })),
                    {
                        placeHolder: 'Select a GitHub Copilot model'
                    }
                );

                if (!selectedModel) {
                    return;
                }

                output.clear();
                output.show(true);

                output.appendLine(
                    'DevFlow AI - Copilot Connection Test'
                );
                output.appendLine('------------------------------------');
                output.appendLine(
                    `Model: ${selectedModel.model.name}`
                );
                output.appendLine('Sending test request...\n');

                const cancellation =
                    new vscode.CancellationTokenSource();

                try {
                    const response = await selectedModel.model.sendRequest(
                        [
                            vscode.LanguageModelChatMessage.User(
                                'Reply with exactly: DevFlow AI successfully connected to GitHub Copilot!'
                            )
                        ],
                        {
                            justification:
                                'DevFlow AI uses GitHub Copilot to power its software development agents.'
                        },
                        cancellation.token
                    );

                    output.appendLine('Copilot response:');

                    let receivedText = '';

                    for await (const chunk of response.text) {
                        receivedText += chunk;
                        output.append(chunk);
                    }

                    if (!receivedText.trim()) {
                        throw new Error(
                            'The Copilot model returned an empty response.'
                        );
                    }

                    output.appendLine(
                        '\n\n------------------------------------'
                    );

                    output.appendLine(
                        'Connection test completed successfully.'
                    );

                    await vscode.window.showInformationMessage(
                        `DevFlow AI connected to ${selectedModel.model.name}!`
                    );

                } finally {
                    cancellation.dispose();
                }

            } catch (error: unknown) {
                if (error instanceof vscode.LanguageModelError) {
                    output.appendLine(
                        `Copilot API error (${error.code}): ${error.message}`
                    );

                    await vscode.window.showErrorMessage(
                        `Copilot request failed (${error.code}): ${error.message}`
                    );

                } else {
                    const message = error instanceof Error
                        ? error.message
                        : String(error);

                    output.appendLine(`Error: ${message}`);

                    await vscode.window.showErrorMessage(
                        `DevFlow AI: ${message}`
                    );
                }

                output.show(true);
            }
        }
    );

    // --------------------------------------------------
    // Command 2: Test Python-Copilot bridge
    // --------------------------------------------------

    const testPythonBridgeCommand = vscode.commands.registerCommand(
        'devflow-ai.testPythonCopilotBridge',
        async () => {
            try {
                // Find the DevFlow AI installation.
                const installationRoot = getDevFlowInstallationRoot(
                    context.extensionPath
                );

                bridgeOutput.clear();
                bridgeOutput.show(true);

                bridgeOutput.appendLine(
                    'DevFlow AI - Python/Copilot Bridge Test'
                );

                bridgeOutput.appendLine(
                    '--------------------------------------'
                );

                bridgeOutput.appendLine(
                    `Installation: ${installationRoot}`
                );

                bridgeOutput.appendLine(
                    'Discovering available Copilot models...'
                );

                const models = await vscode.lm.selectChatModels({
                    vendor: 'copilot'
                });

                if (models.length === 0) {
                    await vscode.window.showErrorMessage(
                        'No Copilot models available. Please check your GitHub Copilot access.'
                    );
                    return;
                }

                const selectedModel = await vscode.window.showQuickPick(
                    models.map(model => ({
                        label: model.name,
                        description: `${model.vendor} · ${model.family}`,
                        detail: `Model ID: ${model.id}`,
                        model
                    })),
                    {
                        placeHolder: 'Select a Copilot model for DevFlow AI'
                    }
                );

                if (!selectedModel) {
                    return;
                }

                bridgeOutput.appendLine(
                    `Selected model: ${selectedModel.model.name}`
                );

                bridgeOutput.appendLine(
                    'Starting Python bridge...\n'
                );

                await runPythonCopilotBridge(
                    installationRoot,
                    bridgeOutput,
                    selectedModel.model
                );

                bridgeOutput.appendLine(
                    '\nPython successfully received the Copilot response.'
                );

                await vscode.window.showInformationMessage(
                    'DevFlow AI: Python successfully received a Copilot response!'
                );

            } catch (error: unknown) {
                const message = error instanceof Error
                    ? error.message
                    : String(error);

                bridgeOutput.appendLine(
                    `Bridge failed: ${message}`
                );

                await vscode.window.showErrorMessage(
                    `DevFlow AI bridge failed: ${message}`
                );

                bridgeOutput.show(true);
            }
        }
    );

    // --------------------------------------------------
    // Command 3: Run Requirement Analyst
    // --------------------------------------------------

    const runRequirementAnalystCommand = vscode.commands.registerCommand(
        'devflow-ai.runRequirementAnalyst',
        async () => {
            try {
                // Locate the DevFlow AI installation.
                const installationRoot = getDevFlowInstallationRoot(
                    context.extensionPath
                );

                // Select the actual software project to analyze.
                const selectedWorkspace = await vscode.window.showOpenDialog({
                    canSelectFiles: false,
                    canSelectFolders: true,
                    canSelectMany: false,
                    openLabel: 'Select project to analyze',
                    title: 'Select the target software project'
                });

                if (!selectedWorkspace || selectedWorkspace.length === 0) {
                    return;
                }

                const targetWorkspace = selectedWorkspace[0].fsPath;

                // Ask the user for a requirement.
                const prompt = await vscode.window.showInputBox({
                    title: 'Requirement Analyst',
                    prompt: 'Describe the software requirement you want analyzed.',
                    placeHolder: 'Example: Add user authentication with email and password.',
                    ignoreFocusOut: true
                });

                if (!prompt?.trim()) {
                    return;
                }

                // Discover available Copilot models.
                const models = await vscode.lm.selectChatModels({
                    vendor: 'copilot'
                });

                if (models.length === 0) {
                    await vscode.window.showErrorMessage(
                        'No Copilot models available.'
                    );
                    return;
                }

                // Select the model before starting Python.
                const selectedModel = await vscode.window.showQuickPick(
                    models.map(model => ({
                        label: model.name,
                        description: `${model.vendor} · ${model.family}`,
                        model
                    })),
                    {
                        placeHolder: 'Select a Copilot model'
                    }
                );

                if (!selectedModel) {
                    return;
                }

                bridgeOutput.clear();
                bridgeOutput.show(true);

                bridgeOutput.appendLine(
                    'DevFlow AI - Requirement Analyst'
                );

                bridgeOutput.appendLine(
                    '--------------------------------------'
                );

                bridgeOutput.appendLine(
                    `Installation: ${installationRoot}`
                );

                bridgeOutput.appendLine(
                    `Target project: ${targetWorkspace}`
                );

                bridgeOutput.appendLine(
                    `Selected model: ${selectedModel.model.name}`
                );

                // Explicit permission before sending source excerpts.
                if (!await confirmSourceSharing(targetWorkspace)) {
                    bridgeOutput.appendLine(
                        'Execution cancelled: source-sharing permission was not granted.'
                    );
                    return;
                }

                bridgeOutput.appendLine(
                    '\nStarting Requirement Analyst...\n'
                );

                // Run Python from the DevFlow AI installation.
                // Analyze the separately selected target project.
                await runPythonCopilotBridge(
                    installationRoot,
                    bridgeOutput,
                    selectedModel.model,
                    requirementAnalystArguments(installationRoot, targetWorkspace, prompt)
                );

                await vscode.window.showInformationMessage(
                    'Requirement Analyst completed successfully!'
                );

            } catch (error: unknown) {
                const message = error instanceof Error
                    ? error.message
                    : String(error);

                bridgeOutput.appendLine(
                    `Requirement Analyst failed: ${message}`
                );

                bridgeOutput.show(true);

                await vscode.window.showErrorMessage(
                    `Requirement Analyst failed: ${message}`
                );
            }
        }
    );

    // --------------------------------------------------
    // Register commands
    // --------------------------------------------------

    context.subscriptions.push(
        testCopilotCommand,
        testPythonBridgeCommand,
        runRequirementAnalystCommand
    );
}

// --------------------------------------------------
// Extension deactivation
// --------------------------------------------------

export function deactivate() {}
