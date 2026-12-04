'use strict';
// Editor features for the AMLT text notation (.amlt). Kept apart from extension.js so the
// AutomationML XML features and the text notation can evolve separately.
const vscode = require('vscode');
const path = require('path');
const fs = require('fs');
const os = require('os');
const amlt = require('./amlt');
const complete = require('./amlt-complete');

function register(context, h) {
  const { run, cfg, diagnostics, output, notFound, runValidators } = h;

  async function validate(doc, { reveal = false } = {}) {
    const file = doc.uri.fsPath;
    const cwd = path.dirname(file);
    const text = doc.getText();
    // formulas are shown by the calculation pass below (all of them, not just the first error)
    const check = await run(['xml', '--check', '--no-calc', file], cwd);
    if (notFound(check)) return { errs: 0, summary: 'amlbridge not found' };
    const syntax = amlt.parseSyntaxErrors(check.stderr);
    // a model can span several files: errors in the other files of the project go there
    for (const u of elsewhere.get(key(doc)) || []) diagnostics.delete(u);
    elsewhere.delete(key(doc));
    if (syntax.length || check.code !== 0) {
      const items = [];
      for (const e of syntax) {
        const pos = new vscode.Position(e.line, e.col);
        const at = e.file ? path.resolve(cwd, e.file) : file;
        if (path.resolve(at) !== path.resolve(file)) {
          const u = vscode.Uri.file(at);
          const d = new vscode.Diagnostic(new vscode.Range(pos, pos), e.message, vscode.DiagnosticSeverity.Error);
          d.source = 'amlt';
          diagnostics.set(u, [d]);
          elsewhere.set(key(doc), [...(elsewhere.get(key(doc)) || []), u]);
          items.push(new vscode.Diagnostic(new vscode.Range(0, 0, 0, 0), `${path.relative(cwd, at)}:${e.line + 1}: ${e.message}`, vscode.DiagnosticSeverity.Error));
          continue;
        }
        const d = new vscode.Diagnostic(doc.getWordRangeAtPosition(pos, /"(?:[^"\\]|\\.)*"|[\w.]+|\S/) || new vscode.Range(pos, pos), e.message, vscode.DiagnosticSeverity.Error);
        d.source = 'amlt';
        items.push(d);
      }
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
    if (pendingSwap.has(uri.toString())) {
      if (!quiet) vscode.window.showWarningMessage('Two elements swapped names by typing; give the IDs back first (quick fix), then write the XML.');
      return;
    }
    // one CAEX file per project: next to the entry file, also when a part file is saved
    const target = sibling(vscode.Uri.file(await entryOf(uri.fsPath)), '.aml');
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

  // Export for other tools: one .aml that needs nothing beside it (libraries embedded,
  // instances complete, writer header). The .aml written on save stays as the text says.
  async function exportForTools(uri) {
    if (!uri || !uri.fsPath) {
      const ed = vscode.window.activeTextEditor;
      if (!ed || ed.document.languageId !== 'amlt') return vscode.window.showWarningMessage('Open an .amlt file first.');
      await ed.document.save();
      uri = ed.document.uri;
    }
    const entry = vscode.Uri.file(await entryOf(uri.fsPath));
    const base = path.basename(entry.fsPath, path.extname(entry.fsPath));
    const target = await vscode.window.showSaveDialog({
      defaultUri: vscode.Uri.file(path.join(path.dirname(entry.fsPath), `${base}.export.aml`)),
      filters: { 'AutomationML (CAEX)': ['aml'] },
      saveLabel: 'Export',
      title: 'Export for other tools (AutomationML Editor, vendor tools)',
    });
    if (!target) return;
    const res = await run(['xml', entry.fsPath, '--self-contained', '--no-pin', '-o', target.fsPath], path.dirname(entry.fsPath));
    if (notFound(res)) return;
    output.append(res.stderr);
    if (res.code !== 0) {
      output.show();
      return vscode.window.showErrorMessage('The text has errors; nothing was exported. See Problems.');
    }
    const warnings = res.stderr.split('\n').filter((l) => l.includes('warning:')).length;
    const msg = `Exported ${path.basename(target.fsPath)}: the libraries it uses are inside the file.`;
    if (warnings) {
      output.show();
      vscode.window.showWarningMessage(`${msg} ${warnings} librar${warnings === 1 ? 'y is' : 'ies are'} not installed; see the output.`);
    } else {
      vscode.window.showInformationMessage(msg);
    }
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

  // ---- multi-file models: 'element X from "x.amlt"' takes the body of X from x.amlt
  const elsewhere = new Map(); // document -> URIs of other project files that got its diagnostics

  async function entryOf(file) {
    if (!fs.existsSync(file)) return file;
    const text = fs.readFileSync(file, 'utf8');
    if (!amlt.partOf(text)) return file;
    const res = await run(['files', file, '--json'], path.dirname(file));
    try { return JSON.parse(res.stdout).entry || file; } catch (e) { return file; }
  }

  // edits that amlbridge made in other files of the project (line edits against those files)
  function otherEdits(we, r) {
    for (const o of r.others || []) {
      we.set(vscode.Uri.file(o.file), o.edits.map((e) => vscode.TextEdit.replace(new vscode.Range(e.start, 0, e.end, 0), e.text)));
    }
    return (r.others || []).length;
  }

  async function project(doc, args) {
    const file = doc.uri.fsPath;
    const res = await run([args[0], file, ...args.slice(1), '--stdin', '--json'], path.dirname(file), doc.getText());
    if (notFound(res)) return null;
    try { return JSON.parse(res.stdout); } catch (e) { return { error: res.stderr.trim() || `amlbridge ${args[0]} failed` }; }
  }

  // Refactorings: move the body of an element into a file of its own, and back.
  async function moveToFile(uri, offset) {
    const ed = vscode.window.activeTextEditor;
    const doc = uri && uri.fsPath ? await vscode.workspace.openTextDocument(uri) : ed && ed.document;
    if (!isAmlt(doc)) return vscode.window.showWarningMessage('Open an .amlt file first.');
    if (offset === undefined) offset = doc.offsetAt(ed.selection.active);
    const to = await vscode.window.showInputBox({
      prompt: 'New file for the body of this element (relative to this file)',
      placeHolder: 'empty: the element name in kebab case, next to this file',
    });
    if (to === undefined) return;
    const args = ['split', '--at', String(offset)];
    if (to.trim()) args.push('--to', to.trim());
    return applyChange(await project(doc, args));
  }

  async function inlineFile(uri, offset) {
    const ed = vscode.window.activeTextEditor;
    const doc = uri && uri.fsPath ? await vscode.workspace.openTextDocument(uri) : ed && ed.document;
    if (!isAmlt(doc)) return vscode.window.showWarningMessage('Open an .amlt file first.');
    if (offset === undefined) offset = doc.offsetAt(ed.selection.active);
    return applyChange(await project(doc, ['join', '--at', String(offset)]));
  }

  async function applyChange(r) {
    if (!r) return;
    if (r.error) return vscode.window.showErrorMessage(r.error);
    const we = new vscode.WorkspaceEdit();
    for (const f of r.files) {
      const u = vscode.Uri.file(f.file);
      if (f.new) {
        we.createFile(u, { ignoreIfExists: false });
        we.insert(u, new vscode.Position(0, 0), f.text);
      } else {
        const d = await vscode.workspace.openTextDocument(u);
        we.replace(u, new vscode.Range(d.positionAt(0), d.positionAt(d.getText().length)), f.text);
      }
    }
    for (const f of r.deleted || []) we.deleteFile(vscode.Uri.file(f));
    await vscode.workspace.applyEdit(we);
    for (const n of r.notes || []) output.appendLine(n);
    vscode.window.setStatusBarMessage(`AMLT: ${(r.notes || [])[0] || 'done'}`, 8000);
    const created = r.files.find((f) => f.new);
    if (created) vscode.window.showTextDocument(vscode.Uri.file(created.file), { viewColumn: vscode.ViewColumn.Beside, preview: false });
  }

  const refactors = {
    provideCodeActions(doc, range) {
      const line = doc.lineAt(range.start.line).text;
      const out = [];
      const offset = doc.offsetAt(range.start);
      if (amlt.isPartHead(line)) {
        const a = new vscode.CodeAction('Write the body back into this file', vscode.CodeActionKind.RefactorInline);
        a.command = { command: 'amlbridge.inlineFile', title: a.title, arguments: [doc.uri, offset] };
        out.push(a);
      } else if (amlt.isContainerHead(line)) {
        const a = new vscode.CodeAction('Move the body to a file of its own', vscode.CodeActionKind.RefactorExtract);
        a.command = { command: 'amlbridge.moveToFile', title: a.title, arguments: [doc.uri, offset] };
        out.push(a);
      }
      return out;
    },
  };

  // 'from "x.amlt"' and 'part of "y.amlt"' are links to the files
  const fileLinks = {
    provideDocumentLinks(doc) {
      return amlt.fileRefs(doc.getText()).map((r) => {
        const target = path.resolve(path.dirname(doc.uri.fsPath), r.file);
        const l = new vscode.DocumentLink(new vscode.Range(doc.positionAt(r.start), doc.positionAt(r.end)), vscode.Uri.file(target));
        l.tooltip = r.kind === 'part' ? 'Open the file that includes this one' : 'Open the file with the body';
        return l;
      });
    },
  };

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
  // base: per document, the text whose IDs are known to be right (the last clean save). Comparing
  // with it catches names typed over by hand, which would otherwise carry the IDs with them.
  const base = new Map();
  const pendingSwap = new Set();
  const names = vscode.languages.createDiagnosticCollection('amlt-names');
  const timers = new Map();
  const key = (doc) => doc.uri.toString();
  const isAmlt = (doc) => doc && doc.languageId === 'amlt';

  function remember(doc) {
    if (isAmlt(doc) && !base.has(key(doc)) && !doc.isDirty) base.set(key(doc), doc.getText());
  }

  async function ids(doc, args, { previous } = {}) {
    const file = doc.uri.fsPath;
    let tmp = null;
    if (previous !== undefined) {
      tmp = path.join(os.tmpdir(), `amlt-base-${process.pid}-${Date.now()}-${Math.random().toString(36).slice(2)}.amlt`);
      fs.writeFileSync(tmp, previous, 'utf8');
      args = [...args, '--previous', tmp];
    }
    try {
      // the file goes right after the action: 'rename' takes the new name as a positional argument
      const res = await run(['ids', args[0], file, ...args.slice(1), '--stdin', '--json'], path.dirname(file), doc.getText());
      if (notFound(res)) return null;
      try { return JSON.parse(res.stdout); } catch (e) {
        output.append(res.stderr);
        return { error: res.stderr.trim() || 'amlbridge ids failed' };
      }
    } finally {
      if (tmp) fs.unlink(tmp, () => {});
    }
  }

  function textEdits(r) {
    return (r.edits || []).map((e) => vscode.TextEdit.replace(new vscode.Range(e.start, 0, e.end, 0), e.text));
  }

  function report(r) {
    for (const n of r.notes || []) output.appendLine(`ids: ${n}`);
    for (const p of r.problems || []) output.appendLine(`ids: line ${p.line}: ${p.message}`);
    for (const p of r.warnings || []) output.appendLine(`ids: line ${p.line}: ${p.message}`);
    const kept = (r.notes || []).filter((n) => n.startsWith('kept') || n.startsWith('removed') || n.startsWith('resolved'));
    if (kept.length) vscode.window.setStatusBarMessage(`AMLT: ${kept.join('; ')}`, 8000);
  }

  // While typing: a name changed by hand gets a warning on the spot, with a quick fix.
  async function checkNames(doc) {
    if (!isAmlt(doc) || !cfg().get('amlt.keepIdsOnSave') || !base.has(key(doc))) return names.delete(doc.uri);
    const prev = base.get(key(doc));
    if (prev === doc.getText()) return names.delete(doc.uri);
    const r = await ids(doc, ['names'], { previous: prev });
    if (!r || r.error || !r.renames) return; // a half-typed file does not parse: keep what is shown
    names.set(doc.uri, r.renames.map((x) => {
      const d = new vscode.Diagnostic(new vscode.Range(x.start.line, x.start.character, x.end.line, x.end.character),
        amlt.typedRenameMessage(x.old, x.new), vscode.DiagnosticSeverity.Warning);
      d.source = 'amlt';
      d.code = 'typed-rename';
      return d;
    }));
  }

  function changed(e) {
    const doc = e.document;
    if (!isAmlt(doc)) return;
    clearTimeout(timers.get(key(doc)));
    timers.set(key(doc), setTimeout(() => checkNames(doc), 600));
    clearTimeout(calcTimers.get(key(doc)));
    calcTimers.set(key(doc), setTimeout(() => calculate(doc), 400));
  }

  // ---- calculations: results next to each formula while typing, errors in Problems
  const calcProblems = vscode.languages.createDiagnosticCollection('amlt-calc');
  const calcResults = new Map(); // document -> { hints, problems }
  const calcTimers = new Map();
  const hintsChanged = vscode.EventEmitter ? new vscode.EventEmitter() : null;

  async function calculate(doc) {
    if (!isAmlt(doc) || cfg().get('amlt.showResults') === false) return;
    const file = doc.uri.fsPath;
    const res = await run(['calc', file, '--stdin', '--json'], path.dirname(file), doc.getText());
    if (notFound(res)) return;
    let r;
    try { r = JSON.parse(res.stdout); } catch (e) { return; } // half-typed text does not parse: keep what is shown
    const view = amlt.calcView(r, file);
    calcResults.set(key(doc), view);
    calcProblems.set(doc.uri, view.problems.map((p) => {
      const d = new vscode.Diagnostic(new vscode.Range(p.range.start.line, p.range.start.character, p.range.end.line, p.range.end.character),
        p.message, p.severity === 'warning' ? vscode.DiagnosticSeverity.Warning : vscode.DiagnosticSeverity.Error);
      d.source = 'amlt calc';
      d.code = p.code;
      return d;
    }));
    if (hintsChanged) hintsChanged.fire();
    return view;
  }

  const inlayHints = {
    onDidChangeInlayHints: hintsChanged ? hintsChanged.event : undefined,
    provideInlayHints(doc, range) {
      const view = calcResults.get(key(doc));
      if (!view) return [];
      return view.hints.filter((h) => !range || (h.position.line >= range.start.line && h.position.line <= range.end.line)).map((h) => {
        const hint = new vscode.InlayHint(new vscode.Position(h.position.line, h.position.character), h.label);
        hint.paddingLeft = true;
        hint.tooltip = h.tooltip;
        return hint;
      });
    },
  };

  // On save: re-attach IDs of renamed or moved elements, pin the IDs of new ones, and catch
  // swapped names against the last clean save. Unclear cases are left alone and reported.
  function willSave(e) {
    const doc = e.document;
    if (!isAmlt(doc) || !cfg().get('amlt.keepIdsOnSave')) return;
    remember(doc);
    e.waitUntil(ids(doc, ['sync'], { previous: base.get(key(doc)) }).then((r) => {
      if (!r || r.error) return [];
      report(r);
      if (r.swaps) {
        pendingSwap.add(key(doc));
        const p = r.problems.find((x) => /swapped names/.test(x.message));
        vscode.window.showWarningMessage(`${p ? p.message.split(', so')[0] : 'Names were swapped'} by typing, so their IDs swapped too. The CAEX XML was not written.`,
          'Give the IDs back to the elements').then((c) => c && syncIds(doc.uri, { fixSwaps: true }));
      } else {
        pendingSwap.delete(key(doc));
      }
      // a part file keeps no IDs itself: they go into the entry's ids table
      const we = new vscode.WorkspaceEdit();
      if (otherEdits(we, r)) setTimeout(() => vscode.workspace.applyEdit(we), 0);
      return textEdits(r);
    }));
  }

  function saved(doc) {
    if (!isAmlt(doc)) return;
    if (!pendingSwap.has(key(doc))) base.set(key(doc), doc.getText());
    checkNames(doc);
  }

  async function syncIds(uri, opts = {}) {
    const ed = vscode.window.activeTextEditor;
    const doc = uri && uri.fsPath ? await vscode.workspace.openTextDocument(uri) : ed && ed.document;
    if (!isAmlt(doc)) return vscode.window.showWarningMessage('Open an .amlt file first.');
    const args = ['sync'];
    if (opts.dropDeleted) args.push('--drop-deleted');
    if (opts.fixSwaps) args.push('--fix-swaps');
    const r = await ids(doc, args, base.has(key(doc)) ? { previous: base.get(key(doc)) } : {});
    if (!r) return;
    if (r.error) return vscode.window.showErrorMessage(r.error);
    report(r);
    if (r.changed) {
      const we = new vscode.WorkspaceEdit();
      we.set(doc.uri, textEdits(r));
      otherEdits(we, r);
      await vscode.workspace.applyEdit(we);
    }
    if ((r.problems || []).length) {
      vscode.window.showWarningMessage(`${r.problems.length} ID(s) need a decision: ${r.problems[0].message}`);
    } else {
      // the IDs are right for this text now: compare later edits with it
      base.set(key(doc), doc.getText());
      pendingSwap.delete(key(doc));
      names.delete(doc.uri);
      if (!r.changed) vscode.window.setStatusBarMessage('AMLT: element IDs are in sync', 4000);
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
      // a proper rename is not a name typed over: unless typed renames are pending, the result is the new base
      const pending = (names.get(doc.uri) || []).length > 0;
      if (!pending && base.get(key(doc)) === doc.getText()) base.set(key(doc), amlt.applyLineEdits(doc.getText(), r.edits || []));
      const we = new vscode.WorkspaceEdit();
      we.set(doc.uri, textEdits(r));
      otherEdits(we, r);  // the ids table and link ends can be in other files of the project
      return we;
    },
  };

  const idFixes = {
    provideCodeActions(doc, range, ctx) {
      const out = [];
      for (const d of ctx.diagnostics) {
        const kinds = d.code === 'typed-rename' ? ['typed'] : amlt.idFixesFor(d.message);
        for (const kind of kinds) {
          const title = { keep: 'Keep the IDs of renamed or moved elements', drop: 'Remove the ids entries of deleted elements',
            typed: 'Keep the IDs with the elements (treat the typed names as renames)' }[kind];
          const a = new vscode.CodeAction(title, vscode.CodeActionKind.QuickFix);
          a.command = { command: 'amlbridge.syncIds', title, arguments: [doc.uri, { dropDeleted: kind === 'drop', fixSwaps: kind === 'typed' }] };
          a.diagnostics = [d];
          a.isPreferred = kind !== 'drop';
          out.push(a);
        }
        if (d.code === 'typed-rename') {
          const undo = new vscode.CodeAction('Learn more: why rename with F2', vscode.CodeActionKind.Empty);
          undo.command = { command: 'vscode.open', title: undo.title, arguments: [vscode.Uri.parse('https://github.com/DHoffmannOVGU/aml-control-bridge/blob/main/docs/amlt.md#element-ids-when-the-text-changes')] };
          out.push(undo);
        }
      }
      return out;
    },
  };

  // ---- completion: class names from the installed libraries and from this file
  const catalogues = new Map(); // folder -> { at, libs }
  async function catalogue(doc) {
    const dir = path.dirname(doc.uri.fsPath);
    const hit = catalogues.get(dir);
    if (hit && Date.now() - hit.at < 60000) return hit.libs;
    const res = await run(['libs', '--json', '--for', doc.uri.fsPath], dir);
    let libs = [];
    try { libs = JSON.parse(res.stdout); } catch (e) { /* amlbridge missing or old: local classes only */ }
    catalogues.set(dir, { at: Date.now(), libs });
    return libs;
  }

  function importTextEdit(doc, lib, name, kind) {
    const e = complete.importEdit(doc.getText(), lib, name, kind);
    if (e.append) return vscode.TextEdit.insert(new vscode.Position(e.line, e.column), e.append);
    return vscode.TextEdit.insert(new vscode.Position(e.line, 0), e.text);
  }

  const itemKind = (k) => {
    const K = vscode.CompletionItemKind;
    return { library: K.Module, unit: K.Class, role: K.Interface, interface: K.Field, keyword: K.Keyword }[k];
  };
  const completion = {
    async provideCompletionItems(doc, pos, token, cctx) {
      const line = doc.lineAt(pos.line).text.slice(0, pos.character);
      const before = doc.getText(new vscode.Range(new vscode.Position(0, 0), pos));
      const ctx = complete.context(line, before);
      if (!ctx || ctx.kind === 'top') return [];
      // a space only opens the list after "from", "import" and "supports", not while indenting
      if (cctx && cctx.triggerCharacter && ctx.kind === 'statement') return [];
      const list = complete.items(ctx, await catalogue(doc), doc.getText());
      return list.map((x) => {
        const it = new vscode.CompletionItem(x.label, itemKind(x.kind));
        it.detail = x.detail;
        it.sortText = x.sort + x.label;
        if (x.importFrom) it.additionalTextEdits = [importTextEdit(doc, x.importFrom, x.label, x.importKind)];
        if (x.kind !== 'keyword' && x.kind !== 'library' && ctx.kind === 'statement') it.insertText = new vscode.SnippetString(`${x.label} \${1:Name}`);
        return it;
      });
    },
  };

  // Quick fixes for unknown types: add the import the message names, or take a close match.
  const typeFixes = {
    provideCodeActions(doc, range, ctx) {
      const out = [];
      for (const d of ctx.diagnostics) {
        const fix = complete.importFix(d.message);
        if (fix) {
          const a = new vscode.CodeAction(`Add: from ${fix.lib} import ${fix.kind ? fix.kind + ' ' : ''}${fix.name}`, vscode.CodeActionKind.QuickFix);
          a.edit = new vscode.WorkspaceEdit();
          a.edit.set(doc.uri, [importTextEdit(doc, fix.lib, fix.name, fix.kind)]);
          a.diagnostics = [d];
          a.isPreferred = true;
          out.push(a);
        }
        for (const name of complete.didYouMean(d.message)) {
          const word = doc.getWordRangeAtPosition(d.range.start);
          if (!word) continue;
          const a = new vscode.CodeAction(`Change to ${name}`, vscode.CodeActionKind.QuickFix);
          a.edit = new vscode.WorkspaceEdit();
          a.edit.replace(doc.uri, word, name);
          a.diagnostics = [d];
          out.push(a);
        }
      }
      return out;
    },
  };

  async function newModel() {
    const doc = await vscode.workspace.openTextDocument({ language: 'amlt', content: '' });
    const ed = await vscode.window.showTextDocument(doc);
    await ed.insertSnippet(new vscode.SnippetString(complete.NEW_MODEL));
  }

  for (const d of vscode.workspace.textDocuments || []) { remember(d); calculate(d); }
  // Imported class names are coloured wherever they are used (semantic tokens): system unit
  // classes as 'class', roles as 'struct' (Theia colours 'type' like keywords), interfaces as 'interface'.
  if (vscode.languages.registerDocumentSemanticTokensProvider && vscode.SemanticTokensLegend) {
    const legend = new vscode.SemanticTokensLegend(['class', 'struct', 'interface'], []);
    const index = { unit: 0, role: 1, interface: 2 };
    context.subscriptions.push(vscode.languages.registerDocumentSemanticTokensProvider({ language: 'amlt' }, {
      async provideDocumentSemanticTokens(doc) {
        const kinds = new Map();
        const kindOf = { units: 'unit', roles: 'role', interfaces: 'interface' };
        for (const l of await catalogue(doc)) for (const c of l.classes || []) kinds.set(c.name, kindOf[c.kind] || 'unit');
        const b = new vscode.SemanticTokensBuilder(legend);
        for (const u of complete.typeUses(doc.getText(), kinds)) b.push(u.line, u.char, u.length, index[u.kind], 0);
        return b.build();
      },
    }, legend));
  }
  if (vscode.languages.registerCompletionItemProvider) {
    context.subscriptions.push(vscode.languages.registerCompletionItemProvider({ language: 'amlt' }, completion, ' ', ','));
  }
  if (vscode.languages.registerInlayHintsProvider) {
    context.subscriptions.push(vscode.languages.registerInlayHintsProvider({ language: 'amlt' }, inlayHints));
  }

  context.subscriptions.push(
    vscode.workspace.onWillSaveTextDocument(willSave),
    vscode.workspace.onDidSaveTextDocument(saved),
    vscode.workspace.onDidOpenTextDocument(remember),
    vscode.workspace.onDidChangeTextDocument(changed),
    vscode.workspace.onDidCloseTextDocument((d) => { base.delete(key(d)); names.delete(d.uri); calcResults.delete(key(d)); calcProblems.delete(d.uri); }),
    vscode.workspace.onDidOpenTextDocument((d) => calculate(d)),
    vscode.workspace.onDidSaveTextDocument((d) => calculate(d)),
    names,
    calcProblems,
    vscode.commands.registerCommand('amlbridge.syncIds', syncIds),
    vscode.commands.registerCommand('amlbridge.newModel', newModel),
    vscode.languages.registerCodeActionsProvider({ language: 'amlt' }, typeFixes, { providedCodeActionKinds: [vscode.CodeActionKind.QuickFix] }),
    vscode.languages.registerRenameProvider({ language: 'amlt' }, renameProvider),
    vscode.languages.registerCodeActionsProvider({ language: 'amlt' }, idFixes, { providedCodeActionKinds: [vscode.CodeActionKind.QuickFix] }),
    vscode.commands.registerCommand('amlbridge.toText', openAsText),
    vscode.commands.registerCommand('amlbridge.exportForTools', exportForTools),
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
      async provideDefinition(doc, pos) {
        const hit = resolve(doc, pos);
        if (hit) return new vscode.Location(doc.uri, doc.positionAt(hit.node.nameStart));
        // not in this file: the element may live in another file of the project
        const line = doc.lineAt(pos.line).text;
        const r = amlt.refAt(line, pos.character);
        if (!r || !(/^\s*link\b/.test(line) || /=\s*"[0-9A-Za-z-]+"\s*$/.test(line))) return null;
        const owner = r.text.replace(/\s*\.\s*("(?:[^"\\]|\\.)*"|[A-Za-z_]\w*)\s*$/, '');
        const loc = await project(doc, ['locate', /^\s*link\b/.test(line) ? owner : r.text]);
        if (!loc || loc.error || !loc.file) return null;
        return new vscode.Location(vscode.Uri.file(loc.file), new vscode.Position(loc.line, loc.character));
      },
    }),
    vscode.languages.registerDocumentLinkProvider({ language: 'amlt' }, fileLinks),
    vscode.languages.registerCodeActionsProvider({ language: 'amlt' }, refactors, { providedCodeActionKinds: [vscode.CodeActionKind.RefactorExtract, vscode.CodeActionKind.RefactorInline] }),
    vscode.commands.registerCommand('amlbridge.moveToFile', moveToFile),
    vscode.commands.registerCommand('amlbridge.inlineFile', inlineFile),
    vscode.languages.registerHoverProvider({ language: 'amlt' }, {
      provideHover(doc, pos) {
        const hit = resolve(doc, pos);
        if (!hit) return;
        const l = doc.lineAt(doc.positionAt(hit.node.nameStart).line).text.trim();
        return new vscode.Hover(new vscode.MarkdownString().appendCodeblock(l.length > 160 ? l.slice(0, 160) + ' …' : l, 'amlt'), hit.range);
      },
    })
  );
  return { validate, calculate, inlayHints };
}

module.exports = { register };
