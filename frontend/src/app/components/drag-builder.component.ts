import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DragBuilder, Held, Piece, Zone } from '../services/drag-builder';
import { SqlApi } from '../services/sql-api';
import { Workspace } from '../services/workspace';
import { SqlCodeComponent } from './sql-code.component';

const EMPTY_OPS = [['IS NULL', 'is missing'], ['IS NOT NULL', 'is filled in']];
const NUMBER_OPS = [['>=', 'at least'], ['>', 'more than'], ['<=', 'at most'], ['<', 'less than'], ['=', 'exactly'], ['!=', 'not'], ['BETWEEN', 'between'], ...EMPTY_OPS];
const TEXT_OPS = [['=', 'is'], ['!=', 'is not'], ['LIKE', 'contains'], ['IN', 'is one of'], ...EMPTY_OPS];
const YES_NO_OPS = [['=', 'is'], ['!=', 'is not'], ...EMPTY_OPS];
const COUNTS = [['COUNT', 'number of rows'], ['DIFFERENT', 'different values']];

/** Build a query by dragging columns. Picking a column and then a box does the same without dragging. */
@Component({
  selector: 'app-drag-builder',
  imports: [FormsModule, SqlCodeComponent],
  template: `
    <p class="quiet">Drag a column into a box. Or tap a column, then tap the box.</p>
    <div class="workbench">
      <div class="palette" role="group" aria-label="Columns you can use">
        @for (t of ws.tables(); track t.name) {
          <details [open]="ws.tables().length < 5 || $first"><summary>{{ t.name }}</summary>
            @for (c of t.columns; track c.name) {
              <button type="button" class="pick" draggable="true" [title]="t.name + '.' + c.name" [attr.aria-pressed]="isHeld(t.name, c.name)"
                (click)="toggle({ table: t.name, column: c.name, kind: c.kind })"
                (dragstart)="lift($event, { table: t.name, column: c.name, kind: c.kind })" (dragend)="b.held.set(null)">{{ c.name }}</button>
            }</details>
        }
      </div>
      <div class="zones">
        @for (z of zones; track z.key) {
          <section class="zone zone-{{ z.family }}" [class.ready]="!!b.held()" [class.over]="over() === z.key" [attr.aria-label]="z.title"
            (dragover)="hover($event, z.key)" (dragleave)="leave($event)" (drop)="drop($event, z.key)">
            <h3>{{ z.title }}</h3>
            @for (p of b.pieces()[z.key]; track p.id) {
              <div class="piece" draggable="true" (dragstart)="lift($event, { table: p.table, column: p.column, kind: p.kind, from: z.key, id: p.id })"
                (dragend)="b.held.set(null)" (dragover)="hover($event, z.key)" (drop)="drop($event, z.key, p.id)">
                <div class="piece-name"><b [title]="p.table + '.' + p.column">{{ p.column }}</b>
                  <button type="button" class="x" (click)="b.remove(z.key, p.id)" [attr.aria-label]="'Remove ' + p.column + ' from ' + z.title">×</button></div>
                @switch (z.key) {
                  @case ('show') {
                    <select [ngModel]="p.calc" (ngModelChange)="b.change('show', p.id, { calc: $event })" [attr.aria-label]="'How to show ' + p.column">
                      @for (o of calcs(p); track o[0]) { <option [value]="o[0]">{{ o[1] }}</option> }</select>
                  }
                  @case ('filter') {
                    <select [ngModel]="p.operator" (ngModelChange)="b.change('filter', p.id, { operator: $event })" [attr.aria-label]="'Condition for ' + p.column">
                      @for (o of operators(p); track o[0]) { <option [value]="o[0]">{{ o[1] }}</option> }</select>
                    @if (!p.operator.startsWith('IS')) {
                      <input [type]="b.type(p) === 'date' ? 'date' : 'text'" [ngModel]="p.value" (ngModelChange)="b.change('filter', p.id, { value: $event })" (focus)="suggest(p)" autocomplete="off"
                        [attr.list]="p.kind === 'text' ? 'known-' + p.table + '-' + p.column : null" [attr.aria-label]="'Value for ' + p.column"
                        [placeholder]="p.operator === 'IN' ? 'First, Second' : p.operator === 'BETWEEN' ? 'From' : b.type(p) === 'boolean' ? 'true or false' : p.kind === 'other' ? '2026-01-31' : 'Value'">
                      <datalist id="known-{{ p.table }}-{{ p.column }}">@for (v of known()[p.table + '.' + p.column]; track v) { <option [value]="v"></option> }</datalist>
                      @if (p.operator === 'BETWEEN') {
                        <input [type]="b.type(p) === 'date' ? 'date' : 'text'" [ngModel]="p.high" (ngModelChange)="b.change('filter', p.id, { high: $event })" autocomplete="off" placeholder="To" [attr.aria-label]="'Highest value for ' + p.column">
                      }
                      @if (b.waiting(p)) { <p class="quiet">Enter a value to use this filter.</p> }
                    }
                  }
                  @case ('sort') {
                    <select [ngModel]="p.direction" (ngModelChange)="b.change('sort', p.id, { direction: $event })" [attr.aria-label]="'Direction for ' + p.column">
                      @if (p.kind === 'text') { <option value="ASC">A to Z</option><option value="DESC">Z to A</option> }
                      @else { <option value="DESC">highest first</option><option value="ASC">lowest first</option> }</select>
                  }
                }
              </div>
            } @empty { @if (!b.held()) { <p class="quiet">{{ z.hint }}</p> } }
            @if (b.held(); as h) { <button type="button" class="target" (click)="b.drop(z.key)">Add {{ h.column }} here</button> }
          </section>
        }
        <label class="at-most">Show at most <input type="number" min="1" max="1000" placeholder="all" [ngModel]="b.limit()" (ngModelChange)="b.setLimit($event === null ? '' : '' + $event)"> rows</label>
      </div>
    </div>

    <div aria-live="polite">
      @if (b.problem(); as p) { <p class="ask">{{ p }}</p> }
      @else if (b.inEditor()) { <p class="done">Your query is in the editor and changes as you build.</p> }
      @else if (b.sql()) {
        <div class="card open"><h3>The editor holds a query you wrote</h3>
          <p>To keep it safe, this one waits here until you choose to use it. Undo in the editor brings yours back.</p>
          <app-sql-code [sql]="b.sql()!" />
          <footer><button class="btn strong" (click)="b.put()">Replace mine and keep building</button></footer></div>
      }
    </div>
    @if (!b.empty()) {
      <div class="row"><button class="btn strong" [disabled]="!b.inEditor() || ws.running()" (click)="ws.run()">Run</button>
        <button class="btn plain" (click)="b.clear()">Start again</button></div>
    }`,
})
export class DragBuilderComponent {
  protected ws = inject(Workspace);
  protected b = inject(DragBuilder);
  private api = inject(SqlApi);
  protected over = signal<Zone | null>(null);
  protected known = signal<Record<string, string[]>>({});
  protected zones: { key: Zone; title: string; hint: string; family: string }[] = [
    { key: 'show', title: 'Show', hint: 'The columns you want to see.', family: 'select' },
    { key: 'filter', title: 'Only rows where', hint: 'Conditions the rows must meet.', family: 'filter' },
    { key: 'sort', title: 'Sort by', hint: 'What decides the order.', family: 'sort' },
  ];

  protected operators = (p: Piece) => (p.kind === 'text' ? TEXT_OPS : this.b.type(p) === 'boolean' ? YES_NO_OPS : NUMBER_OPS);
  protected calcs = (p: Piece) => [['', 'each value'], ...(p.kind === 'number'
    ? [['AVG', 'average'], ['SUM', 'total'], ['MAX', 'highest'], ['MIN', 'lowest']]
    : p.kind === 'other' && /date|time/.test(this.b.type(p)) ? [['MAX', 'latest'], ['MIN', 'earliest']] : []), ...COUNTS];

  protected isHeld = (table: string, column: string) => {
    const h = this.b.held();
    return !!h && !h.from && h.table === table && h.column === column;
  };
  protected toggle(h: Held) { this.b.held.set(this.isHeld(h.table, h.column) ? null : h); }

  protected lift(e: DragEvent, h: Held) {
    if ((e.target as HTMLElement).closest('input, select')) return;
    e.stopPropagation();
    e.dataTransfer!.effectAllowed = 'copyMove';
    e.dataTransfer!.setData('text/plain', h.column);
    // the page may not change during dragstart, or the browser cancels the drag
    setTimeout(() => this.b.held.set(h));
  }
  protected hover(e: DragEvent, zone: Zone) {
    if (!this.b.held()) return;
    e.preventDefault();
    this.over.set(zone);
  }
  protected leave(e: DragEvent) {
    if (!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node | null)) this.over.set(null);
  }
  protected drop(e: DragEvent, zone: Zone, before?: number) {
    e.preventDefault();
    e.stopPropagation();
    this.over.set(null);
    this.b.drop(zone, before);
  }

  /** Offers the values a text column really holds. */
  protected async suggest(p: Piece) {
    const key = `${p.table}.${p.column}`;
    if (p.kind !== 'text' || this.known()[key]) return;
    this.known.update((k) => ({ ...k, [key]: [] }));
    try {
      const r = await this.api.execute(`SELECT DISTINCT ${p.column} FROM ${p.table} WHERE ${p.column} IS NOT NULL ORDER BY ${p.column} LIMIT 100`);
      if (r.success) this.known.update((k) => ({ ...k, [key]: r.rows.map((row) => String(row[0])) }));
    } catch { /* typing the value still works */ }
  }
}
