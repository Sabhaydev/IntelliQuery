import { Component, ElementRef, computed, effect, inject, input, signal } from '@angular/core';
import { Cell, Result } from '../models';
import { download, toCells, toCsv } from '../services/export';
import { Workspace } from '../services/workspace';
import { ResultChartComponent } from './result-chart.component';

@Component({
  selector: 'app-result-table',
  template: `
    @let r = result();
    @if (!r.success) {
      <div class="ask">@for (e of r.errors; track e.message) { <p><b>{{ e.message }}</b> {{ e.hint }}</p> }</div>
    } @else if (!r.rows.length) {
      <div class="empty"><h3>No rows match</h3><p>The query ran, but nothing met its conditions. Try loosening a filter.</p></div>
    } @else {
      <div class="grid-wrap" tabindex="0" role="region" aria-label="Result rows">
        <table>
          <thead><tr>@for (c of r.columns; track $index) { <th scope="col" [class.num]="numeric($index)" [class.fresh]="newColumns().includes(c)">{{ c }}</th> }</tr></thead>
          <tbody>@for (row of r.rows; track $index) {
            <tr [class.gone]="gone().has($index)">@for (v of row; track $index) {
              <td [class.num]="numeric($index)" [class.fresh]="newColumns().includes(r.columns[$index])">@if (v === null) { <i class="null">NULL</i> } @else { {{ v }} }</td> }</tr> }
          </tbody>
        </table>
      </div>
      @if (r.truncated) { <p class="quiet">Only the first {{ r.row_count }} rows are shown.</p> }
    }`,
})
export class ResultTableComponent {
  readonly result = input.required<Result>();
  readonly gone = input<ReadonlySet<number>>(new Set());
  readonly newColumns = input<string[]>([]);
  private kinds = computed(() => this.result().columns.map((_, i) => {
    const values = this.result().rows.map((r) => r[i]).filter((v) => v !== null);
    return values.length > 0 && values.every((v) => typeof v === 'number');
  }));
  protected numeric = (i: number) => this.kinds()[i];
}

@Component({
  selector: 'app-comparison-panel',
  imports: [ResultTableComponent],
  template: `
    @let c = ws.comparison()!;
    <div class="verdict" role="status"><p><b>{{ c.title }}</b> {{ verdict() }}</p>
      <button class="btn small" (click)="ws.comparison.set(null)">Close</button></div>
    <div class="sides" [class.single]="!c.before">
      @if (c.before; as b) { <section><h3>Before <span class="quiet">{{ count(b) }}</span></h3><app-result-table [result]="b" [gone]="gone()" /></section> }
      <section><h3>{{ c.before ? 'After' : 'Result' }} <span class="quiet">{{ count(c.after) }}</span></h3><app-result-table [result]="c.after" [newColumns]="fresh()" /></section>
    </div>`,
})
export class ComparisonPanelComponent {
  protected ws = inject(Workspace);
  protected count = (r: Result) => (r.success ? `${r.row_count} row${r.row_count === 1 ? '' : 's'}` : '');

  private same = computed(() => {
    const c = this.ws.comparison();
    return !!c?.before && JSON.stringify(c.before.columns) === JSON.stringify(c.after.columns);
  });
  protected fresh = computed(() => {
    const c = this.ws.comparison();
    return c?.before?.success ? c.after.columns.filter((x) => !c.before!.columns.includes(x)) : [];
  });
  /** Rows of "before" that are missing from "after". Only meaningful when the columns are equal. */
  protected gone = computed<ReadonlySet<number>>(() => {
    const c = this.ws.comparison();
    if (!c?.before || !this.same() || !c.after.success) return new Set();
    const left = new Map<string, number>();
    const key = (r: Cell[]) => JSON.stringify(r);
    c.after.rows.forEach((r) => left.set(key(r), (left.get(key(r)) ?? 0) + 1));
    const out = new Set<number>();
    c.before.rows.forEach((r, i) => {
      const n = left.get(key(r)) ?? 0;
      if (n) left.set(key(r), n - 1); else out.add(i);
    });
    return out;
  });
  protected verdict = computed(() => {
    const c = this.ws.comparison();
    if (!c) return '';
    if (!c.before) return '';
    if (!c.after.success || !c.before.success) return 'could not be compared.';
    const a = c.before.row_count, b = c.after.row_count, said: string[] = [];
    const lost = c.before.columns.filter((x) => !c.after.columns.includes(x));
    if (this.fresh().length) said.push(`adds ${this.fresh().join(', ')}`);
    if (lost.length) said.push(`no longer shows ${lost.join(', ')}`);
    if (b < a) said.push(`goes from ${a} rows to ${b}`);
    else if (b > a) said.push(`goes from ${a} rows up to ${b}`);
    else if (this.same()) {
      said.push(JSON.stringify(c.before.rows) === JSON.stringify(c.after.rows) ? 'gives the same rows on this data'
        : this.gone().size ? 'changes which rows you get' : 'keeps the same rows in a new order');
    } else said.push(`keeps ${b} row${b === 1 ? '' : 's'}`);
    return said.join(' and ') + '.';
  });
}

@Component({
  selector: 'app-results-panel',
  imports: [ResultTableComponent, ComparisonPanelComponent, ResultChartComponent],
  template: `
    @let r = ws.result();
    @if (ws.running() || ws.comparing()) { <p class="status busy" role="status">Running your query…</p> }
    @else if (ws.comparison()) { <app-comparison-panel /> }
    @else if (r) {
      <p class="run-line" role="status">
        @if (r.success) { <b>{{ r.row_count }} row{{ r.row_count === 1 ? '' : 's' }}</b> <span class="quiet">in {{ r.elapsed_ms }} ms</span> }
        @else { <b>The query did not run</b> }
        @if (ws.stale()) { <span class="stale">Your query has changed since. Run it again to update.</span> }
      </p>
      @if (r.success && r.rows.length) {
        <div class="result-tools">
          <span role="group" aria-label="View"><button class="btn small toggle" [attr.aria-pressed]="!chart()" (click)="chart.set(false)">Table</button>
            <button class="btn small toggle" [attr.aria-pressed]="chart()" (click)="chart.set(true)">Chart</button></span>
          <button class="btn small" (click)="csv(r)">Download CSV</button>
          <button class="btn small" (click)="ws.copy(cells(r), 'The rows are copied. Paste them into a spreadsheet.')">Copy rows</button>
        </div>
      }
      @if (chart() && r.success && r.rows.length) { <app-result-chart [result]="r" /> } @else { <app-result-table [result]="r" /> }
    } @else {
      <div class="empty"><h3>Your rows will appear here</h3><p>Press Run, or Ctrl and Enter in the editor. Preview a suggestion to see the rows before and after.</p></div>
    }`,
})
export class ResultsPanelComponent {
  protected ws = inject(Workspace);
  private el = inject<ElementRef<HTMLElement>>(ElementRef);
  protected chart = signal(false);
  protected cells = toCells;
  /** Starts with a byte order mark, so that Excel reads names in any language. */
  protected csv(r: Result) {
    download(new Blob(['\ufeff' + toCsv(r)], { type: 'text/csv;charset=utf-8' }), 'intelliquery-results.csv');
    if (r.truncated) this.ws.say(`The file holds the ${r.row_count} rows shown, not every row of your query.`);
  }

  constructor() {
    // On small screens the results sit below the fold, so bring them into view when asked for.
    effect(() => {
      if ((this.ws.running() || this.ws.comparing()) && matchMedia('(max-width: 900px)').matches) {
        this.el.nativeElement.scrollIntoView({ block: 'center' });
      }
    });
  }
}
