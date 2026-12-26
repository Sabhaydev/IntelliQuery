import { Component, computed, inject, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ClauseExplorerComponent, SuggestionsComponent } from './components/clause-explorer.component';
import { HelpComponent } from './components/help.component';
import { HistoryComponent } from './components/history.component';
import { LiveTableComponent } from './components/live-table.component';
import { QueryBuilderComponent } from './components/query-builder.component';
import { ResultsPanelComponent } from './components/results-panel.component';
import { PracticeComponent } from './components/practice.component';
import { SchemaExplorerComponent } from './components/schema-explorer.component';
import { SqlEditorComponent } from './components/sql-editor.component';
import { Tab, Workspace } from './services/workspace';

@Component({
  selector: 'app-root',
  imports: [FormsModule, HelpComponent, HistoryComponent, LiveTableComponent, SqlEditorComponent, SuggestionsComponent, ClauseExplorerComponent, QueryBuilderComponent, PracticeComponent, SchemaExplorerComponent, ResultsPanelComponent],
  templateUrl: './app.component.html',
  host: { '[style.--results.px]': 'height()', '[class.live-open]': 'live()', '(document:keydown)': 'shortcut($event)', '(window:hashchange)': 'ws.openLink()' },
})
export class AppComponent {
  protected ws = inject(Workspace);
  protected help = viewChild.required(HelpComponent);
  protected draft = '';
  protected consent = false;
  protected height = signal(270);
  protected dark = signal(document.documentElement.dataset['theme'] === 'dark');
  /** The live table is open from the start where there is room for it. */
  protected live = signal(innerWidth >= 1360);
  protected tabs: { key: Tab; label: string }[] = [
    { key: 'suggest', label: 'Suggestions' }, { key: 'query', label: 'Your query' },
    { key: 'build', label: 'Build' }, { key: 'practice', label: 'Practice' }, { key: 'tables', label: 'Tables' },
    { key: 'history', label: 'History' },
  ];
  protected problems = computed(() => [...this.ws.errors(), ...(this.ws.analysis()?.warnings ?? [])]);

  constructor() {
    let saved: string | null = null;
    try { saved = localStorage.getItem('iq-theme'); } catch { /* storage may be blocked */ }
    this.setTheme(saved ? saved === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches);
    try { const live = localStorage.getItem('iq-live'); if (live) this.live.set(live === 'on'); } catch { /* storage may be blocked */ }
    this.ws.start();
  }

  protected ask(goal: string) { this.draft = goal; this.ws.setGoal(goal); }
  protected switchTo(key: string) { this.draft = ''; this.ws.addingData.set(false); this.ws.switchTo(key); }
  protected reset() { this.draft = ''; this.ws.reset(); }

  protected setLive(on: boolean) {
    this.live.set(on);
    try { localStorage.setItem('iq-live', on ? 'on' : 'off'); } catch { /* not remembered */ }
  }

  protected toggleTheme() {
    this.setTheme(!this.dark());
    try { localStorage.setItem('iq-theme', this.dark() ? 'dark' : 'light'); } catch { /* not remembered */ }
  }
  private setTheme(dark: boolean) {
    this.dark.set(dark);
    document.documentElement.dataset['theme'] = dark ? 'dark' : 'light';
  }

  protected shortcut(e: KeyboardEvent) {
    if (e.defaultPrevented || e.isComposing || this.help().isOpen()) return;
    const typing = (e.target as HTMLElement).closest?.('input, textarea, select, [contenteditable], .monaco-editor');
    const alt = e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey, plain = !e.altKey && !e.ctrlKey && !e.metaKey && !typing;
    const tab = alt && /^Digit[1-6]$/.test(e.code) ? this.tabs[Number(e.code.slice(5)) - 1] : null;
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key === 'Enter') this.ws.run();
    else if (tab) { this.ws.open(tab.key); document.getElementById(`tab-${tab.key}`)?.focus(); }
    else if (alt && e.code === 'KeyL') this.setLive(!this.live());
    else if (alt && e.code === 'KeyT') this.toggleTheme();
    else if (plain && e.key === '/') document.getElementById('goal')?.focus();
    else if (plain && e.key === '?') this.help().open();
    else return;
    e.preventDefault();
  }

  protected moveTab(e: KeyboardEvent, i: number) {
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = this.tabs[(i + step + this.tabs.length) % this.tabs.length].key;
    this.ws.open(next);
    document.getElementById(`tab-${next}`)?.focus();
  }

  protected drag(e: PointerEvent) {
    const bar = e.target as HTMLElement, from = e.clientY, start = this.height();
    bar.setPointerCapture(e.pointerId);
    const move = (m: PointerEvent) => this.resize(start + from - m.clientY);
    const stop = () => { bar.removeEventListener('pointermove', move); bar.removeEventListener('pointerup', stop); };
    bar.addEventListener('pointermove', move);
    bar.addEventListener('pointerup', stop);
  }
  protected nudge(e: KeyboardEvent) {
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
    e.preventDefault();
    this.resize(this.height() + (e.key === 'ArrowUp' ? 24 : -24));
  }
  private resize(h: number) { this.height.set(Math.round(Math.max(120, Math.min(h, innerHeight - 380)))); }
}
