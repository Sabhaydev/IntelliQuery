import { Component, input } from '@angular/core';
import { ClauseCard } from '../models';
import { SqlCodeComponent } from './sql-code.component';

@Component({
  selector: 'app-clause-detail',
  imports: [SqlCodeComponent],
  template: `
    @let c = card();
    <div class="detail">
      @if (inYourQuery(); as text) { <p class="in-yours"><b>In your query</b> {{ text }}</p> }
      <dl>
        <dt>What it means</dt><dd>{{ c.meaning }}</dd>
        <dt>Why use it</dt><dd>{{ c.why }}</dd>
        <dt>When to use it</dt><dd>{{ c.when }}</dd>
        <dt>Effect on the result</dt><dd>{{ c.result_impact }}</dd>
      </dl>
      <h4>Syntax</h4>
      <app-sql-code [sql]="c.syntax" />
      <h4>Example from the Sample company</h4>
      <app-sql-code [sql]="c.example" />
      <h4>Common mistakes</h4>
      <ul>@for (m of c.mistakes; track m) { <li>{{ m }}</li> }</ul>
    </div>`,
})
export class ClauseDetailComponent {
  readonly card = input.required<ClauseCard>();
  readonly inYourQuery = input<string | null>(null);
}
