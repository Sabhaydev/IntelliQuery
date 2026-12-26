import { Injectable, computed, inject, signal } from '@angular/core';
import { Analysis, Challenge, ClauseCard, Comparison, Construct, Dataset, Draft, Explanation, Health, Issue, Result, Suggestion, TableInfo, Verdict } from '../models';
import { History, readLink } from './history';
import { Progress } from './progress';
import { SqlApi } from './sql-api';

export type Tab = 'suggest' | 'query' | 'build' | 'practice' | 'tables' | 'history';
const STARTER = 'SELECT employee_name\nFROM employees;';

function savedProgress(): string[] {
  try {
    const saved = JSON.parse(localStorage.getItem('iq-solved') ?? '[]');
    return Array.isArray(saved) ? saved : [];
  } catch { return []; /* storage may be blocked or damaged */ }
}

/** Shared state of the workspace. The query only ever changes through a user action. */
@Injectable({ providedIn: 'root' })
export class Workspace {
  private api = inject(SqlApi);
  private progress = inject(Progress);
  private history = inject(History);

  readonly query = signal(STARTER);
  readonly goal = signal('');
  readonly tab = signal<Tab>('suggest');
  readonly analysis = signal<Analysis | null>(null);
  readonly analyzing = signal(false);
  readonly explanation = signal<Explanation | null>(null);
  readonly explaining = signal(false);
  readonly result = signal<Result | null>(null);
  readonly resultFor = signal('');
  readonly running = signal(false);
  readonly comparison = signal<Comparison | null>(null);
  readonly comparing = signal<string | null>(null);
  readonly dismissed = signal<ReadonlySet<string>>(new Set());
  readonly tables = signal<TableInfo[]>([]);
  readonly datasets = signal<Dataset[]>([]);
  readonly datasetKey = signal('sample');
  readonly dataset = computed(() => this.datasets().find((d) => d.key === this.datasetKey()));
  /** The Tables tab shows the form for adding your own data. */
  readonly addingData = signal(false);
  readonly challenges = signal<Challenge[]>([]);
  readonly challenge = signal<Challenge | null>(null);
  readonly verdict = signal<Verdict | null>(null);
  readonly solved = signal<ReadonlySet<string>>(new Set(savedProgress()));
  readonly cards = signal<ClauseCard[]>([]);
  readonly health = signal<Health | null>(null);
  readonly offline = signal<string | null>(null);
  readonly notice = signal<string | null>(null);
  /** Where the text cursor is in the query, counting a line break as one character. */
  readonly cursor = signal(0);
  readonly focus = signal<Construct | null>(null);
  readonly aiDraft = signal<Draft | null>(null);
  readonly aiBusy = signal(false);

  readonly suggestions = computed(() =>
    (this.analysis()?.suggestions ?? []).filter((s) => !this.dismissed().has(s.id)));
  readonly hidden = computed(() =>
    (this.analysis()?.suggestions ?? []).length - this.suggestions().length);
  readonly errors = computed<Issue[]>(() => this.analysis()?.errors ?? []);
  readonly stale = computed(() => !!this.result() && this.resultFor() !== this.query());

  /** Set by the editor, so accepted changes go through its undo history. */
  replaceText: (sql: string) => void = (sql) => this.edited(sql);
  undo: () => void = () => {};

  private timer?: ReturnType<typeof setTimeout>;
  private turn = 0;
  /** The query left behind in each database, so switching never loses work. */
  private kept = new Map<string, string>();
  private noticeTimer?: ReturnType<typeof setTimeout>;

  async start() {
    try {
      const health = await this.api.health();
      this.health.set(health);
      if (health.status !== 'ok') throw new Error('The sample database is not running. Start it with: npm run db');
      const [datasets, tables, cards, challenges] = await Promise.all(
        [this.api.datasets(), this.api.tables(), this.api.clauses(), this.api.challenges()]);
      this.challenges.set(challenges);
      this.datasets.set(datasets);
      this.tables.set(tables);
      this.cards.set(cards);
      this.offline.set(null);
      if (!await this.openLink()) await this.analyze();
    } catch (e) {
      this.offline.set((e as Error).message);
    }
  }

  /** Puts the query of a shared link in the editor. It is never run by itself. */
  async openLink(): Promise<boolean> {
    const link = readLink(location.hash);
    if (!link) return false;
    history.replaceState(null, '', location.pathname + location.search);
    if (link === 'damaged') { this.say('This link is incomplete. Ask for it again.'); return false; }
    return this.load(link.sql, link.db);
  }

  /** Puts a saved or shared query in the editor, in the database it was written for. */
  async load(sql: string, db: string): Promise<boolean> {
    if (!this.datasets().some((d) => d.key === db)) {
      this.say('This query is for tables that are not here. Add them with “Add your data” first.');
      return false;
    }
    await this.switchTo(db);
    this.replaceText(sql);
    this.comparison.set(null);
    this.say('The saved query is now in your query.');
    await this.analyze();
    return true;
  }

  async copy(text: string, done: string) {
    try { await navigator.clipboard.writeText(text); this.say(done); } catch { this.say('Your browser did not allow copying.'); }
  }

  async switchTo(key: string) {
    if (key === this.datasetKey()) return;
    this.kept.set(this.datasetKey(), this.query());
    this.api.schema = key;
    this.datasetKey.set(key);
    this.clear();
    this.analysis.set(null);
    this.pick(null);
    this.replaceText(this.kept.get(key) ?? this.dataset()!.starter);
    try {
      const [tables, challenges] = await Promise.all([this.api.tables(), this.api.challenges()]);
      if (key !== this.datasetKey()) return; // switched again meanwhile
      this.tables.set(tables);
      this.challenges.set(challenges);
    } catch (e) {
      this.offline.set((e as Error).message);
    }
    await this.analyze();
  }

  addData() {
    this.addingData.set(true);
    this.tab.set('tables');
  }

  /** Your own tables were added, replaced or removed. */
  async tablesChanged() {
    this.datasets.set(await this.api.datasets());
    if (this.datasetKey() !== 'mine') return;
    if (!this.dataset()) { // the last one was removed
      this.kept.delete('mine');
      await this.switchTo('sample');
      this.kept.delete('mine');
      return;
    }
    this.clear();
    this.tables.set(await this.api.tables());
    await this.analyze();
  }

  edited(sql: string) {
    if (sql === this.query()) return;
    this.query.set(sql);
    this.focus.set(null);
    clearTimeout(this.timer);
    this.turn++; // answers about the old text no longer apply
    this.analyzing.set(true);
    this.timer = setTimeout(() => this.analyze(), 450);
  }

  async analyze() {
    clearTimeout(this.timer);
    const turn = ++this.turn;
    this.analyzing.set(true);
    try {
      const found = await this.api.analyze(this.query(), this.goal());
      if (turn !== this.turn) return;
      this.analysis.set(found);
      this.offline.set(null);
      if (this.tab() === 'query') await this.explain();
    } catch (e) {
      if (turn === this.turn) this.offline.set((e as Error).message);
    } finally {
      if (turn === this.turn) this.analyzing.set(false);
    }
  }

  async setGoal(goal: string) {
    this.goal.set(goal.trim());
    this.dismissed.set(new Set());
    this.aiDraft.set(null);
    this.tab.set('suggest');
    await this.analyze();
  }

  async open(tab: Tab) {
    this.tab.set(tab);
    if (tab === 'query') await this.explain();
  }

  async explain() {
    const sql = this.query();
    if (!sql.trim()) { this.explanation.set(null); return; }
    this.explaining.set(true);
    try {
      const text = await this.api.explain(sql);
      if (sql === this.query()) this.explanation.set(text);
    } catch (e) {
      this.offline.set((e as Error).message);
    } finally {
      this.explaining.set(false);
    }
  }

  async run() {
    const sql = this.query();
    if (this.running()) return;
    this.running.set(true);
    this.comparison.set(null);
    try {
      const db = this.datasetKey(), r = await this.api.execute(sql);
      if (r.success) this.history.add(sql, db, r.truncated ? null : r.row_count);
      if (db !== this.datasetKey()) return; // switched meanwhile
      this.result.set(r);
      this.resultFor.set(sql);
      this.offline.set(null);
    } catch (e) {
      this.offline.set((e as Error).message);
    } finally {
      this.running.set(false);
    }
  }

  pick(c: Challenge | null) {
    this.challenge.set(c);
    this.verdict.set(null);
  }

  /** Runs the query and compares its rows with the challenge's answer. */
  async check() {
    const c = this.challenge(), sql = this.query();
    if (!c || this.running()) return;
    this.running.set(true);
    this.comparison.set(null);
    try {
      const v = await this.api.check(c.id, sql);
      if (c !== this.challenge()) return;
      this.verdict.set(v);
      if (v.result.success) this.history.add(sql, this.datasetKey(), v.result.truncated ? null : v.result.row_count);
      this.result.set(v.result);
      this.resultFor.set(sql);
      this.offline.set(null);
      if (v.passed) {
        this.solved.update((s) => new Set(s).add(c.id));
        try { localStorage.setItem('iq-solved', JSON.stringify([...this.solved()])); } catch { /* not remembered */ }
        const won = this.progress.right(c, this.datasetKey(), this.challenges().every((x) => this.solved().has(x.id)));
        if (won.length) this.say(`New badge${won.length > 1 ? 's' : ''}: ${won.map((b) => b.name).join(', ')}.`);
      } else this.progress.wrong(c.id, sql);
    } catch (e) {
      this.offline.set((e as Error).message);
    } finally {
      this.running.set(false);
    }
  }

  /** Runs the current and the proposed query side by side. The editor is not touched. */
  async compare(title: string, revised: string) {
    this.comparing.set(revised);
    try {
      const usable = this.query().trim() && !this.errors().length;
      const [before, after] = await Promise.all([
        usable ? this.api.execute(this.query()) : Promise.resolve(null), this.api.execute(revised),
      ]);
      if (this.comparing() === revised) this.comparison.set({ title, revised, before, after });
    } catch (e) {
      this.offline.set((e as Error).message);
    } finally {
      if (this.comparing() === revised) this.comparing.set(null);
    }
  }

  /** Shows the rows of a query without a "before" side. */
  async compareNothing(title: string, sql: string) {
    this.comparing.set(sql);
    try {
      const after = await this.api.execute(sql);
      if (this.comparing() === sql) this.comparison.set({ title, revised: sql, before: null, after });
    } catch (e) {
      this.offline.set((e as Error).message);
    } finally {
      if (this.comparing() === sql) this.comparing.set(null);
    }
  }

  accept(sql: string, what: string) {
    this.replaceText(sql);
    this.say(`${what} is now in your query.`);
    if (this.comparison()?.revised !== sql) this.comparison.set(null);
  }

  async useAndRun(sql: string, what: string) {
    this.accept(sql, what);
    await this.run();
  }

  dismiss(s: Suggestion) {
    this.dismissed.update((d) => new Set(d).add(s.id));
    if (this.comparison()?.revised === s.revised_query) this.comparison.set(null);
  }

  restore() { this.dismissed.set(new Set()); }

  async format() {
    try {
      const r = await this.api.format(this.query());
      if (r.success && r.sql) this.replaceText(r.sql);
      else this.say(r.errors[0]?.message ?? 'There is nothing to format yet.');
    } catch (e) {
      this.offline.set((e as Error).message);
    }
  }

  private clear() {
    this.goal.set('');
    this.result.set(null);
    this.comparison.set(null);
    this.explanation.set(null);
    this.dismissed.set(new Set());
    this.aiDraft.set(null);
  }

  reset() {
    this.clear();
    this.replaceText(this.dataset()?.starter ?? STARTER);
    this.tab.set('suggest');
    this.analyze();
    this.say('Back to the starting query.');
  }

  async draftWithAi(goal: string) {
    this.aiBusy.set(true);
    this.aiDraft.set(null);
    this.tab.set('suggest');
    try {
      this.aiDraft.set(await this.api.draftWithAi(goal));
    } catch (e) {
      this.say((e as Error).message);
    } finally {
      this.aiBusy.set(false);
    }
  }

  say(text: string) {
    this.notice.set(text);
    clearTimeout(this.noticeTimer);
    this.noticeTimer = setTimeout(() => this.notice.set(null), 7000);
  }
}
