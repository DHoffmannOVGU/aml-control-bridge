'use strict';
// Editor features for the AMLT text notation (.amlt). Kept apart from extension.js so the
// AutomationML XML features and the text notation can evolve separately.
const vscode = require('vscode');
const path = require('path');
const fs = require('fs');
const amlt = require('./amlt');

function register(context, h) {
  const { run, cfg, diagnostics, output, notFound, runValidators } = h;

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
    // Semantic checks come from the installed packs (for example the control pack's
    // "amlbridge validate"); the core itself only checks the syntax here.
    const tree = amlt.outline(text);
    const r = await runValidators(doc, (id) => {
      const hit = id && amlt.findById(text, id, tree);
      return hit && new vscode.Range(doc.positionAt(hit.start), doc.positionAt(hit.start + hit.length));
    });
    if (!r) return { errs: 0, summary: 'amlbridge not found' };
    diagnostics.set(doc.uri, r.items);
    const errs = r.items.filter((x) => x.severity === vscode.DiagnosticSeverity.Error).length;
    if (!errs && cfg().get('amlt.syncXmlOnSave')) await writeXml(doc.uri, { quiet: true });
    return { errs, summary: r.summary };
  }

  function sibling(uri, ext) {
    const p = uri.fsPath;
    return vscode.Uri.file(p.slice(0, p.length - path.extname(p).length) + ext);
  }

  async function writeXml(uri, { quiet = false } = {}) {
    const target = sibling(uri, '.aml');
    const args = ['xml', uri.fsPath, '-o', target.fsPath];
    if (!cfg().get('amlt.keepIdsOnSave')) args.push('--no-pin');
    const res = await run(args, path.dirname(uri.fsPath));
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

  // ---- element IDs: they live in the ids table keyed by path, so renames and moves need care.
  async function ids(doc, args) {
    const file = doc.uri.fsPath;
    const res = await run(['ids', ...args, file, '--stdin', '--json'], path.dirname(file), doc.getText());
    if (notFound(res)) return null;
    try { return JSON.parse(res.stdout); } catch (e) {
      output.append(res.stderr);
      return { error: res.stderr.trim() || 'amlbridge ids failed' };
    }
  }

  function textEdits(r) {
    return (r.edits || []).map((e) => vscode.TextEdit.replace(new vscode.Range(e.start, 0, e.end, 0), e.text));
  }

  function report(r) {
    for (const n of r.notes || []) output.appendLine(`ids: ${n}`);
    for (const p of r.problems || []) output.appendLine(`ids: line ${p.line}: ${p.message}`);
    const kept = (r.notes || []).filter((n) => n.startsWith('kept') || n.startsWith('removed') || n.startsWith('resolved'));
    if (kept.length) vscode.window.setStatusBarMessage(`AMLT: ${kept.join('; ')}`, 8000);
  }

  // On save: re-attach IDs of renamed or moved elements and pin the IDs of new ones.
  // Anything unclear is left alone and shows up as an error with quick fixes.
  function willSave(e) {
    const doc = e.document;
    if (doc.languageId !== 'amlt' || !cfg().get('amlt.keepIdsOnSave')) return;
    e.waitUntil(ids(doc, ['sync']).then((r) => {
      if (!r || r.error) return [];
      report(r);
      return textEdits(r);
    }));
  }

  async function syncIds(uri, opts = {}) {
    const ed = vscode.window.activeTextEditor;
    const doc = uri && uri.fsPath ? await vscode.workspace.openTextDocument(uri) : ed && ed.document;
    if (!doc || doc.languageId !== 'amlt') return vscode.window.showWarningMessage('Open an .amlt file first.');
    const r = await ids(doc, opts.dropDeleted ? ['sync', '--drop-deleted'] : ['sync']);
    if (!r) return;
    if (r.error) return vscode.window.showErrorMessage(r.error);
    report(r);
    if (r.changed) {
      const we = new vscode.WorkspaceEdit();
      we.set(doc.uri, textEdits(r));
      await vscode.workspace.applyEdit(we);
    }
    if ((r.problems || []).length) {
      vscode.window.showWarningMessage(`${r.problems.length} ID(s) need a decision: ${r.problems[0].message}`);
    } else if (!r.changed) {
      vscode.window.setStatusBarMessage('AMLT: element IDs are in sync', 4000);
    }
  }

  // Rename (F2) on an element or interface name: the ID stays, table keys and link ends follow.
  const renameProvider = {
    async prepareRename(doc, pos) {
      const r = await ids(doc, ['at', '--at', String(doc.offsetAt(pos))]);
      if (!r || !r.path) throw new Error('Put the cursor on the name of an element, interface or instance hierarchy.');
      return { range: new vscode.Range(r.start.line, r.start.character, r.end.line, r.end.character), placeholder: r.name };
    },
    async provideRenameEdits(doc, pos, newName) {
      const r = await ids(doc, ['rename', '--at', String(doc.offsetAt(pos)), newName]);
      if (!r) return null;
      if (r.error) throw new Error(r.error);
      report(r);
      const we = new vscode.WorkspaceEdit();
      we.set(doc.uri, textEdits(r));
      return we;
    },
  };

  const idFixes = {
    provideCodeActions(doc, range, ctx) {
      const out = [];
      for (const d of ctx.diagnostics) {
        for (const kind of amlt.idFixesFor(d.message)) {
          const a = new vscode.CodeAction(kind === 'keep' ? 'Keep the IDs of renamed or moved elements'
            : 'Remove the ids entries of deleted elements', vscode.CodeActionKind.QuickFix);
          a.command = { command: 'amlbridge.syncIds', title: a.title, arguments: [doc.uri, { dropDeleted: kind === 'drop' }] };
          a.diagnostics = [d];
          a.isPreferred = kind === 'keep';
          out.push(a);
        }
      }
      return out;
    },
  };

  context.subscriptions.push(
    vscode.workspace.onWillSaveTextDocument(willSave),
    vscode.commands.registerCommand('amlbridge.syncIds', syncIds),
    vscode.languages.registerRenameProvider({ language: 'amlt' }, renameProvider),
    vscode.languages.registerCodeActionsProvider({ language: 'amlt' }, idFixes, { providedCodeActionKinds: [vscode.CodeActionKind.QuickFix] }),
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
