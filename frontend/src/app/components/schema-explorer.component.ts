import { Component, inject } from '@angular/core';
import { Workspace } from '../services/workspace';

@Component({
  selector: 'app-schema-explorer',
  template: `
    <h2 class="group-title">Sample company database</h2>
    <p class="quiet group-note">Three small tables. A link shows which columns connect them.</p>
    @for (t of ws.tables(); track t.name) {
      <section class="table-card">
        <header><h3>{{ t.name }}</h3>
          <button class="btn small" (click)="look(t.name)" [attr.aria-label]="'See the rows of ' + t.name">See its rows</button></header>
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
    }`,
})
export class SchemaExplorerComponent {
  protected ws = inject(Workspace);
  protected look = (table: string) => this.ws.compareNothing(`Rows of ${table}`, `SELECT * FROM ${table}`);
}
