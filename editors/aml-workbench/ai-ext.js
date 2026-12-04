// AI assistants: the AML tools of `amlbridge mcp` (read, check and edit models, look up library
// classes) for the assistants that run in the editor and for those that run next to it.
//
// * In the editor: one MCP server per workspace folder is registered with the editor's
//   language-model API (vscode.lm.registerMcpServerDefinitionProvider), so VS Code's chat
//   (agent mode) and Theia AI find the AML tools without any setup. Editors without that
//   API skip it.
// * Next to the editor: "AML: Connect an AI assistant..." writes the configuration files
//   that Claude Code (.mcp.json), Cursor (.cursor/mcp.json) and VS Code (.vscode/mcp.json)
//   read, and AGENTS.md with the guide for assistants (`amlbridge guide`), or copies the
//   configuration for any other MCP client.
//
// No model provider and no key ship with the editor: the assistant is the user's own.
// SPDX-License-Identifier: MIT
'use strict';
const fs = require('fs');
const path = require('path');

const PROVIDER_ID = 'amlWorkbench.mcp';
const SERVER = 'aml';

// The command line that starts the MCP server for one folder, from the amlbridge command the
// editor uses ({ file, pre }, see amlbridge-cmd.js).
function serverCommand(cmd, folder) {
  return { command: cmd.file, args: [...cmd.pre, 'mcp', '--root', folder] };
}

// Merges the server into an MCP configuration file's JSON text; other servers stay.
// key: "mcpServers" (Claude Code, Cursor, Claude Desktop) or "servers" (VS Code).
function mergeConfig(text, key, server, name = SERVER) {
  let data = {};
  if (text && text.trim()) {
    try {
      data = JSON.parse(text);
    } catch (e) {
      throw new Error(`it is not valid JSON (${e.message}); fix or remove it first`);
    }
  }
  if (typeof data !== 'object' || data === null || Array.isArray(data)) throw new Error('it is not a JSON object');
  const entry = key === 'servers' ? { type: 'stdio', ...server } : server;
  data[key] = { ...(data[key] || {}), [name]: entry };
  return JSON.stringify(data, null, 2) + '\n';
}

const AGENTS_START = '<!-- aml-workbench:guide -->';
const AGENTS_END = '<!-- /aml-workbench:guide -->';

// AGENTS.md with the guide between markers, so running the command again updates only that part.
function mergeAgents(text, guide) {
  const block = `${AGENTS_START}\n${guide.trim()}\n${AGENTS_END}\n`;
  if (!text || !text.trim()) return block;
  const a = text.indexOf(AGENTS_START);
  const b = text.indexOf(AGENTS_END);
  if (a >= 0 && b > a) return text.slice(0, a) + block + text.slice(b + AGENTS_END.length).replace(/^\n/, '');
  return text.replace(/\n*$/, '\n\n') + block;
}

const TARGETS = [
  { id: 'claude', label: 'Claude Code', detail: '.mcp.json in this folder (and CLAUDE.md pointing at AGENTS.md)', file: '.mcp.json', key: 'mcpServers' },
  { id: 'cursor', label: 'Cursor', detail: '.cursor/mcp.json in this folder', file: path.join('.cursor', 'mcp.json'), key: 'mcpServers' },
  { id: 'vscode', label: 'VS Code (file)', detail: '.vscode/mcp.json, for a VS Code without AML Workbench installed', file: path.join('.vscode', 'mcp.json'), key: 'servers' },
  { id: 'agents', label: 'Instructions for assistants', detail: 'AGENTS.md: the AMLT notation and the modeling rules', picked: true },
  { id: 'copy', label: 'Copy the configuration', detail: 'for Claude Desktop or any other MCP client' },
];

function register(context, { amlbridge, run, output }) {
  const vscode = require('vscode');
  const changed = new vscode.EventEmitter();
  context.subscriptions.push(changed);

  if (vscode.lm && typeof vscode.lm.registerMcpServerDefinitionProvider === 'function' && vscode.McpStdioServerDefinition) {
    try {
      context.subscriptions.push(
        vscode.lm.registerMcpServerDefinitionProvider(PROVIDER_ID, {
          onDidChangeMcpServerDefinitions: changed.event,
          provideMcpServerDefinitions: async () => {
            if (!vscode.workspace.getConfiguration('amlbridge').get('ai.mcpServer', true)) return [];
            const cmd = await amlbridge.command();
            const folders = vscode.workspace.workspaceFolders || [];
            return folders.map((f) => {
              const s = serverCommand(cmd, f.uri.fsPath);
              const label = folders.length > 1 ? `AML Workbench: ${f.name}` : 'AML Workbench';
              return new vscode.McpStdioServerDefinition(label, s.command, s.args, {}, context.extension?.packageJSON?.version);
            });
          },
        }),
        vscode.workspace.onDidChangeWorkspaceFolders(() => changed.fire()),
        vscode.workspace.onDidChangeConfiguration((e) => {
          if (e.affectsConfiguration('amlbridge.ai.mcpServer') || e.affectsConfiguration('amlbridge.path')) changed.fire();
        })
      );
    } catch (e) {
      output.appendLine(`AI assistants: the editor did not take the AML tools (${e.message})`);
    }
  }

  context.subscriptions.push(
    vscode.commands.registerCommand('amlbridge.ai.setup', async () => {
      const folders = vscode.workspace.workspaceFolders || [];
      let folder = folders[0];
      if (!folder) {
        vscode.window.showWarningMessage('Open a folder with your AML models first; the assistant works on that folder.');
        return;
      }
      if (folders.length > 1) {
        folder = await vscode.window.showWorkspaceFolderPick({ placeHolder: 'The folder the assistant works on' });
        if (!folder) return;
      }
      const picks = await vscode.window.showQuickPick(
        TARGETS.map((t) => ({ label: t.label, description: t.detail, picked: !!t.picked, target: t })),
        { canPickMany: true, title: 'Connect an AI assistant to the AML tools', placeHolder: 'What to set up in ' + folder.name }
      );
      if (!picks || !picks.length) return;
      const root = folder.uri.fsPath;
      const server = serverCommand(await amlbridge.command(), root);
      const wrote = [];
      try {
        for (const { target: t } of picks) {
          if (t.file) {
            const f = path.join(root, t.file);
            const old = fs.existsSync(f) ? fs.readFileSync(f, 'utf8') : '';
            let text;
            try {
              text = mergeConfig(old, t.key, server);
            } catch (e) {
              throw new Error(`${t.file}: ${e.message}`);
            }
            fs.mkdirSync(path.dirname(f), { recursive: true });
            fs.writeFileSync(f, text);
            wrote.push(t.file);
          }
          if (t.id === 'agents' || t.id === 'claude') {
            const res = await run(['guide'], root);
            if (res.code !== 0) throw new Error('amlbridge guide failed: ' + (res.stderr || res.err?.message || ''));
            const f = path.join(root, 'AGENTS.md');
            fs.writeFileSync(f, mergeAgents(fs.existsSync(f) ? fs.readFileSync(f, 'utf8') : '', res.stdout));
            if (!wrote.includes('AGENTS.md')) wrote.push('AGENTS.md');
          }
          if (t.id === 'claude') {
            const f = path.join(root, 'CLAUDE.md');
            const old = fs.existsSync(f) ? fs.readFileSync(f, 'utf8') : '';
            if (!old.includes('@AGENTS.md')) {
              fs.writeFileSync(f, (old ? old.replace(/\n*$/, '\n\n') : '') + '@AGENTS.md\n');
              wrote.push('CLAUDE.md');
            }
          }
          if (t.id === 'copy') {
            await vscode.env.clipboard.writeText(mergeConfig('', 'mcpServers', server));
          }
        }
      } catch (e) {
        vscode.window.showErrorMessage('Could not set up the assistant: ' + e.message);
        return;
      }
      const copied = picks.some((p) => p.target.id === 'copy');
      const msg = [wrote.length ? `Wrote ${wrote.join(', ')} in ${folder.name}.` : '', copied ? 'The MCP configuration is on the clipboard.' : '']
        .filter(Boolean).join(' ');
      output.appendLine(`AI assistants: ${msg} Server: ${server.command} ${server.args.join(' ')}`);
      const choice = await vscode.window.showInformationMessage(
        msg + ' The configuration names this computer\'s amlbridge, so keep it out of version control if others use other machines.',
        ...(wrote.includes('AGENTS.md') ? ['Open AGENTS.md'] : [])
      );
      if (choice) vscode.window.showTextDocument(vscode.Uri.file(path.join(root, 'AGENTS.md')));
    })
  );
}

module.exports = { register, serverCommand, mergeConfig, mergeAgents, PROVIDER_ID };
