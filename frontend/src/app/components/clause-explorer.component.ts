import { Component, computed, effect, inject, signal } from '@angular/core';
import { ClauseCard, Construct, Suggestion } from '../models';
import { Workspace } from '../services/workspace';
import { ClauseDetailComponent } from './clause-detail.component';
import { SqlCodeComponent } from './sql-code.component';

/** Suggestions for the goal: why, when, example, effect, and Preview / Add / Dismiss. */
@Component({
  selector: 'app-suggestions',
  imports: [SqlCodeComponent],
  template: `
    @let a = ws.analysis();
    @if (ws.aiBusy()) { <p class="status busy" role="status">Claude is drafting a query. This can take a little while.</p> }
    @if (ws.aiDraft(); as d) {
      <article class="card">
        <header><h3>AI draft</h3><span class="badge">Check before use</span></header>
        @if (d.explanation) { <p>{{ d.explanation }}</p> }
        @if (d.question) { <p class="ask">{{ d.question }}</p> }
        @for (e of d.errors; track e.message) { <p class="ask">{{ e.message }}</p> }
        @for (t of d.assumptions; track t) { <p class="quiet">Assumed: {{ t }}</p> }
        @if (d.sql; as sql) {
          <app-sql-code [sql]="sql" />
          <footer>
            <button class="btn" (click)="ws.compare('AI draft', sql)">Preview</button>
            <button class="btn" (click)="ws.accept(sql, 'The AI draft')">Use this query</button>
            <button class="btn strong" (click)="ws.useAndRun(sql, 'The AI draft')">Use and run</button>
            <button class="btn plain" (click)="ws.aiDraft.set(null)">Dismiss</button>
          </footer>
        }
      </article>
    }
    @if (a) {
      @switch (a.goal.status) {
        @case ('needs_clarification') { <div class="ask" role="status"><b>One question first</b><p>{{ a.goal.question }}</p></div> }
        @case ('satisfied') { <p class="done" role="status"><b>Your query already does this.</b> {{ ws.result() && !ws.stale() ? 'Its rows are in the results.' : 'Run it to see the rows.' }}</p> }
      }
      @for (t of a.goal.assumptions; track t) { <p class="quiet">{{ t }}</p> }

      @for (g of groups(); track g.key) {
        <h2 class="group-title">{{ g.title }}</h2>
        <p class="quiet group-note">{{ g.note }}</p>
        @for (s of g.items; track s.id) {
          <article class="card" [class.open]="open() === s.id">
            <header><h3>
              @for (w of parts(s.construct); track $index) {
                @if ($index) { <span class="plus" aria-hidden="true">+</span> }<span class="chip chip-{{ family(w) }}">{{ w }}</span>
              }</h3></header>
            <p>{{ s.why_for_this_query }}</p>
            @if (open() === s.id) {
              <h4>Your query would become</h4>
              <app-sql-code [sql]="s.revised_query" [before]="ws.query()" />
              <p class="quiet">Highlighted lines are new or changed. The rows before and after are in the results below.</p>
            } @else {
              <app-sql-code [sql]="s.example" />
            }
            <p><b>What changes</b> {{ s.expected_effect }}</p>
            @if (open() === s.id) { <p><b>When to use it</b> {{ s.when_to_use }}</p> }
            <footer>
              <button class="btn" [attr.aria-expanded]="open() === s.id" (click)="preview(s)">
                {{ open() === s.id ? 'Close preview' : 'Preview' }}</button>
              <button class="btn" (click)="add(s)">{{ s.category === 'required' ? 'Apply fix' : 'Add to query' }}</button>
              <button class="btn strong" (click)="useAndRun(s)">{{ s.category === 'required' ? 'Fix and run' : 'Use and run' }}</button>
              <button class="btn plain" (click)="ws.dismiss(s)">Dismiss</button>
            </footer>
          </article>
        }
      }
      @if (!ws.suggestions().length && a.goal.status !== 'needs_clarification' && a.goal.status !== 'satisfied') {
        <div class="empty">
          @if (ws.errors().length) {
            <h3>Fix the query first</h3><p>The message under the editor says what is missing.</p>
          } @else if (a.unsupported.length) {
            <h3>No suggestions for this query</h3><p>IntelliQuery cannot suggest changes to a query with {{ a.unsupported.join(' and ') }} yet. You can still run it.</p>
          } @else if (!ws.query().trim()) {
            <h3>Start with a question</h3><p>Describe what you want to find out in the box at the top, or type a query.</p>
          } @else {
            <h3>Nothing to add</h3><p>Describe a goal at the top to get suggestions that fit it.</p>
          }
        </div>
      }
      @if (ws.hidden()) { <button class="btn plain" (click)="ws.restore()">Show {{ ws.hidden() }} dismissed</button> }
    } @else if (!ws.offline()) { <p class="status busy">Reading your query…</p> }`,
})
export class SuggestionsComponent {
  protected ws = inject(Workspace);
  protected open = signal<string | null>(null);

  protected groups = computed(() => {
    const all = this.ws.suggestions();
    return [
      { key: 'required', title: 'Needed to make it work', note: 'Without this, the query fails or gives the wrong answer.' },
      { key: 'relevant', title: 'For your goal', note: 'Based on what you asked for and what the tables hold.' },
      { key: 'optional', title: 'Ideas you could try', note: 'All optional. Your query is fine without them.' },
    ].map((g) => ({ ...g, items: all.filter((s) => s.category === g.key) })).filter((g) => g.items.length);
  });

  protected parts = (name: string) => name.split(' + ');
  protected family = familyOf;

  protected preview(s: Suggestion) {
    if (this.open() === s.id) { this.open.set(null); this.ws.comparison.set(null); return; }
    this.open.set(s.id);
    this.ws.compare(s.construct, s.revised_query);
  }

  protected add(s: Suggestion) {
    this.open.set(null);
    this.ws.accept(s.revised_query, this.label(s));
  }

  protected useAndRun(s: Suggestion) {
    this.open.set(null);
    this.ws.useAndRun(s.revised_query, this.label(s));
  }

  private label = (s: Suggestion) => (s.category === 'required' ? 'The fix' : s.construct);
}

function familyOf(name: string): string {
  if (/JOIN|FROM/.test(name)) return 'source';
  if (/WHERE|^(NOT )?IN$|BETWEEN|LIKE|NULL/.test(name)) return 'filter';
  if (/GROUP|HAVING|AVG|SUM|COUNT|MIN|MAX/.test(name)) return 'group';
  if (/ORDER|LIMIT/.test(name)) return 'sort';
  return 'select';
}

/** What is already in the query, explained clause by clause. */
@Component({
  selector: 'app-clause-explorer',
  imports: [ClauseDetailComponent],
  template: `
    @let e = ws.explanation();
    @if (e?.summary) { <section class="summary" aria-live="polite"><h2>In plain English</h2><p>{{ e!.summary }}</p></section> }
    @if (items().length) {
      <h2 class="group-title">Detected in your query</h2>
      <p class="quiet group-note">Choose one to learn it and to see its place in the editor.</p>
      <ul class="clauses">
        @for (i of items(); track $index) {
          <li [class.open]="open() === $index" [class.nested]="i.construct.category !== 'clause' && i.construct.category !== 'join'">
            <button class="clause" [attr.aria-expanded]="open() === $index" (click)="toggle($index, i.construct)"
              (mouseenter)="ws.focus.set(i.construct)" (mouseleave)="ws.focus.set(open() === null ? null : items()[open()!].construct)">
              <span class="chip chip-{{ i.construct.family }}">{{ i.construct.name }}</span>
              <span class="said">{{ i.text ?? i.construct.text }}</span>
            </button>
            @if (open() === $index && i.card) { <app-clause-detail [card]="i.card" [inYourQuery]="i.text" /> }
          </li>
        }
      </ul>
    } @else if (!ws.explaining()) {
      <div class="empty"><h3>No clauses found yet</h3><p>Type a SELECT query, and each part will be explained here.</p></div>
    }
    <details class="library">
      <summary>Learn any clause</summary>
      <div class="chips">
        @for (c of ws.cards(); track c.name) {
          <button class="chip chip-{{ c.family }}" [attr.aria-pressed]="learn()?.name === c.name" (click)="learn.set(learn()?.name === c.name ? null : c)">{{ c.name }}</button>
        }
      </div>
      @if (learn(); as c) { <h3>{{ c.name }}</h3><app-clause-detail [card]="c" /> }
    </details>`,
})
export class ClauseExplorerComponent {
  protected ws = inject(Workspace);
  protected open = signal<number | null>(null);
  protected learn = signal<ClauseCard | null>(null);

  protected items = computed(() => {
    const e = this.ws.explanation();
    if (e?.success && e.breakdown.length && !this.ws.errors().length) {
      return e.breakdown.map((b) => ({ construct: b.construct, text: b.in_your_query as string | null, card: b.card as ClauseCard | undefined }));
    }
    return (this.ws.analysis()?.constructs ?? []).map((construct) => ({
      construct, text: null as string | null, card: this.ws.cards().find((c) => c.name === construct.name),
    }));
  });

  constructor() {
    effect(() => { this.ws.query(); this.open.set(null); });
  }

  protected toggle(i: number, c: Construct) {
    const next = this.open() === i ? null : i;
    this.open.set(next);
    this.ws.focus.set(next === null ? null : c);
  }
}
