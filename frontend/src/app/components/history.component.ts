import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject } from '@angular/core';
import { Entry, History, shareLink } from '../services/history';
import { Workspace } from '../services/workspace';
import { SqlCodeComponent } from './sql-code.component';

/** Past queries, favourites and links to share. */
@Component({
  selector: 'app-history',
  imports: [NgTemplateOutlet, SqlCodeComponent],
  template: `
    <h2 class="group-title">Your current query</h2>
    <div class="row"><button class="btn small" [disabled]="!ws.query().trim() || saved()" (click)="keep()">{{ saved() ? 'In your favourites' : 'Add to favourites' }}</button>
      <button class="btn small" [disabled]="!ws.query().trim()" (click)="share(ws.query(), ws.datasetKey())">Copy link</button></div>
    <p class="quiet">A link opens the query in IntelliQuery at this same address. It holds the SQL, never your rows.</p>

    <h2 class="group-title">Favourites</h2>
    @for (e of history.favourites(); track e.id) { <ng-container [ngTemplateOutlet]="item" [ngTemplateOutletContext]="{ $implicit: e }" /> }
    @empty { <p class="quiet">Queries you want to keep appear here.</p> }

    <h2 class="group-title">Recent</h2>
    @for (e of history.recent(); track e.id) { <ng-container [ngTemplateOutlet]="item" [ngTemplateOutletContext]="{ $implicit: e }" /> }
    @empty { <p class="quiet">Every query that runs is listed here, newest first.</p> }
    @if (history.recent().length) {
      <div class="row"><button class="btn small" (click)="clear()">Clear recent queries</button></div>
      <p class="quiet">The last 50 are kept, in this browser only.</p>
    }

    <ng-template #item let-e>
      <article class="card open past">
        @if (e.star) { <input class="past-name" [value]="e.name" (change)="history.change(e.id, { name: $any($event.target).value.trim() })" maxlength="80" placeholder="Give it a name" aria-label="Name of this favourite"> }
        <app-sql-code [sql]="e.sql" />
        <p class="quiet">{{ title(e) }}, {{ when(e.at) }}@if (e.rows !== null) {, {{ e.rows }} row{{ e.rows === 1 ? '' : 's' }}}</p>
        <footer><button class="btn small strong" (click)="ws.load(e.sql, e.db)">Open</button>
          <button class="btn small" (click)="history.change(e.id, { star: !e.star })">{{ e.star ? 'Remove from favourites' : 'Favourite' }}</button>
          <button class="btn small" (click)="share(e.sql, e.db)">Copy link</button>
          @if (!e.star) { <button class="btn small plain" (click)="history.remove(e.id)">Delete</button> }</footer>
      </article>
    </ng-template>`,
})
export class HistoryComponent {
  protected ws = inject(Workspace);
  protected history = inject(History);

  protected saved = computed(() => {
    const now = this.ws.query().replace(/\r\n/g, '\n').trim();
    return this.history.favourites().some((e) => e.sql === now && e.db === this.ws.datasetKey());
  });
  protected title = (e: Entry) => this.ws.datasets().find((d) => d.key === e.db)?.title ?? 'Tables that are no longer here';
  protected when(at: number) {
    const d = new Date(at), today = new Date().toDateString() === d.toDateString();
    return today ? `today at ${d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}` : d.toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' });
  }
  protected keep() { this.history.add(this.ws.query(), this.ws.datasetKey(), null, true); }
  protected clear() { if (confirm('Clear your recent queries? Favourites stay.')) this.history.clearRecent(); }
  protected share(sql: string, db: string) { this.ws.copy(shareLink(sql, db), 'The link is copied.'); }
}
