import { Component, ElementRef, afterRenderEffect, computed, effect, inject, input, linkedSignal, output, signal, untracked } from '@angular/core';
import { Step } from '../models';
import { SqlApi } from '../services/sql-api';
import { Workspace } from '../services/workspace';

/** Shows what the part of the query being typed does to the rows. Only reads, and never touches the editor or the history. */
@Component({
  selector: 'app-live-table',
  template: `
    @if (!open()) { <button class="live-tab" (click)="toggle.emit()" aria-expanded="false">Live table</button> }
    @else {
      <div class="live-top"><h2>Live table</h2><button class="btn small plain" (click)="toggle.emit()" aria-expanded="true">Hide</button></div>
      @if (!allowed()) {
        <div class="live-help"><p>This reads from your own database each time you pause typing.</p><p><button class="btn small" (click)="agreed.set(true)">Show it for my database</button></p></div>
      } @else {
        @if (steps().length) {
          <div class="trail" role="group" aria-label="Steps of your query">
            @for (s of steps(); track $index) {
              <button class="fam-{{ s.family }}" [class.broken]="s.problem" [attr.aria-pressed]="at() === $index" (click)="at.set($index)">{{ s.name }}@if (!s.problem) { {{ s.row_count }}{{ s.more ? '+' : '' }} }</button>
            }
          </div>
        }
        <div aria-live="polite">
          @if (message(); as m) { <p class="live-help">{{ m }}</p> }
          @else if (problem()) { <p class="live-help">{{ problem() }}</p> }
        </div>
        @if (table(); as t) {
          @for (k of [t.name + $any(steps()).indexOf(t)]; track k) {
            <section class="floating" [class.waiting]="now() !== t" [attr.aria-label]="'The table after ' + t.name">
              <header class="fam-{{ t.family }}"><p>@if (now() !== t) { Before {{ now().name }}: the table so far. } @else { {{ t.note }} }</p></header>
              <div class="scroll" tabindex="0">
                <table><thead><tr>@for (c of t.columns; track $index) { <th scope="col" [class.used]="used().has(c)">{{ c }}</th> }</tr></thead>
                  <tbody>@for (r of t.rows; track $index) {
                    <tr [class.out]="t.keep && !t.keep[$index]">@for (v of r; track $index) { <td [class.used]="used().has(t.columns[$index])">@if (v === null) { <i class="null">NULL</i> } @else { {{ v }} }</td> }</tr>
                  } @empty { <tr><td [attr.colspan]="t.columns.length">No rows are left.</td></tr> }</tbody></table>
              </div>
              @if (t.rows.length < shown(t)) { <p class="quiet">The first {{ t.rows.length }} rows are listed.</p> }
            </section>
          }
        }
      }
    }`,
})
export class LiveTableComponent {
  readonly open = input.required<boolean>();
  readonly toggle = output<void>();
  private ws = inject(Workspace);
  private api = inject(SqlApi);
  private turn = 0;
  private timer?: ReturnType<typeof setTimeout>;

  protected agreed = signal(false);
  protected allowed = computed(() => this.ws.datasetKey() !== 'connected' || this.agreed());
  protected steps = signal<Step[]>([]);
  protected message = signal<string | null>(null);

  /** The step the text cursor is in, until another one is chosen. */
  protected at = linkedSignal(() => {
    const cursor = this.ws.cursor(), all = this.steps();
    const before = all.map((s, i) => ({ s, i })).filter(({ s }) => s.start <= cursor).sort((a, b) => b.s.start - a.s.start)[0];
    // the cursor is past the last step that worked, for instance after a clause that has no step yet
    return before?.i ?? all.length - 1;
  });
  protected now = computed(() => this.steps()[this.at()]);
  protected problem = computed(() => this.steps().length ? this.now().problem : null);
  /** A step that is not finished yet shows the table as it was before it. */
  protected table = computed(() => {
    const all = this.steps();
    for (let i = this.at(); i >= 0; i--) if (all[i] && !all[i].problem) return all[i];
    return null;
  });
  /** Columns named in the current clause, to mark them in the table. */
  protected used = computed(() => {
    const s = this.now(), t = this.table();
    if (!s || !t || s.name === 'FROM' || s.name === 'SELECT' && s === t) return new Set<string>();
    const words = new Set(this.ws.query().replace(/\r\n/g, '\n').slice(s.start, s.end).replace(/'(?:[^']|'')*'/g, '').toLowerCase().match(/\w+/g) ?? []);
    return new Set(t.columns.filter((c) => words.has(c.toLowerCase())));
  });
  protected shown = (t: Step) => (t.keep ? 0 : t.row_count);

  constructor() {
    const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
    afterRenderEffect(() => { // bring the first column the clause uses into sight
      if (!this.table()) return;
      const box = host.querySelector('.scroll'), column = this.used().size ? host.querySelector<HTMLElement>('th.used') : null;
      if (!box) return;
      const end = column ? column.offsetLeft + column.offsetWidth : 0;
      box.scrollLeft = !column || end <= box.clientWidth ? 0 : Math.min(column.offsetLeft, end - box.clientWidth);
    });
    effect(() => {
      const sql = this.ws.query().replace(/\r\n/g, '\n'), database = this.ws.datasetKey(), ready = this.ws.tables();
      if (!this.open() || !this.allowed() || !ready.length) { this.stop(); return; }
      untracked(() => {
        const turn = this.stop();
        this.timer = setTimeout(() => this.load(sql, database, turn), 300);
      });
    });
  }

  private stop() {
    clearTimeout(this.timer);
    return ++this.turn;
  }

  private async load(sql: string, database: string, turn: number) {
    try {
      const r = await this.api.steps(sql);
      if (turn !== this.turn || database !== this.ws.datasetKey()) return;
      this.steps.set(r.steps);
      this.message.set(r.message);
    } catch {
      if (turn !== this.turn) return;
      this.steps.set([]);
      this.message.set('The live table is not available right now.');
    }
  }
}
