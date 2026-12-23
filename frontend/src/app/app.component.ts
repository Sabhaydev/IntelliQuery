import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ClauseExplorerComponent, SuggestionsComponent } from './components/clause-explorer.component';
import { QueryBuilderComponent } from './components/query-builder.component';
import { ResultsPanelComponent } from './components/results-panel.component';
import { PracticeComponent } from './components/practice.component';
import { SchemaExplorerComponent } from './components/schema-explorer.component';
import { SqlEditorComponent } from './components/sql-editor.component';
import { Tab, Workspace } from './services/workspace';

@Component({
  selector: 'app-root',
  imports: [FormsModule, SqlEditorComponent, SuggestionsComponent, ClauseExplorerComponent, QueryBuilderComponent, PracticeComponent, SchemaExplorerComponent, ResultsPanelComponent],
  templateUrl: './app.component.html',
  host: { '[style.--results.px]': 'height()' },
})
export class AppComponent {
  protected ws = inject(Workspace);
  protected draft = '';
  protected consent = false;
  protected height = signal(270);
  protected dark = signal(document.documentElement.dataset['theme'] === 'dark');
  protected tabs: { key: Tab; label: string }[] = [
    { key: 'suggest', label: 'Suggestions' }, { key: 'query', label: 'Your query' },
    { key: 'build', label: 'Build' }, { key: 'practice', label: 'Practice' }, { key: 'tables', label: 'Tables' },
  ];
  protected problems = computed(() => [...this.ws.errors(), ...(this.ws.analysis()?.warnings ?? [])]);

  constructor() {
    let saved: string | null = null;
    try { saved = localStorage.getItem('iq-theme'); } catch { /* storage may be blocked */ }
    this.setTheme(saved ? saved === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches);
    this.ws.start();
  }

  protected ask(goal: string) { this.draft = goal; this.ws.setGoal(goal); }
  protected switchTo(key: string) { this.draft = ''; this.ws.switchTo(key); }
  protected reset() { this.draft = ''; this.ws.reset(); }

  protected toggleTheme() {
    this.setTheme(!this.dark());
    try { localStorage.setItem('iq-theme', this.dark() ? 'dark' : 'light'); } catch { /* not remembered */ }
  }
  private setTheme(dark: boolean) {
    this.dark.set(dark);
    document.documentElement.dataset['theme'] = dark ? 'dark' : 'light';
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
