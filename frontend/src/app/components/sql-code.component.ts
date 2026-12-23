import { Component, computed, input } from '@angular/core';

const FAMILY: Record<string, string> = {
  SELECT: 'select', DISTINCT: 'select', FROM: 'source', JOIN: 'source', INNER: 'source', LEFT: 'source', RIGHT: 'source',
  FULL: 'source', OUTER: 'source', ON: 'source', WHERE: 'filter', AND: 'filter', OR: 'filter', NOT: 'filter', IN: 'filter',
  BETWEEN: 'filter', LIKE: 'filter', IS: 'filter', NULL: 'filter', GROUP: 'group', HAVING: 'group', COUNT: 'group', SUM: 'group',
  AVG: 'group', MIN: 'group', MAX: 'group', ORDER: 'sort', LIMIT: 'sort', OFFSET: 'sort', ASC: 'sort', DESC: 'sort',
};
interface Piece { text: string; family: string | null; }

/** Read-only SQL with the same colours as the editor. Marks lines that are new compared with 'before'. */
@Component({
  selector: 'app-sql-code',
  template: `<pre class="code" tabindex="0"><code>@for (line of lines(); track $index) {<span class="line" [class.new]="line.added">@if (line.added) {<span class="sr">Added: </span>}@for (p of line.pieces; track $index) {<span [class]="p.family ? 'kw kw-' + p.family : ''">{{ p.text }}</span>}
</span>}</code></pre>`,
})
export class SqlCodeComponent {
  readonly sql = input.required<string>();
  readonly before = input<string | null>(null);

  protected lines = computed(() => {
    const clean = (s: string) => s.trim().replace(/;$/, '').replace(/\s+/g, ' ').toLowerCase();
    const old = this.before() === null ? null : new Set(this.before()!.split('\n').map(clean));
    let by = 'sort';
    return this.sql().split('\n').map((text) => ({
      added: !!old && !!text.trim() && !old.has(clean(text)),
      pieces: (text.match(/'(?:[^']|'')*'|\w+|[^\w']+|'/g) ?? ['']).map((t): Piece => {
        const word = t.toUpperCase();
        if (word === 'BY') return { text: t, family: by };
        const family = FAMILY[word] ?? null;
        if (word === 'GROUP' || word === 'ORDER') by = family!;
        return { text: t, family: t.startsWith("'") ? null : family };
      }),
    }));
  });
}
