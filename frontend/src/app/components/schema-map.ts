import { TableInfo } from '../models';

export interface MapNode { name: string; x: number; y: number; }
export interface MapLink { id: string; from: string; to: string; column: string; path: string; }
export interface SchemaMap { nodes: MapNode[]; links: MapLink[]; height: number; }

export const BOX = 52;
const ROW = 118, PER_ROW = 2;

/** Places each table below the tables it links to. x is a percentage of the width, y is in pixels. */
export function drawMap(tables: TableInfo[]): SchemaMap {
  const names = new Set(tables.map((t) => t.name));
  const refs = tables.flatMap((t) => t.columns
    .filter((c) => c.references && c.references.table !== t.name && names.has(c.references.table))
    .map((c) => ({ from: t.name, to: c.references!.table, column: c.name })));

  const level = new Map(tables.map((t) => [t.name, 0]));
  for (let pass = 1; pass < tables.length; pass++) { // the limit also stops tables that point at each other
    let moved = false;
    for (const r of refs) {
      if (level.get(r.from)! <= level.get(r.to)! && level.get(r.to)! + 1 < tables.length) {
        level.set(r.from, level.get(r.to)! + 1);
        moved = true;
      }
    }
    if (!moved) break;
  }
  const linked = new Set(refs.flatMap((r) => [r.from, r.to]));
  const levels = [...new Set(level.values())].sort((a, b) => a - b)
    .map((n) => tables.filter((t) => linked.has(t.name) && level.get(t.name) === n));
  const rows = [...levels, tables.filter((t) => !linked.has(t.name))].flatMap((group) =>
    Array.from({ length: Math.ceil(group.length / PER_ROW) }, (_, i) => group.slice(i * PER_ROW, (i + 1) * PER_ROW)));

  const at = new Map<string, MapNode>();
  rows.forEach((row, r) => row.forEach((t, i) => at.set(t.name, { name: t.name, x: ((i + 0.5) / row.length) * 100, y: r * ROW })));

  const links = refs.map((r, i) => {
    const a = at.get(r.from)!, b = at.get(r.to)!, sameRow = a.y === b.y;
    const down = a.y > b.y;
    const y1 = sameRow || !down ? a.y + BOX : a.y, y2 = sameRow || down ? b.y + BOX : b.y;
    const bend = sameRow ? y1 + 44 : (y1 + y2) / 2;
    return { ...r, id: `${r.from}.${r.column}.${i}`, path: `M${a.x} ${y1}C${a.x} ${bend} ${b.x} ${bend} ${b.x} ${y2}` };
  });
  return { nodes: [...at.values()], links, height: Math.max(rows.length * ROW - (ROW - BOX), BOX) + (links.some((l) => at.get(l.from)!.y === at.get(l.to)!.y) ? 48 : 0) };
}
