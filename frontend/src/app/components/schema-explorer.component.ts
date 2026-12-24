import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, effect, inject, signal } from '@angular/core';
import { Result, TableInfo } from '../models';
import { SqlApi } from '../services/sql-api';
import { Workspace } from '../services/workspace';
import { AddDataComponent } from './add-data.component';
import { ResultTableComponent } from './results-panel.component';
import { BOX, drawMap } from './schema-map';

/** A map of the tables and their links. Picking a table shows its columns and a few of its rows. */
@Component({
  selector: 'app-schema-explorer',
  imports: [AddDataComponent, NgTemplateOutlet, ResultTableComponent],
  template: `
    @if (ws.addingData()) { <app-add-data /> } @else {
    <h2 class="group-title">{{ ws.dataset()?.title }}</h2>
    <p class="quiet group-note">{{ ws.dataset()?.note }} Pick a table to look inside.</p>
    <div class="map" [style.height.px]="map().height" role="group" aria-label="Map of the tables">
      <svg [attr.viewBox]="'0 0 100 ' + map().height" preserveAspectRatio="none" aria-hidden="true">
        @for (l of map().links; track l.id) { <path [attr.d]="l.path" [class.on]="touches(l)" /> }
      </svg>
      @for (l of labels(); track l.id) { <span class="map-label" [style.left.%]="l.x" [style.top.px]="l.y" aria-hidden="true">{{ l.text }}</span> }
      @for (n of map().nodes; track n.name) {
        <button class="map-table" [style.left.%]="n.x" [style.top.px]="n.y" [style.height.px]="box" [title]="n.name"
          [attr.aria-pressed]="n.name === current()?.name" (click)="picked.set(n.name)">
          <b>{{ n.name }}</b>@if (used().has(n.name)) { <span>in your query</span> }</button>
      }
    </div>

    @if (current(); as t) {
      <ng-container [ngTemplateOutlet]="card" [ngTemplateOutletContext]="{ $implicit: t }" />
      @for (s of links(); track s.text) {
        <p class="link-line"><span>{{ s.text }}</span> <button class="btn small" (click)="picked.set(s.other)">Go to {{ s.other }}</button></p>
      }
      <h3>First rows of {{ t.name }}</h3>
      <div aria-live="polite">
        @if (rows(); as r) {
          @if (r.success && !r.rows.length) { <p class="quiet">This table has no rows.</p> } @else { <app-result-table [result]="r" /> }
        } @else if (problem()) { <p class="ask">{{ problem() }}</p> } @else { <p class="quiet">Reading the rows…</p> }
      </div>
    }

    @if (ws.tables().length > 1) {
      <details class="more"><summary>Show the columns of every table</summary>
        <div class="stack">@for (t of ws.tables(); track t.name) { <ng-container [ngTemplateOutlet]="card" [ngTemplateOutletContext]="{ $implicit: t }" /> }</div></details>
    }
    <div class="done"><p><b>Want to use your own tables?</b> Upload a CSV file or connect a PostgreSQL database.</p>
      <button class="btn small" (click)="ws.addData()">Add your data</button></div>
    }

    <ng-template #card let-t>
      <section class="table-card">
        <header><h3>{{ t.name }}</h3>
          <button class="btn small" (click)="look(t.name)" [attr.aria-label]="'See all the rows of ' + t.name">See all its rows</button></header>
        <ul>
          @for (c of t.columns; track c.name) {
            <li><code>{{ c.name }}</code><span class="type">{{ c.kind === 'other' ? c.type : c.kind }}</span>
              <span class="role">
                @if (c.primary_key) { unique id }
                @if (c.references; as r) { links to {{ r.table }}@if (c.nullable) {, may be empty } }
              </span></li>
          }
        </ul>
      </section>
    </ng-template>`,
})
export class SchemaExplorerComponent {
  protected ws = inject(Workspace);
  private api = inject(SqlApi);
  protected readonly box = BOX;
  protected picked = signal<string | null>(null);
  protected rows = signal<Result | null>(null);
  protected problem = signal<string | null>(null);

  protected map = computed(() => drawMap(this.ws.tables()));
  protected used = computed(() => new Set(this.ws.analysis()?.tables ?? []));
  /** The picked table, or the first one when nothing (or a table of another database) is picked. */
  protected current = computed<TableInfo | undefined>(() =>
    this.ws.tables().find((t) => t.name === this.picked()) ?? this.ws.tables()[0]);
  /** The linking columns, written next to the table at the other end so that neighbours do not collide. */
  protected labels = computed(() => {
    const me = this.map().nodes.find((n) => n.name === this.current()?.name);
    return this.map().nodes.flatMap((n) => {
      const mine = this.map().links.filter((l) => me && [l.from, l.to].includes(me.name) && [l.from, l.to].includes(n.name));
      if (!me || n === me || !mine.length) return [];
      return [{ id: n.name, x: n.x, y: n.y < me.y ? n.y + BOX + 18 : n.y > me.y ? n.y - 18 : n.y + BOX + 18, text: mine.map((l) => l.column).join(', ') }];
    });
  });
  /** The links of the picked table as sentences, seen from its side. */
  protected links = computed(() => {
    const me = this.current()?.name;
    return this.ws.tables().flatMap((t) => t.columns.filter((c) => c.references && (t.name === me || c.references.table === me))
      .map((c) => ({ text: `${t.name}.${c.name} matches ${c.references!.table}.${c.references!.column}`,
        other: t.name === me ? c.references!.table : t.name }))).filter((s) => s.other !== me);
  });

  constructor() {
    effect((onCleanup) => {
      const table = this.current(); // also runs again when the tables are reloaded
      if (!table || this.ws.addingData()) return;
      let live = true;
      onCleanup(() => (live = false));
      this.rows.set(null);
      this.problem.set(null);
      this.api.execute(`SELECT * FROM ${table.name} LIMIT 5`)
        .then((r) => live && this.rows.set(r), (e: Error) => live && this.problem.set(e.message));
    });
  }

  protected touches = (l: { from: string; to: string }) => [l.from, l.to].includes(this.current()?.name ?? '');
  protected look = (table: string) => this.ws.compareNothing(`Rows of ${table}`, `SELECT * FROM ${table}`);
}
