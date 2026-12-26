import { AfterViewInit, Component, ElementRef, NgZone, OnDestroy, effect, inject, signal, viewChild } from '@angular/core';
import type * as Monaco from 'monaco-editor';
import { Construct } from '../models';
import { Workspace } from '../services/workspace';

declare const window: Window & { require?: any; monaco?: typeof Monaco };
let loading: Promise<typeof Monaco> | undefined;

/** Loads the unmodified Monaco build that ships as a static asset. */
function loadMonaco(): Promise<typeof Monaco> {
  return (loading ??= new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'monaco/vs/loader.js';
    script.onerror = () => reject(new Error('The editor could not be loaded.'));
    script.onload = () => {
      window.require.config({ paths: { vs: new URL('monaco/vs', document.baseURI).href } });
      window.require(['vs/editor/editor.main'], () => resolve(window.monaco!), reject);
    };
    document.head.appendChild(script);
  }));
}

const KEYWORDS = ['SELECT', 'DISTINCT', 'FROM', 'JOIN', 'LEFT JOIN', 'RIGHT JOIN', 'FULL OUTER JOIN', 'ON', 'WHERE', 'AND', 'OR',
  'NOT', 'IN', 'BETWEEN', 'LIKE', 'IS NULL', 'IS NOT NULL', 'GROUP BY', 'HAVING', 'ORDER BY', 'ASC', 'DESC', 'LIMIT', 'OFFSET'];

@Component({
  selector: 'app-sql-editor',
  template: `
    @if (failed()) {
      <textarea class="plain-editor" aria-label="SQL editor" [value]="ws.query()" (input)="ws.edited($any($event.target).value)"></textarea>
    }
    <div #host class="editor-host" [hidden]="failed()"></div>`,
})
export class SqlEditorComponent implements AfterViewInit, OnDestroy {
  protected ws = inject(Workspace);
  private zone = inject(NgZone);
  private host = viewChild.required<ElementRef<HTMLElement>>('host');
  protected failed = signal(false);
  private ready = signal(false);
  private monaco?: typeof Monaco;
  private editor?: Monaco.editor.IStandaloneCodeEditor;
  private colours?: Monaco.editor.IEditorDecorationsCollection;
  private spot?: Monaco.editor.IEditorDecorationsCollection;
  private cleanup: { dispose(): void }[] = [];
  private media = matchMedia('(prefers-color-scheme: dark)');
  private watcher = new MutationObserver(() => this.theme());

  constructor() {
    effect(() => {
      const found = this.ws.analysis();
      if (!this.ready() || !found) return;
      const model = this.editor!.getModel()!;
      if (model.getValue() !== this.ws.query()) return;
      this.colours!.set(found.constructs.map((c) => ({
        range: this.range(c.start, c.start + keywordLength(c)), options: { inlineClassName: `kw kw-${c.family}` },
      })));
      const m = this.monaco!;
      m.editor.setModelMarkers(model, 'intelliquery', [...found.errors, ...found.warnings]
        .filter((i) => i.start !== null && i.end !== null)
        .map((i) => ({
          ...this.range(i.start!, i.end!), message: i.hint ? `${i.message}\n${i.hint}` : i.message,
          severity: i.severity === 'error' ? m.MarkerSeverity.Error : i.severity === 'warning' ? m.MarkerSeverity.Warning : m.MarkerSeverity.Info,
        })));
    });
    effect(() => {
      const c = this.ws.focus();
      if (!this.ready()) return;
      this.spot!.set(c ? [{ range: this.range(c.start, c.end), options: { className: `spot spot-${c.family}` } }] : []);
      if (c) this.editor!.revealRangeInCenterIfOutsideViewport(this.range(c.start, c.end));
    });
  }

  ngAfterViewInit() {
    this.zone.runOutsideAngular(async () => {
      try {
        const m = (this.monaco = await loadMonaco());
        await document.fonts.load('16px "JetBrains Mono"').catch(() => {});
        this.theme();
        const editor = (this.editor = m.editor.create(this.host().nativeElement, {
          value: this.ws.query(), language: 'pgsql', automaticLayout: true, minimap: { enabled: false },
          fontFamily: '"JetBrains Mono", Consolas, monospace', fontSize: 16, lineHeight: 28, padding: { top: 16, bottom: 16 },
          lineNumbersMinChars: 3, scrollBeyondLastLine: false, renderLineHighlight: 'line', wordWrap: 'on', tabSize: 2,
          overviewRulerLanes: 0, folding: false, fixedOverflowWidgets: true, ariaLabel: 'SQL editor',
          wordBasedSuggestions: 'off', contextmenu: true, occurrencesHighlight: 'off', scrollbar: { alwaysConsumeMouseWheel: false },
        }));
        this.colours = editor.createDecorationsCollection();
        this.spot = editor.createDecorationsCollection();
        this.cleanup.push(
          editor.onDidChangeCursorPosition((e) => this.zone.run(() => this.ws.cursor.set(editor.getModel()!
            .getValueInRange(new m.Range(1, 1, e.position.lineNumber, e.position.column), m.editor.EndOfLinePreference.LF).length))),
          editor.onDidChangeModelContent(() => this.zone.run(() => this.ws.edited(editor.getValue()))),
          m.languages.registerCompletionItemProvider('pgsql', this.completions(m)),
        );
        editor.addCommand(m.KeyMod.CtrlCmd | m.KeyCode.Enter, () => this.zone.run(() => this.ws.run()));
        this.ws.replaceText = (sql) => {
          editor.pushUndoStop();
          editor.executeEdits('intelliquery', [{ range: editor.getModel()!.getFullModelRange(), text: sql }]);
          editor.pushUndoStop();
        };
        this.ws.undo = () => { editor.trigger('intelliquery', 'undo', null); editor.focus(); };
        this.media.addEventListener('change', () => this.theme());
        this.watcher.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
        this.zone.run(() => this.ready.set(true));
      } catch {
        this.zone.run(() => this.failed.set(true));
      }
    });
  }

  ngOnDestroy() {
    this.watcher.disconnect();
    this.cleanup.forEach((c) => c.dispose());
    this.editor?.dispose();
  }

  private range(start: number, end: number): Monaco.Range {
    const model = this.editor!.getModel()!;
    // the server counts "\n" as one character, whatever line ending the editor keeps
    const at = (offset: number) => {
      const before = this.ws.query().replace(/\r\n/g, '\n').slice(0, offset).split('\n');
      return { line: before.length, column: before[before.length - 1].length + 1 };
    };
    const a = at(start), b = at(end);
    return this.monaco!.Range.lift(model.validateRange({ startLineNumber: a.line, startColumn: a.column, endLineNumber: b.line, endColumn: b.column }))!;
  }

  private theme() {
    const m = this.monaco;
    if (!m) return;
    const chosen = document.documentElement.dataset['theme'];
    const dark = chosen ? chosen === 'dark' : this.media.matches;
    m.editor.defineTheme('iq', {
      base: dark ? 'vs-dark' : 'vs', inherit: true,
      rules: [
        ...['string', 'string.sql'].map((token) => ({ token, foreground: dark ? 'e8d48a' : '7a5b00' })),
        { token: 'number', foreground: dark ? 'e8d48a' : '7a5b00' },
        { token: 'comment', foreground: dark ? '9a9ca6' : '666974' },
        { token: 'keyword', foreground: dark ? 'e9e9ee' : '17181c' }, { token: 'predefined', foreground: dark ? 'e9e9ee' : '17181c' },
        ...['operator', 'operator.sql', 'delimiter'].map((token) => ({ token, foreground: dark ? 'e9e9ee' : '17181c' })),
      ],
      colors: {
        'editor.background': dark ? '#1d1e23' : '#ffffff', 'editor.foreground': dark ? '#e9e9ee' : '#17181c',
        'editor.lineHighlightBackground': dark ? '#25262c' : '#f6f6f8', 'editor.lineHighlightBorder': '#00000000',
        'editorLineNumber.foreground': dark ? '#7f818c' : '#85878f', 'editorLineNumber.activeForeground': dark ? '#e9e9ee' : '#17181c',
      },
    });
    m.editor.setTheme('iq');
  }

  private completions(m: typeof Monaco): Monaco.languages.CompletionItemProvider {
    return {
      triggerCharacters: ['.', ' '],
      provideCompletionItems: (model, position) => {
        const word = model.getWordUntilPosition(position);
        const range = new m.Range(position.lineNumber, word.startColumn, position.lineNumber, word.endColumn);
        const line = model.getLineContent(position.lineNumber).slice(0, word.startColumn - 1);
        const tables = this.ws.tables(), text = model.getValue();
        const alias = /(\w+)\.$/.exec(line)?.[1];
        const K = m.languages.CompletionItemKind;
        const column = (t: string, c: { name: string; type: string }) =>
          ({ label: c.name, kind: K.Field, insertText: c.name, detail: `${t}, ${c.type}`, range, sortText: `1${c.name}` });
        if (alias) {
          const named = new RegExp(`\\b(\\w+)\\s+(?:as\\s+)?${alias}\\b`, 'gi');
          const real = [...text.matchAll(named)].map((x) => x[1].toLowerCase()).find((n) => tables.some((t) => t.name === n)) ?? alias.toLowerCase();
          return { suggestions: tables.filter((t) => t.name === real).flatMap((t) => t.columns.map((c) => column(t.name, c))) };
        }
        const tableItems = tables.map((t) => ({ label: t.name, kind: K.Struct, insertText: t.name, detail: 'table', range, sortText: `2${t.name}` }));
        if (/\b(from|join)\s+$/i.test(line)) return { suggestions: tableItems };
        if (/\s$/.test(line) && !word.word && !/\b(select|where|and|or|by|having|on)\s+$/i.test(line)) return { suggestions: [] };
        const used = tables.filter((t) => new RegExp(`\\b${t.name}\\b`, 'i').test(text));
        const seen = new Set<string>();
        const columns = (used.length ? used : tables).flatMap((t) => t.columns.map((c) => column(t.name, c)))
          .filter((c) => !seen.has(c.label) && seen.add(c.label));
        const functions = ['COUNT', 'SUM', 'AVG', 'MIN', 'MAX'].map((f) => ({
          label: f, kind: K.Function, insertText: f === 'COUNT' ? 'COUNT(${1:*})' : `${f}(\${1:salary})`, detail: 'aggregate',
          insertTextRules: m.languages.CompletionItemInsertTextRule.InsertAsSnippet, range, sortText: `3${f}`,
        }));
        const words = KEYWORDS.map((k) => ({ label: k, kind: K.Keyword, insertText: k, range, sortText: `4${k}` }));
        return { suggestions: [...columns, ...tableItems, ...functions, ...words] };
      },
    };
  }
}

/** Only the keyword itself is coloured, not the whole clause. */
function keywordLength(c: Construct): number {
  if (c.category === 'join') return /^[\s\S]*?\bjoin\b/i.exec(c.text)?.[0].length ?? c.text.length;
  if (c.category === 'clause') return new RegExp(`^${c.name.split(' ').join('\\s+')}`, 'i').exec(c.text)?.[0].length ?? c.text.length;
  if (c.category === 'aggregate') return c.name.length;
  return c.text.length;
}
