import { Component, computed, effect, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AggregateName, ColumnInfo, QuerySpec } from '../models';
import { SqlApi } from '../services/sql-api';
import { Workspace } from '../services/workspace';
import { DragBuilderComponent } from './drag-builder.component';
import { SqlCodeComponent } from './sql-code.component';

type Mode = 'filter' | 'column' | 'sort' | 'group' | 'join' | 'limit';
interface Choice { key: string; table: string; column: ColumnInfo; }

const NUMBER_OPS = [['>', 'is more than'], ['>=', 'is at least'], ['<', 'is less than'], ['<=', 'is at most'], ['=', 'is exactly'],
  ['!=', 'is not'], ['BETWEEN', 'is between'], ['IN', 'is one of'], ['IS NULL', 'is missing'], ['IS NOT NULL', 'is filled in']];
const TEXT_OPS = [['=', 'is exactly'], ['!=', 'is not'], ['LIKE', 'contains'], ['IN', 'is one of'], ['IS NULL', 'is missing'], ['IS NOT NULL', 'is filled in']];

@Component({
  selector: 'app-query-builder',
  imports: [DragBuilderComponent, FormsModule, SqlCodeComponent],
  template: `
    <h2 class="group-title">Build without typing SQL</h2>
    <div class="row" role="group" aria-label="Way to build">
      <button class="btn small toggle" [attr.aria-pressed]="dragging()" (click)="dragging.set(true)">Drag and drop</button>
      <button class="btn small toggle" [attr.aria-pressed]="!dragging()" (click)="dragging.set(false)">Change my query step by step</button></div>
    @if (dragging()) { <app-drag-builder /> } @else {
    <fieldset class="modes"><legend>What do you want to do?</legend>
      @for (m of modes; track m.key) {
        <label class="mode chip-{{ m.family }}" [class.on]="mode() === m.key">
          <input type="radio" name="mode" [value]="m.key" [checked]="mode() === m.key" (change)="mode.set(m.key); clear()"> {{ m.label }}</label>
      }
    </fieldset>
    <form (ngSubmit)="preview()" (input)="clear()" (change)="clear()">
      @if (mode() === 'join') {
        <label>Connect the table <select name="jt" [(ngModel)]="joinTable">@for (t of ws.tables(); track t.name) { <option>{{ t.name }}</option> }</select></label>
        <label>Which rows to keep <select name="jk" [(ngModel)]="joinType">
          <option value="INNER">Only rows that match in both</option><option value="LEFT">Everything already in my query</option>
          <option value="RIGHT">Everything in the new table</option><option value="FULL">Everything from both</option></select></label>
      } @else if (mode() === 'limit') {
        <label>Show at most <input name="n" type="number" min="1" max="1000" [(ngModel)]="limit"> rows</label>
      } @else {
        @if (mode() === 'group') {
          <label>Calculate the <select name="fn" [(ngModel)]="fn">
            <option value="COUNT">number of rows</option><option value="AVG">average</option><option value="SUM">total</option>
            <option value="MAX">highest value</option><option value="MIN">lowest value</option></select></label>
        }
        @if (mode() !== 'group' || fn !== 'COUNT') {
          <label>{{ mode() === 'group' ? 'Of' : 'Column' }} <select name="c" [(ngModel)]="column">
            @for (c of mode() === 'group' ? numbers() : choices(); track c.key) { <option [value]="c.key">{{ c.key }}</option> }</select></label>
        }
        @if (mode() === 'filter') {
          <label>Condition <select name="op" [(ngModel)]="operator">
            @for (o of operators(); track o[0]) { <option [value]="o[0]">{{ o[1] }}</option> }</select></label>
          @if (operator === 'BETWEEN') {
            <div class="pair"><label>From <input name="lo" [(ngModel)]="value" inputmode="decimal" placeholder="35000"></label>
            <label>To <input name="hi" [(ngModel)]="high" inputmode="decimal" placeholder="45000"></label></div>
          } @else if (!operator.startsWith('IS')) {
            <label>Value <input name="v" [(ngModel)]="value" [placeholder]="hint()"></label>
          }
        }
        @if (mode() === 'sort') {
          <label>Direction <select name="d" [(ngModel)]="direction"><option value="ASC">Lowest first, or A to Z</option><option value="DESC">Highest first, or Z to A</option></select></label>
        }
        @if (mode() === 'group') {
          <label>For each <select name="by" [(ngModel)]="groupBy">@for (c of choices(); track c.key) { <option [value]="c.key">{{ c.key }}</option> }</select></label>
          <label class="check"><input type="checkbox" name="hv" [(ngModel)]="useHaving"> Keep only some groups</label>
          @if (useHaving) {
            <div class="pair"><label>Where the figure <select name="ho" [(ngModel)]="havingOp"><option value=">">is more than</option><option value=">=">is at least</option><option value="<">is less than</option><option value="<=">is at most</option></select></label>
            <label>Number <input name="hn" type="number" [(ngModel)]="havingValue"></label></div>
          }
        }
      }
      <label class="check"><input type="checkbox" name="new" [(ngModel)]="fresh"> Start a new query and leave out what is in the editor</label>
      <button class="btn strong" type="submit" [disabled]="busy()">{{ busy() ? 'Building…' : 'Preview the SQL' }}</button>
    </form>
    @if (problem(); as p) { <p class="ask" role="alert">{{ p }}</p> }
    @if (built(); as sql) {
      <article class="card open" aria-live="polite">
        <h3>Your query would become</h3>
        <app-sql-code [sql]="sql" [before]="fresh ? null : ws.query()" />
        <footer>
          <button class="btn strong" (click)="add(sql)">Add to query</button>
          <button class="btn" (click)="ws.compare('Your change', sql)">Compare the rows</button>
          <button class="btn plain" (click)="clear()">Dismiss</button>
        </footer>
      </article>
    }
    }`,
})
export class QueryBuilderComponent {
  protected ws = inject(Workspace);
  private api = inject(SqlApi);
  protected modes: { key: Mode; label: string; family: string }[] = [
    { key: 'filter', label: 'Filter rows', family: 'filter' }, { key: 'column', label: 'Add a column', family: 'select' },
    { key: 'sort', label: 'Sort', family: 'sort' }, { key: 'group', label: 'Summarise', family: 'group' },
    { key: 'join', label: 'Connect a table', family: 'source' }, { key: 'limit', label: 'Limit rows', family: 'sort' },
  ];
  protected dragging = signal(true);
  protected mode = signal<Mode>('filter');
  protected busy = signal(false);
  protected built = signal<string | null>(null);
  protected problem = signal<string | null>(null);

  protected column = '';
  protected operator = '>';
  protected value = '';
  protected high = '';
  protected direction: 'ASC' | 'DESC' = 'DESC';
  protected fn: AggregateName = 'AVG';
  protected groupBy = '';
  protected useHaving = false;
  protected havingOp = '>';
  protected havingValue: number | null = null;
  protected joinTable = '';
  protected joinType = 'INNER';
  protected limit = 3;
  protected fresh = false;

  protected choices = computed<Choice[]>(() =>
    this.ws.tables().flatMap((t) => t.columns.map((column) => ({ key: `${t.name}.${column.name}`, table: t.name, column }))));
  protected numbers = computed(() => {
    const n = this.choices().filter((c) => c.column.kind === 'number');
    const real = n.filter((c) => !c.column.name.endsWith('_id'));
    return real.length ? real : n;
  });

  constructor() {
    effect(() => { // sensible starting choices whenever another database is picked
      const second = this.ws.tables()[1] ?? this.ws.tables()[0];
      if (!second) return;
      this.clear();
      this.column = (this.numbers()[0] ?? this.choices()[0]).key;
      this.groupBy = `${second.name}.${(second.columns.find((c) => c.kind === 'text') ?? second.columns[0]).name}`;
      if (!this.numbers().length) this.fn = 'COUNT';
      this.joinTable = second.name;
    });
  }

  protected operators() {
    const ops = this.pick(this.column)?.column.kind === 'text' ? TEXT_OPS : NUMBER_OPS;
    if (!ops.some((o) => o[0] === this.operator)) this.operator = ops[0][0];
    return ops;
  }
  protected hint() {
    const text = this.pick(this.column)?.column.kind === 'text';
    return this.operator === 'IN' ? (text ? 'First, Second' : '1, 2') : text ? 'The exact text' : '1000';
  }
  protected clear() { this.built.set(null); this.problem.set(null); }

  /** What a plain COUNT counts: the table that links to the others, such as employees or orders. */
  private counted = () => this.ws.tables().find((t) => t.columns.some((c) => c.references))?.name ?? this.ws.tables()[0].name;
  private pick = (key: string) => this.choices().find((c) => c.key === key);
  private ref(key: string) { const [table, column] = key.split('.'); return { table, column }; }

  private spec(): QuerySpec | string {
    const ref = this.ref(this.column), value = String(this.value ?? '').trim();
    switch (this.mode()) {
      case 'filter': {
        const f = { ...ref, operator: this.operator };
        if (this.operator.startsWith('IS')) return { filters: [f] };
        if (!value) return 'Enter a value to compare with.';
        if (this.operator === 'BETWEEN') {
          if (!String(this.high ?? '').trim()) return 'Enter both the lowest and the highest value.';
          return { filters: [{ ...f, values: [value, String(this.high).trim()] }] };
        }
        if (this.operator === 'IN') return { filters: [{ ...f, values: value.split(',').map((v) => v.trim()).filter(Boolean) }] };
        return { filters: [{ ...f, value }] };
      }
      case 'column': return { columns: [ref] };
      case 'sort': return { order_by: [{ column: ref, direction: this.direction }] };
      case 'join': return { joins: [{ table: this.joinTable, type: this.joinType }] };
      case 'limit': return this.limit >= 1 ? { limit: Math.floor(this.limit) } : 'Enter how many rows to show.';
      case 'group': {
        const by = this.ref(this.groupBy);
        if (this.fn !== 'COUNT' && !this.numbers().length) return 'These tables have no number column to calculate with. Choose “number of rows”.';
        const target = this.numbers().some((c) => c.key === this.column) ? ref : this.ref((this.numbers()[0] ?? this.choices()[0]).key);
        const aggregate = this.fn === 'COUNT' ? { function: this.fn, table: this.counted(), column: null } : { function: this.fn, ...target };
        if (this.useHaving && this.havingValue === null) return 'Enter the number that groups are compared with.';
        return { aggregates: [aggregate], group_by: [by],
          having: this.useHaving ? [{ aggregate, operator: this.havingOp, value: this.havingValue! }] : [] };
      }
    }
  }

  protected async preview() {
    this.clear();
    let spec = this.spec();
    if (typeof spec === 'string') { this.problem.set(spec); return; }
    const base = this.fresh || !this.ws.query().trim() ? null : this.ws.query();
    if (!base && !spec.columns && !spec.aggregates) {
      const table = this.mode() === 'join' || this.mode() === 'limit' ? this.counted() : this.ref(this.column).table;
      spec = { from_table: table, ...spec };
    }
    this.busy.set(true);
    try {
      const r = await this.api.build(spec, base);
      if (r.success) this.built.set(r.sql);
      else this.problem.set([r.errors[0]?.message, r.errors[0]?.hint].filter(Boolean).join(' '));
    } catch (e) {
      this.problem.set((e as Error).message);
    } finally {
      this.busy.set(false);
    }
  }

  protected add(sql: string) {
    this.clear();
    this.ws.accept(sql, 'Your change');
  }
}
