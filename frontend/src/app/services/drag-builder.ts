import { Injectable, computed, effect, inject, signal, untracked } from '@angular/core';
import { AggregateName, ColumnInfo, QuerySpec } from '../models';
import { SqlApi } from './sql-api';
import { Workspace } from './workspace';

export type Zone = 'show' | 'filter' | 'sort';
export type Calc = '' | AggregateName | 'DIFFERENT';
export interface Piece {
  id: number; table: string; column: string; kind: ColumnInfo['kind'];
  calc: Calc; operator: string; value: string; high: string; direction: 'ASC' | 'DESC';
}
type Pieces = Record<Zone, Piece[]>;
export type Held = Pick<Piece, 'table' | 'column' | 'kind'> & { from?: Zone; id?: number };

const NOTHING: Pieces = { show: [], filter: [], sort: [] };
const same = (a: string, b: string) => a.replace(/\r\n/g, '\n').trim() === b.replace(/\r\n/g, '\n').trim();

/** The query being put together by dragging. Kept here so that it survives a change of tab. */
@Injectable({ providedIn: 'root' })
export class DragBuilder {
  private ws = inject(Workspace);
  private api = inject(SqlApi);
  private nextId = 1;
  private turn = 0;
  private timer?: ReturnType<typeof setTimeout>;

  readonly pieces = signal<Pieces>(NOTHING);
  readonly limit = signal('');
  readonly held = signal<Held | null>(null);
  readonly sql = signal<string | null>(null);
  readonly problem = signal<string | null>(null);
  private written = signal<string | null>(null);

  readonly empty = computed(() => Object.values(this.pieces()).every((z) => !z.length));
  /** The editor may be overwritten while it holds nothing the user typed: the starting query, or this builder's own work. */
  readonly live = computed(() => {
    const now = this.ws.query(), mine = this.written();
    return !now.trim() || same(now, this.ws.dataset()?.starter ?? '') || mine !== null && same(now, mine);
  });
  readonly inEditor = computed(() => this.sql() !== null && same(this.sql()!, this.ws.query()));

  constructor() {
    effect(() => { // another database, or a table that is gone
      const tables = this.ws.tables();
      untracked(() => {
        const there = (p: Piece) => tables.some((t) => t.name === p.table && t.columns.some((c) => c.name === p.column && c.kind === p.kind));
        const kept = Object.fromEntries(Object.entries(this.pieces()).map(([z, all]) => [z, all.filter(there)])) as Pieces;
        if (Object.values(kept).flat().length !== Object.values(this.pieces()).flat().length) this.clear();
        this.held.set(null);
      });
    });
  }

  /** Puts the held column into a zone, in front of another piece if one is given. */
  drop(zone: Zone, before?: number) {
    const held = this.held();
    this.held.set(null);
    if (!held || held.id !== undefined && held.id === before) return;
    const old = held.from ? this.pieces()[held.from].find((p) => p.id === held.id) : undefined;
    if (!old && held.from) return;
    const moving = held.from === zone;
    const piece: Piece = moving ? old! : {
      id: this.nextId++, table: held.table, column: held.column, kind: held.kind, calc: zone === 'filter' ? '' : old?.calc ?? '',
      operator: held.kind === 'text' || this.type(held) === 'boolean' ? '=' : '>=', value: '', high: '', direction: held.kind === 'text' ? 'ASC' : 'DESC',
    };
    this.pieces.update((all) => {
      const list = all[zone].filter((p) => p.id !== piece.id);
      const twin = !moving && zone !== 'filter' && list.some((p) => p.table === piece.table && p.column === piece.column && p.calc === piece.calc);
      if (twin) return all;
      const at = before === undefined ? -1 : list.findIndex((p) => p.id === before);
      list.splice(at < 0 ? list.length : at, 0, piece);
      return { ...all, [zone]: list };
    });
    this.changed();
  }

  change(zone: Zone, id: number, part: Partial<Piece>) {
    this.pieces.update((all) => ({ ...all, [zone]: all[zone].map((p) => (p.id === id ? { ...p, ...part } : p)) }));
    this.changed();
  }

  remove(zone: Zone, id: number) {
    this.pieces.update((all) => ({ ...all, [zone]: all[zone].filter((p) => p.id !== id) }));
    this.changed();
  }

  setLimit(n: string) { this.limit.set(n); this.changed(); }

  clear() {
    clearTimeout(this.timer);
    this.turn++;
    this.pieces.set(NOTHING);
    this.limit.set('');
    this.sql.set(null);
    this.problem.set(null);
  }

  put() {
    const sql = this.sql();
    if (!sql) return;
    this.written.set(sql);
    if (!same(sql, this.ws.query())) this.ws.replaceText(sql);
  }

  type = (p: Held | Piece) => this.ws.tables().find((t) => t.name === p.table)?.columns.find((c) => c.name === p.column)?.type.toLowerCase() ?? '';
  waiting = (p: Piece) => !p.operator.startsWith('IS') && (!p.value.trim() || p.operator === 'BETWEEN' && !p.high.trim());

  private changed() {
    clearTimeout(this.timer);
    this.turn++;
    if (this.empty()) { this.sql.set(null); this.problem.set(null); return; }
    this.timer = setTimeout(() => this.build(), 200);
  }

  private async build() {
    const turn = this.turn;
    try {
      const r = await this.api.build(this.spec(), null);
      if (turn !== this.turn) return;
      if (r.success && r.sql) {
        const live = this.live();
        this.sql.set(r.sql);
        this.problem.set(null);
        if (live) this.put();
      } else {
        this.sql.set(null);
        this.problem.set([r.errors[0]?.message, r.errors[0]?.hint].filter(Boolean).join(' '));
      }
    } catch (e) {
      if (turn === this.turn) { this.sql.set(null); this.problem.set((e as Error).message); }
    }
  }

  private spec(): QuerySpec {
    const { filter, sort } = this.pieces();
    const shownAs = (p: Piece) => `${p.table}.${p.calc === 'COUNT' ? '' : p.column}.${p.calc}`; // counting rows is the same for every column
    const show = this.pieces().show.filter((p, i, all) => all.findIndex((o) => shownAs(o) === shownAs(p)) === i);
    const inTurn = [...show.filter((p) => !p.calc), ...show.filter((p) => p.calc)];
    const ref = (p: Piece) => ({ table: p.table, column: p.column });
    const total = (p: Piece, calc: Calc) => (calc === 'COUNT' ? { function: 'COUNT' as const, table: p.table, column: null }
      : calc === 'DIFFERENT' ? { function: 'COUNT' as const, ...ref(p), distinct: true } : { function: calc as AggregateName, ...ref(p) });
    const ready = filter.filter((p) => !this.waiting(p));
    const limit = Math.floor(Number(this.limit()));
    const spec: QuerySpec = {
      columns: show.filter((p) => !p.calc).map(ref),
      aggregates: show.filter((p) => p.calc).map((p) => total(p, p.calc)),
      show_order: show.map((p) => inTurn.indexOf(p)),
      filters: ready.map((p) => ({ ...ref(p), operator: p.operator,
        ...(p.operator.startsWith('IS') ? {} : p.operator === 'BETWEEN' ? { values: [p.value.trim(), p.high.trim()] }
          : p.operator === 'IN' ? { values: p.value.split(',').map((v) => v.trim()).filter(Boolean) } : { value: p.value.trim() }) })),
      order_by: sort.map((p) => {
        const plain = show.some((s) => !s.calc && s.table === p.table && s.column === p.column);
        // sorting by a column that is only shown as, say, an average means sorting by that average
        const calc = p.calc || (plain ? '' : show.find((s) => s.calc && s.table === p.table && s.column === p.column)?.calc ?? '');
        return calc ? { aggregate: total(p, calc), direction: p.direction } : { column: ref(p), direction: p.direction };
      }),
    };
    if (limit >= 1) spec.limit = Math.min(limit, 1000);
    if (!show.length) spec.from_table = (filter[0] ?? sort[0]).table;
    return spec;
  }
}
