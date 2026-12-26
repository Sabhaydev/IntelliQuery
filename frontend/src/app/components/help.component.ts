import { Component, ElementRef, computed, effect, inject, signal, untracked, viewChild } from '@angular/core';
import { Workspace } from '../services/workspace';

const STEPS = [
  { at: '#goal', title: 'Ask in plain English', text: 'Type what you want to find out, or pick an example below the box. IntelliQuery suggests the SQL and explains it.' },
  { at: '.schema', title: 'Choose your data', text: 'Switch between the sample databases here. “Add your data” next to it brings in your own tables.' },
  { at: '.left', title: 'This is your query', text: 'Write or change SQL here. Mistakes are explained below it, and Ctrl + Z always takes a change back.' },
  { at: 'app-live-table', title: 'Watch the table change', text: 'As you type each part of a query, this shows what it does to the rows. Hide it or bring it back whenever you like.' },
  { at: '.tabs', title: 'Learn and build', text: 'See suggestions, get your query explained, build one by dragging columns, practise, or explore how the tables link.' },
  { at: '.btn.run', title: 'Run it', text: 'Your rows appear at the bottom of the page. Queries can only read data, so you cannot break anything.' },
];
const GAP = 14;

/** The guided tour and the list of keyboard shortcuts. */
@Component({
  selector: 'app-help',
  host: { '(window:resize)': 'place()' },
  template: `
    <dialog #help class="help" aria-labelledby="help-title" (click)="outside($event)">
      <h2 id="help-title">Keyboard shortcuts</h2>
      <dl>@for (s of shortcuts; track s[1]) { <dt>@for (k of s[0].split(' '); track $index) { <kbd>{{ k }}</kbd> }</dt><dd>{{ s[1] }}</dd> }</dl>
      <div class="row"><button class="btn strong" (click)="start()">Take the tour</button><button class="btn" (click)="closeHelp()">Close</button></div>
    </dialog>

    <dialog #tour class="tour" aria-labelledby="tour-title" aria-describedby="tour-text" (cancel)="$event.preventDefault(); finish()">
      <div class="spotlight" [style.left.px]="spot().x" [style.top.px]="spot().y" [style.width.px]="spot().w" [style.height.px]="spot().h"></div>
      <div #card class="tour-card" [style.left.px]="spot().cx" [style.top.px]="spot().cy">
        <p class="quiet">{{ step() + 1 }} of {{ steps.length }}</p>
        <h2 id="tour-title" aria-live="polite">{{ now().title }}</h2><p id="tour-text">{{ now().text }}</p>
        <div class="row">
          <button #forward class="btn strong" (click)="go(1)">{{ step() === steps.length - 1 ? 'Start exploring' : 'Next' }}</button>
          @if (step()) { <button class="btn" (click)="go(-1)">Back</button> }
          @if (step() < steps.length - 1) { <button class="btn plain" (click)="finish()">Skip the tour</button> }
        </div>
      </div>
    </dialog>`,
})
export class HelpComponent {
  private ws = inject(Workspace);
  private help = viewChild.required<ElementRef<HTMLDialogElement>>('help');
  private tour = viewChild.required<ElementRef<HTMLDialogElement>>('tour');
  private card = viewChild.required<ElementRef<HTMLElement>>('card');
  private forward = viewChild.required<ElementRef<HTMLButtonElement>>('forward');
  protected steps = STEPS;
  protected step = signal(0);
  protected now = computed(() => STEPS[this.step()]);
  protected spot = signal({ x: 0, y: 0, w: 0, h: 0, cx: 0, cy: 0 });
  protected shortcuts = [
    ['Ctrl Enter', 'Run the query'], ['/', 'Go to the question box'], ['Alt 1–6', 'Open a tab, from Suggestions to History'],
    ['Alt L', 'Show or hide the live table'], ['Alt T', 'Switch between light and dark'], ['Ctrl Space', 'Show suggestions while typing SQL'], ['Ctrl Z', 'Undo a change in the editor'], ['?', 'Open this list'],
  ];

  constructor() {
    const first = effect(() => { // once, on the first visit, when the page has something to show
      if (!this.ws.analysis() || this.ws.offline()) return;
      first.destroy();
      let seen = true;
      try { seen = !!localStorage.getItem('iq-tour'); } catch { /* it could not be remembered, so do not insist */ }
      if (!seen) untracked(() => this.start());
    });
  }

  isOpen = () => this.help().nativeElement.open || this.tour().nativeElement.open;
  open() { if (!this.isOpen()) this.help().nativeElement.showModal(); }
  protected closeHelp() { this.help().nativeElement.close(); }
  protected outside(e: MouseEvent) { if (e.target === e.currentTarget) this.closeHelp(); }

  start() {
    this.closeHelp();
    this.step.set(0);
    this.tour().nativeElement.showModal();
    this.show();
  }
  protected go(by: number) {
    if (this.step() + by >= STEPS.length) { this.finish(); return; }
    this.step.update((s) => s + by);
    this.show();
  }
  protected finish() {
    this.tour().nativeElement.close();
    try { localStorage.setItem('iq-tour', 'done'); } catch { /* not remembered */ }
    if (matchMedia('(max-width: 900px)').matches) scrollTo(0, 0);
    document.getElementById('goal')?.focus({ preventScroll: true });
  }

  private show() {
    document.querySelector(this.now().at)?.scrollIntoView({ block: 'center' });
    setTimeout(() => { this.place(); this.forward().nativeElement.focus({ preventScroll: true }); }); // after the new text is laid out
  }

  /** Puts the light on the step's target and the card where it fits: below, above, or inside a large target. */
  protected place() {
    if (!this.tour().nativeElement.open) return;
    const t = document.querySelector(this.now().at)?.getBoundingClientRect();
    if (!t) return;
    const c = this.card().nativeElement.getBoundingClientRect(), edge = (v: number, most: number) => Math.max(GAP, Math.min(v, most - GAP));
    const x = Math.max(4, t.left - 6), y = Math.max(4, t.top - 6);
    const w = Math.min(innerWidth - 4, t.right + 6) - x, h = Math.min(innerHeight - 4, t.bottom + 6) - y;
    const below = y + h + GAP, above = y - GAP - c.height;
    const cy = below + c.height + GAP <= innerHeight ? below : above >= GAP ? above : y + h - c.height - GAP;
    this.spot.set({ x, y, w, h, cx: edge(x, innerWidth - c.width), cy: edge(cy, innerHeight - c.height) });
  }
}
