'use strict';
// AI assistants (ai-ext.js): the configuration files it writes, and that the server command it
// hands to the editor answers the MCP handshake. Needs amlbridge in the python3 on PATH.
const assert = require('assert');
const os = require('os');
const { spawn, execFileSync } = require('child_process');
const { serverCommand, mergeConfig, mergeAgents } = require('../ai-ext');

const s = serverCommand({ file: '/app/python/bin/python3', pre: ['-m', 'amlbridge'] }, '/models');
assert.deepStrictEqual(s, { command: '/app/python/bin/python3', args: ['-m', 'amlbridge', 'mcp', '--root', '/models'] });

// other servers in the file stay; ours is replaced
const old = JSON.stringify({ mcpServers: { other: { command: 'x' }, aml: { command: 'stale' } }, extra: 1 });
const merged = JSON.parse(mergeConfig(old, 'mcpServers', s));
assert.deepStrictEqual(merged.mcpServers.other, { command: 'x' });
assert.deepStrictEqual(merged.mcpServers.aml, s);
assert.strictEqual(merged.extra, 1);
assert.deepStrictEqual(JSON.parse(mergeConfig('', 'servers', s)).servers.aml.type, 'stdio');
assert.throws(() => mergeConfig('{ nope', 'mcpServers', s), /not valid JSON/);

// AGENTS.md: the guide goes between markers; text around it stays; a second run updates it
const a1 = mergeAgents('# My project\n\nOur rules.\n', 'GUIDE v1');
assert.ok(a1.startsWith('# My project\n\nOur rules.\n\n<!-- aml-workbench:guide -->\nGUIDE v1\n'));
const a2 = mergeAgents(a1 + '\nMore of ours.\n', 'GUIDE v2');
assert.ok(a2.includes('GUIDE v2') && !a2.includes('GUIDE v1') && a2.endsWith('More of ours.\n'));
assert.strictEqual(mergeAgents('', 'G'), '<!-- aml-workbench:guide -->\nG\n<!-- /aml-workbench:guide -->\n');

// the command answers initialize and lists the tools
const python = execFileSync('python3', ['-c', 'import sys; print(sys.executable)']).toString().trim();
const cmd = serverCommand({ file: python, pre: ['-m', 'amlbridge'] }, os.tmpdir());
const child = spawn(cmd.command, cmd.args, { stdio: ['pipe', 'pipe', 'ignore'] });
let out = '';
child.stdout.on('data', (d) => (out += d));
child.on('close', () => {
  const replies = out.trim().split('\n').map((l) => JSON.parse(l));
  assert.strictEqual(replies[0].result.serverInfo.name, 'amlbridge');
  assert.ok(replies[1].result.tools.some((t) => t.name === 'aml_edit'));
  console.log('ai: ok');
});
child.stdin.end([
  { jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'test', version: '0' } } },
  { jsonrpc: '2.0', method: 'notifications/initialized' },
  { jsonrpc: '2.0', id: 2, method: 'tools/list' },
].map((m) => JSON.stringify(m)).join('\n') + '\n');
