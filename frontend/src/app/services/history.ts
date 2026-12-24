import { Injectable, computed, signal } from '@angular/core';

export interface Entry { id: string; sql: string; db: string; rows: number | null; at: number; star: boolean; name: string; }
const KEY = 'iq-history', KEEP = 50;
const same = (a: string) => a.replace(/\r\n/g, '\n').trim();

function load(): Entry[] {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? '[]');
    return (Array.isArray(saved) ? saved : [])
      .filter((e) => e && [e.id, e.sql, e.db].every((v) => typeof v === 'string') && typeof e.at === 'number')
      .map((e) => ({ id: e.id, sql: e.sql, db: e.db, at: e.at, rows: typeof e.rows === 'number' ? e.rows : null, star: e.star === true, name: typeof e.name === 'string' ? e.name : '' }));
  } catch { return []; /* storage may be blocked or damaged */ }
}

/** Queries that ran, newest first, and the favourites among them. Stored in this browser only; rows are never kept. */
@Injectable({ providedIn: 'root' })
export class History {
  readonly all = signal<Entry[]>(load());
  readonly favourites = computed(() => this.all().filter((e) => e.star));
  readonly recent = computed(() => this.all().filter((e) => !e.star));

  /** Running the same query again moves it to the top instead of listing it twice. */
  add(sql: string, db: string, rows: number | null, star = false) {
    const text = same(sql);
    if (!text) return;
    const old = this.all().find((e) => e.sql === text && e.db === db);
    const entry: Entry = { id: old?.id ?? `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`, sql: text, db,
      rows: rows ?? old?.rows ?? null, at: Date.now(), star: star || !!old?.star, name: old?.name ?? '' };
    this.save([entry, ...this.all().filter((e) => e !== old)]);
  }
  change(id: string, part: Partial<Pick<Entry, 'star' | 'name'>>) { this.save(this.all().map((e) => (e.id === id ? { ...e, ...part } : e))); }
  remove(id: string) { this.save(this.all().filter((e) => e.id !== id)); }
  clearRecent() { this.save(this.favourites()); }

  private save(list: Entry[]) {
    let left = KEEP;
    this.all.set(list.filter((e) => e.star || left-- > 0));
    try { localStorage.setItem(KEY, JSON.stringify(this.all())); } catch { /* not remembered */ }
  }
}

/** A link that opens a query. It sits after the #, which browsers do not send to the server. */
export function shareLink(sql: string, db: string): string {
  const bytes = new TextEncoder().encode(JSON.stringify({ d: db, q: sql }));
  const code = btoa(Array.from(bytes, (b) => String.fromCharCode(b)).join('')).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  return `${location.origin}${location.pathname}#q=${code}`;
}
export function readLink(hash: string): { db: string; sql: string } | 'damaged' | null {
  if (!hash.startsWith('#q=')) return null;
  try {
    const text = atob(hash.slice(3).replace(/-/g, '+').replace(/_/g, '/'));
    const { d, q } = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(Uint8Array.from(text, (c) => c.charCodeAt(0))));
    return typeof d === 'string' && typeof q === 'string' && q.trim() && q.length <= 20_000 ? { db: d, sql: q } : 'damaged';
  } catch { return 'damaged'; }
}
