import { Cell, Result } from '../models';

/** Text that a spreadsheet would run as a formula is kept as text. Signed numbers and phone numbers are harmless. */
const safe = (v: Cell) => (typeof v === 'string' && /^[=+\-@\t\r]/.test(v) && !/^[+-]?[\d\s().-]+$/.test(v) ? `'${v}` : v === null ? '' : String(v));

export function toCsv(r: Result): string {
  const cell = (v: Cell) => { const s = safe(v); return /[",\r\n]|^\s|\s$/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  return [r.columns, ...r.rows].map((row) => row.map(cell).join(',')).join('\r\n') + '\r\n';
}
/** Tabs between cells, which spreadsheets paste into separate columns. */
export const toCells = (r: Result) => [r.columns, ...r.rows].map((row) => row.map((v) => safe(v).replace(/[\t\r\n]+/g, ' ')).join('\t')).join('\n');

export function download(content: Blob, name: string) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(content);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

/** The chart as a picture, with the colours it has on the page. */
export async function picture(svg: SVGSVGElement, background: string): Promise<Blob> {
  const w = svg.width.baseVal.value, h = svg.height.baseVal.value, copy = svg.cloneNode(true) as SVGSVGElement;
  const from = svg.querySelectorAll<SVGElement>('*'), to = copy.querySelectorAll<SVGElement>('*');
  from.forEach((el, i) => {
    const s = getComputedStyle(el);
    for (const p of ['fill', 'fill-opacity', 'stroke', 'stroke-width', 'stroke-linejoin', 'font-size', 'font-weight', 'text-anchor']) to[i].style.setProperty(p, s.getPropertyValue(p));
    to[i].style.fontFamily = 'Segoe UI, Arial, sans-serif';
  });
  copy.querySelectorAll('.pointer').forEach((e) => e.remove());
  copy.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
  const img = new Image();
  img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(copy));
  await img.decode();
  const canvas = document.createElement('canvas'), pad = 16;
  canvas.width = (w + pad * 2) * 2; canvas.height = (h + pad * 2) * 2;
  const c = canvas.getContext('2d')!;
  c.scale(2, 2);
  c.fillStyle = background;
  c.fillRect(0, 0, w + pad * 2, h + pad * 2);
  c.drawImage(img, pad, pad, w, h);
  return new Promise((ok, no) => canvas.toBlob((b) => (b ? ok(b) : no(new Error('The picture could not be made.')))));
}
