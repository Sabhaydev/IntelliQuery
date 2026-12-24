import { Component, computed, inject, signal } from '@angular/core';
import { Challenge } from '../models';
import { BADGES, Progress } from '../services/progress';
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
        <header><h3>{{ c.title }}</h3><span class="badge">{{ c.level }}, {{ ws.solved().has(c.id) ? 'solved' : c.practises }}</span></header>
        <p>{{ c.task }}</p>
        <div aria-live="polite">
          @if (ws.verdict(); as v) { <p [class]="v.passed ? 'done' : 'ask'">{{ v.message }}</p> }
        </div>
        <footer>
          @if (ws.verdict()?.passed && next(); as n) { <button class="btn strong" (click)="choose(n)">Next challenge</button> }
          @else { <button class="btn strong" [disabled]="ws.running()" (click)="ws.check()">Check my query</button> }
          @if (more(c)) {
            <button class="btn" [disabled]="wait(c) > 0" (click)="progress.openHint(c.id)">{{ progress.hints(c.id) ? 'Another hint' : 'Give me a hint' }}</button>
          } @else if (!answer()) { <button class="btn" [disabled]="wait(c) > 0" (click)="reveal(c)">Show the answer</button> }
        </footer>
        @if (wait(c); as n) { @if (!answer()) {
          <p class="quiet">{{ more(c) ? 'The next hint' : 'The answer' }} opens after {{ n === 1 ? 'one more try' : n + ' more tries' }}. Change your query and check it.</p> } }
        @for (h of c.hints.slice(0, progress.hints(c.id)); track h) { <p class="quiet"><b>Hint {{ $index + 1 }}</b>{{ h }}</p> }
        @if (answer(); as sql) { <h4>One possible answer</h4><app-sql-code [sql]="sql" /> }
      </article>
      <p class="quiet">Write your query in the editor. The Tables tab lists every column.</p>
    } @else if (!ws.challenges().length) {
      <div class="empty"><h3>No challenges for your own tables</h3><p>Pick Sample company or Online shop in the Database menu to practise.</p></div>
    } @else {
      <h2 class="group-title">Practice on the {{ ws.dataset()?.title?.toLowerCase() }}</h2>
      <div class="progress"><progress [value]="done()" [max]="ws.challenges().length" aria-label="Challenges solved"></progress><b>{{ done() }} of {{ ws.challenges().length }}</b></div>
      <p>@if (progress.streak(); as n) { <b>{{ n }} day streak.</b> {{ progress.practisedToday() ? 'Come back tomorrow to keep it going.' : 'Solve one today to keep it going.' }} }
        @else { Solve one today to start a streak. Challenges you solved before count too. }</p>
      @for (level of levels(); track level.name) {
        <h3>{{ level.name }}</h3>
        <ul class="clauses">
          @for (c of level.items; track c.id) {
            <li><button class="clause challenge" (click)="choose(c)">
              <span><b>{{ c.title }}</b> <span class="quiet">{{ c.practises }}</span></span>
              <span class="badge">{{ ws.solved().has(c.id) ? 'Solved' : progress.tries(c.id) ? 'Started' : '' }}</span></button></li>
          }
        </ul>
      }
      <h3>Badges <span class="quiet">{{ progress.earned().size }} of {{ badges.length }}</span></h3>
      <ul class="badges">
        @for (b of badges; track b.key) {
          <li [class.earned]="progress.earned().has(b.key)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.4l-5.9 3.1 1.2-6.5L2.5 9.4l6.6-.9z"/></svg>
            <div><b>{{ b.name }}</b><span class="sr">{{ progress.earned().has(b.key) ? ', earned.' : ', not earned yet.' }}</span><p class="quiet">{{ b.how }}</p></div></li>
        }
      </ul>
      <p class="quiet">Pick the other database for more challenges. Progress is kept in this browser.</p>
    }`,
})
export class PracticeComponent {
  protected ws = inject(Workspace);
  protected progress = inject(Progress);
  private api = inject(SqlApi);
  protected badges = BADGES;
  protected answer = signal<string | null>(null);

  protected done = computed(() => this.ws.challenges().filter((c) => this.ws.solved().has(c.id)).length);
  protected levels = computed(() => (['Easy', 'Medium', 'Hard'] as const)
    .map((name) => ({ name, items: this.ws.challenges().filter((c) => c.level === name) })).filter((l) => l.items.length));
  protected next = computed(() => {
    const all = this.ws.challenges(), at = all.findIndex((c) => c.id === this.ws.challenge()?.id);
    return [...all.slice(at + 1), ...all.slice(0, at)].find((c) => !this.ws.solved().has(c.id));
  });
  protected more = (c: Challenge) => this.progress.hints(c.id) < c.hints.length;
  protected wait = (c: Challenge) => (this.ws.solved().has(c.id) ? 0 : this.progress.untilNext(c));

  protected choose(c: Challenge | null) {
    this.answer.set(null);
    this.ws.pick(c);
  }

  protected async reveal(c: Challenge) {
    try {
      const r = await this.api.answer(c.id);
      if (!this.ws.solved().has(c.id)) this.progress.peek(c.id);
      if (c === this.ws.challenge()) this.answer.set(r.sql);
    } catch (e) {
      this.ws.say((e as Error).message);
    }
  }
}
