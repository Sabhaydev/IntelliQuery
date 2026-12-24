import { Component, computed, inject, signal } from '@angular/core';
import { Challenge } from '../models';
import { SqlApi } from '../services/sql-api';
import { Workspace } from '../services/workspace';
import { SqlCodeComponent } from './sql-code.component';

/** Short tasks to solve in the editor. The server checks the rows, so any correct query passes. */
@Component({
  selector: 'app-practice',
  imports: [SqlCodeComponent],
  template: `
    @if (ws.challenge(); as c) {
      <button class="btn small back" (click)="choose(null)">All challenges</button>
      <article class="card open">
        <header><h3>{{ c.title }}</h3><span class="badge">{{ ws.solved().has(c.id) ? 'Solved' : c.practises }}</span></header>
        <p>{{ c.task }}</p>
        <div aria-live="polite">
          @if (ws.verdict(); as v) { <p [class]="v.passed ? 'done' : 'ask'">{{ v.message }}</p> }
        </div>
        <footer>
          @if (ws.verdict()?.passed && next(); as n) { <button class="btn strong" (click)="choose(n)">Next challenge</button> }
          @else { <button class="btn strong" [disabled]="ws.running()" (click)="ws.check()">Check my query</button> }
          @if (shown() < c.hints.length) { <button class="btn" (click)="shown.set(shown() + 1)">Give me a hint</button> }
          @else if (!answer()) { <button class="btn" (click)="reveal(c)">Show the answer</button> }
        </footer>
        @for (h of c.hints.slice(0, shown()); track h) { <p class="quiet"><b>Hint {{ $index + 1 }}</b>{{ h }}</p> }
        @if (answer(); as sql) { <h4>One possible answer</h4><app-sql-code [sql]="sql" /> }
      </article>
      <p class="quiet">Write your query in the editor. The Tables tab lists every column.</p>
    } @else {
      <h2 class="group-title">Practice on the {{ ws.dataset()?.title?.toLowerCase() }}</h2>
      <p class="quiet group-note">{{ done() }} of {{ ws.challenges().length }} solved. They get harder as you go. Pick the other database for more.</p>
      <ol class="clauses">
        @for (c of ws.challenges(); track c.id) {
          <li><button class="clause challenge" (click)="choose(c)">
            <span><b>{{ c.title }}</b> <span class="quiet">{{ c.practises }}</span></span>
            <span class="badge">{{ ws.solved().has(c.id) ? 'Solved' : '' }}</span></button></li>
        }
      </ol>
    }`,
})
export class PracticeComponent {
  protected ws = inject(Workspace);
  private api = inject(SqlApi);
  protected shown = signal(0);
  protected answer = signal<string | null>(null);

  protected done = computed(() => this.ws.challenges().filter((c) => this.ws.solved().has(c.id)).length);
  protected next = computed(() => {
    const all = this.ws.challenges(), at = all.findIndex((c) => c.id === this.ws.challenge()?.id);
    return [...all.slice(at + 1), ...all.slice(0, at)].find((c) => !this.ws.solved().has(c.id));
  });

  protected choose(c: Challenge | null) {
    this.shown.set(0);
    this.answer.set(null);
    this.ws.pick(c);
  }

  protected async reveal(c: Challenge) {
    try {
      const r = await this.api.answer(c.id);
      if (c === this.ws.challenge()) this.answer.set(r.sql);
    } catch (e) {
      this.ws.say((e as Error).message);
    }
  }
}
