'use strict';
// Editor features for the AMLT text notation (.amlt). Kept apart from extension.js so the
// AutomationML XML features and the text notation can evolve separately.
const vscode = require('vscode');
const path = require('path');
const fs = require('fs');
const amlt = require('./amlt');

function register(context, h) {
  const { run, cfg, diagnostics, output, notFound, SEVERITY, caex } = h;

  async function validate(doc, { reveal = false } = {}) {
    const file = doc.uri.fsPath;
    const cwd = path.dirname(file);
    const text = doc.getText();
    const check = await run(['xml', '--check', file], cwd);
    if (notFound(check)) return { errs: 0, summary: 'amlbridge not found' };
    const syntax = amlt.parseSyntaxErrors(check.stderr);
    if (syntax.length || check.code !== 0) {
      const items = syntax.map((e) => {
        const pos = new vscode.Position(e.line, e.col);
        const d = new vscode.Diagnostic(doc.getWordRangeAtPosition(pos, /"(?:[^"\\]|\\.)*"|[\w.]+|\S/) || new vscode.Range(pos, pos), e.message, vscode.DiagnosticSeverity.Error);
        d.source = 'amlt';
        return d;
      });
      if (!items.length) items.push(new vscode.Diagnostic(new vscode.Range(0, 0, 0, 0), check.stderr.trim() || 'cannot read file', vscode.DiagnosticSeverity.Error));
      diagnostics.set(doc.uri, items);
      if (reveal) vscode.commands.executeCommand('workbench.actions.view.problems');
      return { errs: items.length, summary: `${items.length} syntax error(s)` };
    }
    const res = await run(['validate', file], cwd);
    output.appendLine(`$ amlbridge validate ${file}`);
    output.append(res.stdout + res.stderr);
    const tree = amlt.outline(text);
    const items = [];
    for (const d of caex.parseDiagnostics(res.stdout + '\n' + res.stderr)) {
      if (d.severity === 'info' && !cfg().get('showInfo')) continue;
      let range = new vscode.Range(0, 0, 0, 0);
      const hit = d.sourceId && amlt.findById(text, d.sourceId, tree);
      if (hit) range = new vscode.Range(doc.positionAt(hit.start), doc.positionAt(hit.start + hit.length));
      const diag = new vscode.Diagnostic(range, d.message, SEVERITY[d.severity]);
      diag.code = d.code;
      diag.source = 'amlbridge';
      items.push(diag);
    }
    diagnostics.set(doc.uri, items);
    const errs = items.filter((x) => x.severity === vscode.DiagnosticSeverity.Error).length;
    if (!errs && cfg().get('amlt.syncXmlOnSave')) await writeXml(doc.uri, { quiet: true });
    return { errs, summary: (res.stdout.trim().split(/\r?\n/).pop() || '').replace(/^.*?: /, '') };
  }

  function sibling(uri, ext) {
    const p = uri.fsPath;
    return vscode.Uri.file(p.slice(0, p.length - path.extname(p).length) + ext);
  }

  async function writeXml(uri, { quiet = false } = {}) {
    const target = sibling(uri, '.aml');
    const res = await run(['xml', uri.fsPath, '-o', target.fsPath], path.dirname(uri.fsPath));
    if (notFound(res)) return;
    if (res.code !== 0) {
      output.append(res.stderr); output.show();
      if (!quiet) vscode.window.showErrorMessage('The text has errors; CAEX XML was not written. See Problems.');
      return;
    }
    if (!quiet) vscode.window.showInformationMessage(`Wrote ${path.basename(target.fsPath)} (CAEX XML).`);
  }

  async function openAsText(uri) {
    if (!uri || !uri.fsPath) {
      const ed = vscode.window.activeTextEditor;
      if (!ed || ed.document.languageId !== 'aml') return vscode.window.showWarningMessage('Open an .aml file first.');
      await ed.document.save();
      uri = ed.document.uri;
    }
    const target = sibling(uri, '.amlt');
    if (fs.existsSync(target.fsPath)) {
      const c = await vscode.window.showWarningMessage(`${path.basename(target.fsPath)} exists. Replace it with a fresh conversion?`, 'Replace', 'Open existing');
      if (!c) return;
      if (c === 'Open existing') return vscode.window.showTextDocument(target, { viewColumn: vscode.ViewColumn.Beside });
    }
    const res = await run(['text', uri.fsPath, '-o', target.fsPath], path.dirname(uri.fsPath));
    if (notFound(res)) return;
    if (res.code !== 0) { output.append(res.stderr); output.show(); return; }
    vscode.window.showTextDocument(target, { viewColumn: vscode.ViewColumn.Beside });
  }

  class Outline {
    provideDocumentSymbols(doc) {
      const toSymbol = (n) => {
        const range = new vscode.Range(doc.positionAt(n.start), doc.positionAt(n.end || n.start + 1));
        const sel = new vscode.Range(doc.positionAt(n.nameStart), doc.positionAt(n.nameEnd || n.nameStart));
        const s = new vscode.DocumentSymbol(n.name || '?', n.detail || '', vscode.SymbolKind[n.kind] || vscode.SymbolKind.Object, range, range.contains(sel) ? sel : range);
        s.children = n.children.map(toSymbol);
        return s;
      };
      return amlt.outline(doc.getText()).map(toSymbol);
    }
  }

  // Go to definition / hover on link ends ("IO tags".S1_Start) and ids table keys.
  function resolve(doc, pos) {
    const line = doc.lineAt(pos.line).text;
    const r = amlt.refAt(line, pos.character);
    if (!r) return null;
    const { segs, ifaces } = amlt.parseKey(r.text);
    if (!segs.length) return null;
    const isLinkOrKey = /^\s*link\b/.test(line) || /=\s*"[0-9A-Za-z-]+"\s*$/.test(line);
    if (!isLinkOrKey) return null;
    const node = amlt.findByPath(amlt.outline(doc.getText()), segs, ifaces, true);
    if (!node) return null;
    return { node, range: new vscode.Range(pos.line, r.start, pos.line, r.end) };
  }

  context.subscriptions.push(
    vscode.commands.registerCommand('amlbridge.toText', openAsText),
    vscode.commands.registerCommand('amlbridge.toXml', async (uri) => {
      if (!uri || !uri.fsPath) {
        const ed = vscode.window.activeTextEditor;
        if (!ed || ed.document.languageId !== 'amlt') return vscode.window.showWarningMessage('Open an .amlt file first.');
        await ed.document.save();
        uri = ed.document.uri;
      }
      writeXml(uri);
    }),
    vscode.languages.registerDocumentSymbolProvider({ language: 'amlt' }, new Outline()),
    vscode.languages.registerDefinitionProvider({ language: 'amlt' }, {
      provideDefinition(doc, pos) {
        const hit = resolve(doc, pos);
        return hit && new vscode.Location(doc.uri, doc.positionAt(hit.node.nameStart));
      },
    }),
    vscode.languages.registerHoverProvider({ language: 'amlt' }, {
      provideHover(doc, pos) {
        const hit = resolve(doc, pos);
        if (!hit) return;
        const l = doc.lineAt(doc.positionAt(hit.node.nameStart).line).text.trim();
        return new vscode.Hover(new vscode.MarkdownString().appendCodeblock(l.length > 160 ? l.slice(0, 160) + ' …' : l, 'amlt'), hit.range);
      },
    })
  );
  return { validate };
}

module.exports = { register };
