import { Component, ElementRef, afterNextRender, computed, inject, input, linkedSignal, signal, viewChild, DestroyRef } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Cell, Result } from '../models';
import { download, picture } from '../services/export';
import { Workspace } from '../services/workspace';

interface Point { label: string; value: number; }
const MOST_BARS = 30, ROW = 28, BAR = 18, TALL = 240;
const show = (v: number) => v.toLocaleString('en', { maximumFractionDigits: 2 });
const short = (v: number) => (Math.abs(v) >= 10_000 ? v.toLocaleString('en', { notation: 'compact', maximumFractionDigits: 1 }) : show(v));
const isDate = (v: Cell) => typeof v === 'string' && /^\d{4}-\d\d-\d\d/.test(v);
const time = (v: Cell) => (typeof v === 'number' ? v : Date.parse(String(v).replace(' ', 'T')));

/** One number per row, as bars, or as a line when the rows follow dates or numbers. */
@Component({
  selector: 'app-result-chart',
  imports: [FormsModule],
  template: `
    @if (!numbers().length) {
      <div class="empty"><h3>Nothing to draw yet</h3><p>A chart needs a column of numbers. Try counting rows, or adding up or averaging a column.</p></div>
    } @else {
      <div class="chart-bar">
        <label>Show <select [ngModel]="value()" (ngModelChange)="value.set(+$event)">@for (i of numbers(); track i) { <option [value]="i">{{ result().columns[i] }}</option> }</select></label>
        @if (labels().length) { <label>for each <select [ngModel]="label()" (ngModelChange)="label.set(+$event)">@for (i of labels(); track i) { <option [value]="i">{{ result().columns[i] }}</option> }</select></label> }
        @if (canLine()) { <label>as <select [ngModel]="line() ? 'line' : 'bars'" (ngModelChange)="shape.set($event)"><option value="line">a line</option><option value="bars">bars</option></select></label> }
        <button class="btn small" [disabled]="!points().length" (click)="save()">Download picture</button>
      </div>
      <div #box class="chart">
        @if (!points().length) { <p class="quiet">Every value in this column is missing.</p> }
        @else {
          <svg #svg [attr.width]="width()" [attr.height]="height()" role="img" tabindex="0" [attr.aria-label]="summary()"
            (pointermove)="find($event)" (pointerleave)="at.set(null)" (blur)="at.set(null)" (keydown)="step($event)">
            @if (line()) {
              @for (t of plot().ticks; track t.y) { <line class="gridline" [attr.x1]="plot().left" [attr.x2]="width()" [attr.y1]="t.y" [attr.y2]="t.y"/><text class="tick" text-anchor="end" [attr.x]="plot().left - 8" [attr.y]="t.y + 4">{{ t.text }}</text> }
              @for (t of plot().under; track $index) { <text class="tick" [attr.text-anchor]="t.anchor" [attr.x]="t.x" [attr.y]="height() - 4">{{ t.text }}</text> }
              @if (spot(); as s) { <line class="cross pointer" [attr.x1]="s.x" [attr.x2]="s.x" y1="8" [attr.y2]="height() - 26"/> }
              <polyline class="data-line" [attr.points]="plot().path"/>
              @for (d of plot().ends; track $index) { <circle class="dot" r="4" [attr.cx]="d.x" [attr.cy]="d.y"/> }
              @if (spot(); as s) { <circle class="dot pointer" r="5" [attr.cx]="s.x" [attr.cy]="s.y"/> }
            } @else {
              @for (b of bars(); track $index) {
                <text class="name" text-anchor="end" [attr.x]="b.nameX" [attr.y]="b.y + 14">{{ b.name }}</text>
                <path class="bar" [class.on]="at() === $index" [attr.d]="b.path"/>
                <text class="value" [attr.x]="b.valueX" [attr.y]="b.y + 14">{{ b.value }}</text>
              }
              <line class="baseline" [attr.x1]="zero()" [attr.x2]="zero()" y1="0" [attr.y2]="height()"/>
            }
          </svg>
          @if (spot(); as s) { <div class="tip" [style.left.px]="s.tipX" [style.top.px]="s.tipY" role="status"><b>{{ s.value }}</b> {{ s.label }}</div> }
        }
      </div>
      @if (note(); as n) { <p class="quiet">{{ n }}</p> }
    }`,
})
export class ResultChartComponent {
  readonly result = input.required<Result>();
  private ws = inject(Workspace);
  private box = viewChild<ElementRef<HTMLElement>>('box');
  private svg = viewChild<ElementRef<SVGSVGElement>>('svg');
  protected width = signal(600);
  protected at = signal<number | null>(null);

  private column = (i: number) => this.result().rows.map((r) => r[i]);
  protected numbers = computed(() => this.result().columns.map((_, i) => i).filter((i) => {
    const there = this.column(i).filter((v) => v !== null);
    return there.length > 0 && there.every((v) => typeof v === 'number');
  }));
  private isKey = (i: number) => /(^|_)id$/i.test(this.result().columns[i]);
  // the choices start afresh when a query returns other columns
  private shape0 = computed(() => JSON.stringify([this.result().columns, this.numbers()]));
  protected value = linkedSignal({ source: this.shape0, computation: () => {
    const real = this.numbers().filter((i) => !this.isKey(i));
    return real[real.length - 1] ?? this.numbers()[0] ?? -1; // totals and averages usually come last
  } });
  protected labels = computed(() => this.result().columns.map((_, i) => i).filter((i) => i !== this.value()));
  protected label = linkedSignal<string, number>({ source: computed(() => this.shape0() + this.value()), computation: (_, before) => {
    const all = this.labels();
    if (before && all.includes(before.value)) return before.value;
    return all.find((i) => !this.numbers().includes(i)) ?? all.find((i) => !this.isKey(i)) ?? all[0] ?? -1;
  } });
  protected shape = linkedSignal<string, string>({ source: this.shape0, computation: () => '' });

  /** Rows with a value. A missing number is left out, never drawn as zero. */
  private rows = computed(() => this.result().rows.filter((r) => r[this.value()] !== null));
  protected canLine = computed(() => {
    const seen = this.rows().map((r) => r[this.label()]);
    return this.label() >= 0 && seen.length > 2 && new Set(seen).size === seen.length && (seen.every(isDate) || seen.every((v) => typeof v === 'number'));
  });
  protected line = computed(() => this.canLine() && (this.shape() ? this.shape() === 'line' : isDate(this.rows()[0][this.label()])));
  protected points = computed<Point[]>(() => {
    const l = this.label(), rows = this.line() ? [...this.rows()].sort((a, b) => time(a[l]) - time(b[l])) : this.rows().slice(0, MOST_BARS);
    return rows.map((r, i) => ({ value: r[this.value()] as number, label: l < 0 ? `Row ${i + 1}` : r[l] === null ? 'NULL' : String(r[l]) }));
  });
  protected note = computed(() => {
    const missing = this.result().rows.length - this.rows().length, all = this.rows().length, said: string[] = [];
    if (!this.line() && all > MOST_BARS) said.push(`The first ${MOST_BARS} of ${all} rows are drawn. Sort your query to choose which come first.`);
    if (missing) said.push(`${missing} row${missing === 1 ? ' has' : 's have'} no value and ${missing === 1 ? 'is' : 'are'} left out.`);
    if (this.result().truncated) said.push(`Your query returns more rows than the ${this.result().row_count} loaded here.`);
    return said.join(' ');
  });
  protected height = computed(() => (this.line() ? TALL : this.points().length * ROW));
  protected summary = computed(() => {
    const p = this.points(), c = this.result().columns, top = p.reduce((a, b) => (b.value > a.value ? b : a)), low = p.reduce((a, b) => (b.value < a.value ? b : a));
    return `${this.line() ? 'Line' : 'Bar'} chart of ${c[this.value()]}${this.label() < 0 ? '' : ` for each ${c[this.label()]}`}. Highest ${show(top.value)}, ${top.label}. Lowest ${show(low.value)}, ${low.label}. Use the arrow keys to read each value.`;
  });

  // ---- bars
  private frame = computed(() => {
    const p = this.points(), v = p.map((x) => x.value), low = Math.min(0, ...v), high = Math.max(0, ...v);
    const names = Math.min(this.width() * 0.38, Math.max(...p.map((x) => x.label.length)) * 8 + 4);
    const ends = Math.max(...v.map((x) => show(x).length)) * 8.5 + 10;
    const left = names + 10 + (low < 0 ? ends : 0), room = Math.max(20, this.width() - left - ends);
    return { names, x: (n: number) => left + ((n - low) / (high - low || 1)) * room };
  });
  protected zero = computed(() => this.frame().x(0));
  protected bars = computed(() => {
    const { names, x } = this.frame(), most = Math.max(3, Math.floor(names / 8)), zero = x(0);
    return this.points().map((p, i) => {
      const y = i * ROW + (ROW - BAR) / 2, end = x(p.value), len = Math.abs(end - zero), r = Math.min(4, len), s = end < zero ? -1 : 1;
      return {
        y, name: p.label.length > most ? p.label.slice(0, most - 1) + '…' : p.label, nameX: names, value: show(p.value),
        valueX: s > 0 ? end + 6 : end - 6 - show(p.value).length * 8.5, end,
        path: len ? `M${zero} ${y}H${end - s * r}Q${end} ${y} ${end} ${y + r}V${y + BAR - r}Q${end} ${y + BAR} ${end - s * r} ${y + BAR}H${zero}Z` : '',
      };
    });
  });

  // ---- line
  protected plot = computed(() => {
    const p = this.points(), v = p.map((x) => x.value), low = Math.min(0, ...v), high = Math.max(0, ...v);
    const rough = (high - low || 1) / 4, ten = 10 ** Math.floor(Math.log10(rough)), gap = [1, 2, 2.5, 5, 10].map((n) => n * ten).find((n) => n >= rough)!;
    const from = Math.floor(low / gap) * gap, to = Math.max(from + gap, Math.ceil(high / gap) * gap);
    const y = (n: number) => 8 + (1 - (n - from) / (to - from)) * (TALL - 34);
    const marks = Array.from({ length: Math.round((to - from) / gap) + 1 }, (_, i) => from + i * gap);
    const left = Math.max(...marks.map((m) => short(m).length)) * 8 + 12, right = this.width() - 8;
    const t = p.map((x) => time(/^-?[\d.]+$/.test(x.label) ? Number(x.label) : x.label)), first = t[0], last = t[t.length - 1];
    const spots = p.map((d, i) => ({ x: left + 4 + ((t[i] - first) / (last - first || 1)) * (right - left - 4), y: y(d.value) }));
    const every = Math.max(1, Math.min(4, Math.floor((right - left) / 130)));
    const under = Array.from({ length: every + 1 }, (_, k) => {
      const want = spots[0].x + (k / every) * (spots[spots.length - 1].x - spots[0].x);
      const i = k === 0 ? 0 : k === every ? p.length - 1 : spots.reduce((b, s, j) => (Math.abs(s.x - want) < Math.abs(spots[b].x - want) ? j : b), 0);
      return { i, x: spots[i].x, text: p[i].label.slice(0, 10), anchor: k === 0 ? 'start' : k === every ? 'end' : 'middle' };
    }).filter((u, k, all) => k === 0 || k === every || u.x - all[0].x > 110 && all[every].x - u.x > 110 && (k < 2 || u.x - all[k - 1].x > 80));
    return { left, spots, under, path: spots.map((s) => `${s.x},${s.y}`).join(' '), ends: spots.length <= 40 ? spots : [spots[spots.length - 1]], ticks: marks.map((m) => ({ y: y(m), text: short(m) })) };
  });

  // ---- reading one value
  protected spot = computed(() => {
    const i = this.at(), p = i === null ? undefined : this.points()[i];
    if (i === null || !p) return null;
    const s = this.line() ? this.plot().spots[i] : { x: this.bars()[i].end, y: this.bars()[i].y };
    return { ...s, value: show(p.value), label: p.label, tipX: Math.max(0, Math.min(s.x + 12, this.width() - 190)), tipY: Math.max(0, this.line() ? s.y - 44 : s.y + BAR + 4) };
  });
  protected find(e: PointerEvent) {
    const r = this.svg()!.nativeElement.getBoundingClientRect(), x = e.clientX - r.left;
    this.at.set(this.line() ? this.plot().spots.reduce((b, s, i, all) => (Math.abs(s.x - x) < Math.abs(all[b].x - x) ? i : b), 0)
      : Math.max(0, Math.min(this.points().length - 1, Math.floor((e.clientY - r.top) / ROW))));
  }
  protected step(e: KeyboardEvent) {
    const by = ['ArrowRight', 'ArrowDown'].includes(e.key) ? 1 : ['ArrowLeft', 'ArrowUp'].includes(e.key) ? -1 : 0;
    if (!by) return;
    e.preventDefault();
    this.at.update((i) => (i === null ? 0 : Math.max(0, Math.min(this.points().length - 1, i + by))));
  }

  protected async save() {
    try {
      const paper = getComputedStyle(document.documentElement).getPropertyValue('--surface').trim();
      download(await picture(this.svg()!.nativeElement, paper), `${this.result().columns[this.value()]}-chart.png`);
    } catch { this.ws.say('The picture could not be made in this browser.'); }
  }

  constructor() {
    const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
    const watch = new ResizeObserver(() => { if (host.clientWidth) this.width.set(Math.max(240, Math.min(host.clientWidth, 900))); });
    afterNextRender(() => watch.observe(host));
    inject(DestroyRef).onDestroy(() => watch.disconnect());
  }
}
