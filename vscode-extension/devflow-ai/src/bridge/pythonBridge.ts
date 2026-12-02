
import * as vscode from 'vscode';
import {
    spawn,
    type ChildProcessWithoutNullStreams
} from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as readline from 'node:readline';

type JsonObject = Record<string, unknown>;

interface ModelResponseData {
    provider_id: string;
    content: string;
    model?: string;
    metadata?: Record<string, unknown>;
}

interface BridgeResponse {
    id: string;
    success: boolean;
    data?: ModelResponseData;
    error?: {
        code: string;
        message: string;
    };
}

// --------------------------------------------------
// JSON validation helpers
// --------------------------------------------------

function isObject(value: unknown): value is JsonObject {
    return typeof value === 'object'
        && value !== null
        && !Array.isArray(value);
}

function requireString(
    object: JsonObject,
    key: string
): string {
    const value = object[key];

    if (typeof value !== 'string' || !value.trim()) {
        throw new Error(`Invalid or missing field: ${key}`);
    }

    return value;
}

// --------------------------------------------------
// Bridge response writer
// --------------------------------------------------

function writeResponse(
    child: ChildProcessWithoutNullStreams,
    response: BridgeResponse
): Promise<void> {
    return new Promise((resolve, reject) => {
        child.stdin.write(
            JSON.stringify(response) + '\n',
            'utf8',
            error => {
                if (error) {
                    reject(error);
                } else {
                    resolve();
                }
            }
        );
    });
}

// --------------------------------------------------
// Handle model generation requests
// --------------------------------------------------

async function handleModelRequest(
    line: string,
    child: ChildProcessWithoutNullStreams,
    output: vscode.OutputChannel,
    selectedModel: vscode.LanguageModelChat
): Promise<void> {

    const root: unknown = JSON.parse(line);

    if (!isObject(root)) {
        throw new Error('Invalid bridge request.');
    }

    const requestId = requireString(root, 'id');

    try {
        if (root.type !== 'model.generate') {
            throw new Error('Unsupported bridge request type.');
        }

        const payload = root.payload;

        if (!isObject(payload)) {
            throw new Error('Invalid request payload.');
        }

        const request = payload.request;
        const profile = payload.profile;

        if (!isObject(request) || !isObject(profile)) {
            throw new Error('Invalid model request or profile.');
        }

        const providerId = requireString(profile, 'provider_id');

        if (providerId !== 'vscode-copilot') {
            throw new Error(
                `Unsupported provider: ${providerId}`
            );
        }

        const prompt = requireString(request, 'prompt');

        const systemMessage =
            typeof request.system_message === 'string'
                ? request.system_message
                : '';

        output.appendLine('');
        output.appendLine('--------------------------------------');
        output.appendLine(`Received Python request: ${requestId}`);
        output.appendLine(
            `Using Copilot model: ${selectedModel.name}`
        );
        output.appendLine('Sending request to Copilot...');

        const message = systemMessage
            ? `DevFlow AI instructions:\n${systemMessage}\n\nUser request:\n${prompt}`
            : prompt;

        const cancellation =
            new vscode.CancellationTokenSource();

        try {
            const response = await selectedModel.sendRequest(
                [
                    vscode.LanguageModelChatMessage.User(message)
                ],
                {
                    justification:
                        'DevFlow AI uses GitHub Copilot to power its software development agents.'
                },
                cancellation.token
            );

            let content = '';

            for await (const chunk of response.text) {
                content += chunk;
                output.append(chunk);
            }

            if (!content.trim()) {
                throw new Error(
                    'Copilot returned an empty response.'
                );
            }

            await writeResponse(child, {
                id: requestId,
                success: true,
                data: {
                    provider_id: 'vscode-copilot',
                    content,
                    model: selectedModel.name,
                    metadata: {
                        model_id: selectedModel.id,
                        vendor: selectedModel.vendor,
                        family: selectedModel.family
                    }
                }
            });

            output.appendLine('');
            output.appendLine(
                'Copilot response returned to Python.'
            );

        } finally {
            cancellation.dispose();
        }

    } catch (error: unknown) {
        const message = error instanceof Error
            ? error.message
            : String(error);

        const code = error instanceof vscode.LanguageModelError
            ? error.code
            : 'MODEL_REQUEST_FAILED';

        output.appendLine(`Request failed: ${message}`);

        await writeResponse(child, {
            id: requestId,
            success: false,
            error: {
                code,
                message
            }
        });
    }
}

// --------------------------------------------------
// Run the Python-Copilot bridge
// --------------------------------------------------

export async function runPythonCopilotBridge(
    workspaceRoot: string,
    output: vscode.OutputChannel,
    selectedModel: vscode.LanguageModelChat,
    pythonArguments: string[] = [
        '-m',
        'devflow.bridge_demo'
    ]
): Promise<void> {

    // Locate the Python virtual environment.
    const pythonPath = process.platform === 'win32'
        ? path.join(
            workspaceRoot,
            '.venv',
            'Scripts',
            'python.exe'
        )
        : path.join(
            workspaceRoot,
            '.venv',
            'bin',
            'python'
        );

    if (!fs.existsSync(pythonPath)) {
        throw new Error(
            `Python virtual environment not found: ${pythonPath}`
        );
    }

    output.appendLine(`Starting Python: ${pythonPath}`);

    // Start Python with explicit UTF-8 encoding.
    const child = spawn(
        pythonPath,
        [
            '-u',
            ...pythonArguments
        ],
        {
            cwd: workspaceRoot,
            windowsHide: true,
            stdio: ['pipe', 'pipe', 'pipe'],
            env: {
                ...process.env,
                PYTHONIOENCODING: 'utf-8',
                PYTHONUTF8: '1'
            }
        }
    );

    return new Promise<void>((resolve, reject) => {

        // Read JSON requests from Python stdout.
        const reader = readline.createInterface({
            input: child.stdout,
            crlfDelay: Infinity
        });

        let handledRequests = 0;
        let settled = false;

        // Sequential request queue.
        let requestQueue: Promise<void> = Promise.resolve();

        // ------------------------------------------
        // Handle bridge failure
        // ------------------------------------------

        const fail = (error: Error) => {
            if (settled) {
                return;
            }

            settled = true;

            reader.close();
            child.kill();

            reject(error);
        };

        // ------------------------------------------
        // Receive Python diagnostic output
        // ------------------------------------------

        child.stderr.on('data', (chunk: Buffer) => {
            output.append(chunk.toString('utf8'));
        });

        // ------------------------------------------
        // Handle process errors
        // ------------------------------------------

        child.on('error', (error: Error) => {
            fail(error);
        });

        // ------------------------------------------
        // Receive and queue Python requests
        // ------------------------------------------

        reader.on('line', line => {

            if (!line.trim() || settled) {
                return;
            }

            requestQueue = requestQueue
                .then(async () => {

                    if (settled) {
                        return;
                    }

                    await handleModelRequest(
                        line,
                        child,
                        output,
                        selectedModel
                    );

                    handledRequests++;

                    output.appendLine(
                        `Completed bridge request ${handledRequests}.`
                    );
                })
                .catch(error => {
                    fail(
                        error instanceof Error
                            ? error
                            : new Error(String(error))
                    );
                });
        });

        // ------------------------------------------
        // Handle Python process termination
        // ------------------------------------------

        child.on('close', (code, signal) => {

            reader.close();

            void requestQueue.then(() => {

                if (settled) {
                    return;
                }

                settled = true;

                if (code === 0 && handledRequests >= 1) {

                    output.appendLine('');
                    output.appendLine(
                        `Total requests handled: ${handledRequests}`
                    );

                    output.appendLine(
                        'Python bridge completed successfully.'
                    );

                    resolve();
                    return;
                }

                reject(
                    new Error(
                        `Python bridge exited unexpectedly. Code: ${code}, signal: ${signal ?? 'none'}`
                    )
                );
            });
        });
    });
}