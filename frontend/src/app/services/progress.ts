import { Injectable, computed, signal } from '@angular/core';
import { Challenge } from '../models';

interface Saved {
  tries: Record<string, number>; // wrong answers so far
  hints: Record<string, number>; // hints opened
  peeked: string[];
  earned: string[];
  days: string[]; // days with a solved challenge, oldest first
}
export interface Badge { key: string; name: string; how: string; }
export const TRIES_FOR_ANSWER = 3;
export const BADGES: Badge[] = [
  { key: 'first', name: 'First steps', how: 'Solve a challenge' },
  { key: 'alone', name: 'On your own', how: 'Solve one without hints or the answer' },
  { key: 'once', name: 'First try', how: 'Get one right the first time you check it' },
  { key: 'hard', name: 'Hard one', how: 'Solve a Hard challenge without seeing the answer' },
  { key: 'sample', name: 'Company expert', how: 'Solve every Sample company challenge' },
  { key: 'shop', name: 'Shop expert', how: 'Solve every Online shop challenge' },
  { key: 'streak3', name: 'Three in a row', how: 'Solve a challenge three days running' },
  { key: 'streak7', name: 'Whole week', how: 'Solve a challenge seven days running' },
];
const KEY = 'iq-practice';

const day = (back = 0) => {
  const d = new Date();
  d.setDate(d.getDate() - back);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

function load(): Saved {
  let s: Partial<Saved> = {};
  try { s = JSON.parse(localStorage.getItem(KEY) ?? '{}') ?? {}; } catch { /* storage may be blocked or damaged */ }
  const list = (v: unknown) => (Array.isArray(v) ? v.filter((x) => typeof x === 'string') : []);
  const counts = (v: unknown) => (v && typeof v === 'object' && !Array.isArray(v) ? v as Record<string, number> : {});
  return { tries: counts(s.tries), hints: counts(s.hints), peeked: list(s.peeked), earned: list(s.earned), days: list(s.days) };
}

/** Tries, hints, badges and the daily streak. Stored in this browser only. */
@Injectable({ providedIn: 'root' })
export class Progress {
  private saved = signal<Saved>(load());
  private lastWrong = '';

  readonly earned = computed(() => new Set(this.saved().earned));
  readonly practisedToday = computed(() => this.saved().days.includes(day()));
  readonly streak = computed(() => {
    const days = new Set(this.saved().days);
    let n = 0;
    for (let back = days.has(day()) ? 0 : 1; days.has(day(back)); back++) n++; // today still counts as open
    return n;
  });

  tries = (id: string) => this.saved().tries[id] ?? 0;
  hints = (id: string) => this.saved().hints[id] ?? 0;
  /** Wrong answers still needed before the next hint, or before the answer once the hints are used up. */
  untilNext = (c: Challenge) => Math.max(0, (this.hints(c.id) < c.hints.length ? this.hints(c.id) : TRIES_FOR_ANSWER) - this.tries(c.id));

  openHint(id: string) { this.save({ hints: { ...this.saved().hints, [id]: this.hints(id) + 1 } }); }
  peek(id: string) { this.save({ peeked: [...new Set([...this.saved().peeked, id])] }); }

  wrong(id: string, sql: string) {
    const attempt = `${id} ${sql.trim()}`;
    if (attempt === this.lastWrong) return; // pressing Check again on the same query is not another try
    this.lastWrong = attempt;
    this.save({ tries: { ...this.saved().tries, [id]: this.tries(id) + 1 } });
  }

  /** Records a solved challenge and returns the badges it earned. */
  right(c: Challenge, database: string, solvedAll: boolean): Badge[] {
    const s = this.saved(), today = day(), peeked = s.peeked.includes(c.id);
    if (!s.days.includes(today)) this.save({ days: [...s.days, today].sort().slice(-60) });
    const got = [
      'first',
      !peeked && !this.hints(c.id) && 'alone',
      !peeked && !this.tries(c.id) && 'once',
      !peeked && c.level === 'Hard' && 'hard',
      solvedAll && database,
      this.streak() >= 3 && 'streak3',
      this.streak() >= 7 && 'streak7',
    ];
    const fresh = BADGES.filter((b) => got.includes(b.key) && !this.earned().has(b.key));
    if (fresh.length) this.save({ earned: [...s.earned, ...fresh.map((b) => b.key)] });
    return fresh;
  }

  private save(part: Partial<Saved>) {
    this.saved.update((s) => ({ ...s, ...part }));
    try { localStorage.setItem(KEY, JSON.stringify(this.saved())); } catch { /* not remembered */ }
  }
}
