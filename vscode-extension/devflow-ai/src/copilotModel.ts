import * as vscode from 'vscode';
import * as http from 'node:http';
import { randomBytes } from 'node:crypto';

const maxBytes = 131_072;
const modelPreferenceKey = 'devflow.copilotModelId';
const modelTimeoutMs = 120_000;

/** Only model requests cross this local connection; agents and tools stay in Python. */
export class CopilotModelConnector implements vscode.Disposable {
    private server?: http.Server;
    private model?: vscode.LanguageModelChat;
    private endpoint?: string;
    private readonly secret = randomBytes(32).toString('hex');
    private readonly pending = new Set<vscode.CancellationTokenSource>();
    private busy = false;
    private connecting = false;
    private disposed = false;
    private starting?: Promise<void>;

    constructor(private readonly preferences: vscode.Memento) {}

    start(): Promise<void> {
        this.starting ??= this.startServer().catch(error => {
            this.starting = undefined;
            throw error;
        });
        return this.starting;
    }

    get environment(): Record<string, string> {
        return this.endpoint ? {
            DEVFLOW_MODEL_ENDPOINT: this.endpoint,
            DEVFLOW_MODEL_TOKEN: this.secret
        } : {};
    }

    async connect(): Promise<boolean> {
        if (this.connecting || this.busy || this.disposed) {
            throw new Error('The model connector is busy or closed. Finish the active request before reconnecting.');
        }
        this.connecting = true;
        try {
            return await this.selectAndConnect();
        } finally {
            this.connecting = false;
        }
    }

    private async selectAndConnect(): Promise<boolean> {
        if (!vscode.workspace.isTrusted) {
            throw new Error('Trust this workspace before connecting a Copilot model.');
        }
        const models = await vscode.lm.selectChatModels({ vendor: 'copilot' });
        if (!models.length) {
            throw new Error('VS Code exposed no Copilot models to the extension API. Check Copilot sign-in and model access for this account.');
        }
        const selected = await vscode.window.showQuickPick(models.map(model => ({
            label: model.name, description: model.id, model
        })), { placeHolder: 'Choose the Copilot model used by DevFlow Python agents' });
        if (!selected) {
            return false;
        }
        // This user-initiated probe obtains model consent without sending project source.
        const reply = await this.generate(selected.model, 'Reply with exactly DEVFLOW_MODEL_OK.');
        if (reply.trim() !== 'DEVFLOW_MODEL_OK') {
            throw new Error('The selected model did not complete the connection test. No new connection was enabled.');
        }
        if (this.disposed || !vscode.workspace.isTrusted) {
            throw new Error('The workspace closed or lost trust during model setup.');
        }
        await this.start();
        this.model = selected.model;
        await this.preferences.update(modelPreferenceKey, selected.model.id);
        return true;
    }

    private async startServer(): Promise<void> {
        if (this.disposed || !vscode.workspace.isTrusted) {
            throw new Error('The model connector requires an open, trusted workspace.');
        }
        if (!this.server) {
            const server = http.createServer((request, response) => {
                void this.handle(request, response);
            });
            server.requestTimeout = 15_000;
            server.headersTimeout = 10_000;
            await new Promise<void>((resolve, reject) => {
                server.once('error', reject);
                server.listen(0, '127.0.0.1', () => {
                    server.off('error', reject);
                    resolve();
                });
            });
            if (this.disposed) {
                server.close();
                throw new Error('The model connector closed during setup.');
            }
            const address = server.address() as import('node:net').AddressInfo;
            this.server = server;
            this.endpoint = `http://127.0.0.1:${address.port}/generate`;
        }
    }

    private async generate(model: vscode.LanguageModelChat, prompt: string,
        cancellation = new vscode.CancellationTokenSource()): Promise<string> {
        this.pending.add(cancellation);
        const timer = setTimeout(() => cancellation.cancel(), modelTimeoutMs);
        let stop: vscode.Disposable | undefined;
        const cancelled = new Promise<never>((_resolve, reject) => {
            stop = cancellation.token.onCancellationRequested(() => {
                reject(new Error('Copilot model request was cancelled or timed out.'));
            });
            if (cancellation.token.isCancellationRequested) {
                reject(new Error('Copilot model request was cancelled.'));
            }
        });
        try {
            return await Promise.race([
                cancelled,
                this.readReply(model, prompt, cancellation.token)
            ]);
        } finally {
            clearTimeout(timer);
            stop?.dispose();
            this.pending.delete(cancellation);
            cancellation.cancel();
            cancellation.dispose();
        }
    }

    private async readReply(model: vscode.LanguageModelChat, prompt: string,
        token: vscode.CancellationToken): Promise<string> {
        const messages = [vscode.LanguageModelChatMessage.User(prompt)];
        const response = await model.sendRequest(messages, {
            justification: 'Run the DevFlow Python agent using its instructions and approved project evidence.'
        }, token);
        let text = '';
        for await (const part of response.stream) {
            if (token.isCancellationRequested) {
                throw new Error('Copilot model request was cancelled or timed out.');
            }
            if (part instanceof vscode.LanguageModelToolCallPart) {
                throw new Error('Copilot requested a tool instead of returning a completed analysis.');
            }
            // VS Code permits additional/unknown parts in this stream.
            // Match its text-only view without treating those parts as output.
            if (!(part instanceof vscode.LanguageModelTextPart)) {
                continue;
            }
            text += part.value;
            if (Buffer.byteLength(text, 'utf8') > maxBytes) {
                throw new Error('Copilot analysis exceeded the response size limit.');
            }
        }
        if (token.isCancellationRequested || !text.trim()) {
            throw new Error('Copilot returned no completed analysis.');
        }
        return text;
    }

    private async handle(request: http.IncomingMessage, response: http.ServerResponse): Promise<void> {
        const send = (status: number, body: object) => {
            if (!response.destroyed) {
                response.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
                response.end(JSON.stringify(body));
            }
        };
        if (request.headers.origin || request.headers.authorization !== `Bearer ${this.secret}`) {
            send(403, { error: 'Model connector access denied.' });
            return;
        }
        if (request.method !== 'POST' || request.url !== '/generate') {
            send(404, { error: 'Unknown model connector request.' });
            return;
        }
        if (!vscode.workspace.isTrusted || this.disposed) {
            send(503, { error: 'The model connector requires an open, trusted workspace.' });
            return;
        }
        if (this.busy || this.connecting) {
            send(409, { error: 'Another DevFlow model request is still running.' });
            return;
        }
        this.busy = true;
        const cancellation = new vscode.CancellationTokenSource();
        response.on('close', () => cancellation.cancel());
        try {
            const chunks: Buffer[] = [];
            let size = 0;
            for await (const chunk of request) {
                const buffer = Buffer.from(chunk);
                size += buffer.length;
                if (size > maxBytes) {
                    throw new Error('DevFlow model request exceeded the size limit.');
                }
                chunks.push(buffer);
            }
            const payload = JSON.parse(Buffer.concat(chunks).toString('utf8')) as { prompt?: unknown };
            if (typeof payload?.prompt !== 'string' || !payload.prompt.trim()) {
                throw new Error('DevFlow model request requires a prompt.');
            }
            // Resolve models only during an explicit agent request, not at startup.
            // VS Code remains responsible for model-access consent.
            if (!this.model) {
                const remembered = this.preferences.get<string>(modelPreferenceKey);
                const models = await vscode.lm.selectChatModels({ vendor: 'copilot' });
                this.model = remembered ? models.find(item => item.id === remembered) : models[0];
                if (!this.model) {
                    send(503, { error: 'No usable Copilot model is available. Run DevFlow AI: Connect Copilot Model to review model access.' });
                    return;
                }
            }
            const model = this.model;
            if (this.disposed || !vscode.workspace.isTrusted || cancellation.token.isCancellationRequested) {
                throw new Error('The model request was cancelled or the workspace closed.');
            }
            const content = await this.generate(model, payload.prompt, cancellation);
            await this.preferences.update(modelPreferenceKey, model.id);
            send(200, { content, model: model.id });
        } catch (error: unknown) {
            // Provider errors can contain prompts. Return a safe code, never raw error text.
            const code = error instanceof vscode.LanguageModelError ? error.code : 'Unknown';
            const safeCode = ['NoPermissions', 'NotFound', 'Blocked'].includes(code) ? code : 'Unknown';
            send(502, { error: `Copilot model request failed (${safeCode}). Run DevFlow AI: Connect Copilot Model to test access again.` });
        } finally {
            this.busy = false;
            cancellation.dispose();
        }
    }

    dispose(): void {
        this.disposed = true;
        for (const cancellation of this.pending) {
            cancellation.cancel();
        }
        this.model = undefined;
        this.endpoint = undefined;
        this.server?.close();
        this.server?.closeAllConnections();
    }
}
