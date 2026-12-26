import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { OwnData, Uploaded } from '../models';
import { ApiError, SqlApi } from '../services/sql-api';
import { Workspace } from '../services/workspace';

interface Waiting { file: File; name: string; busy: boolean; problem: string | null; taken: boolean; }
const LIMIT = 5_000_000;

/** Upload CSV files as tables, manage them, and see how to connect a PostgreSQL database. */
@Component({
  selector: 'app-add-data',
  imports: [FormsModule],
  template: `
    <button class="btn small back" (click)="ws.addingData.set(false)">Back to the tables</button>
    <h2 class="group-title">Add your own data</h2>
    <p class="quiet group-note">Each CSV file becomes one table. It is stored on the computer that runs IntelliQuery.</p>

    <label class="picker">Choose CSV files
      <input type="file" multiple accept=".csv,.tsv,.txt,text/csv" (change)="choose($any($event.target))">
      <span class="quiet">The first line must hold the column names. Up to 5 MB and 50,000 rows each.</span></label>

    @for (w of waiting(); track w) {
      <form class="file" (ngSubmit)="add(w, w.taken)">
        <label>Table name for {{ w.file.name }}
          <input name="name" [(ngModel)]="w.name" (ngModelChange)="w.taken = false; w.problem = null" maxlength="50" autocomplete="off"></label>
        @if (w.problem) { <p class="ask" role="alert">{{ w.problem }} @if (w.taken) { Replace it, or type another name. }</p> }
        <div class="row">
          <button class="btn strong" type="submit" [disabled]="w.busy || !w.name.trim()">{{ w.busy ? 'Adding…' : w.taken ? 'Replace the table' : 'Add table' }}</button>
          <button class="btn plain" type="button" [disabled]="w.busy" (click)="drop(w)">Cancel</button></div>
      </form>
    }

    <div aria-live="polite">
      @for (u of added(); track u) {
        <div class="done file"><p><b>{{ u.table.name }} is ready.</b> {{ u.table.row_count }} {{ u.table.row_count === 1 ? 'row' : 'rows' }}, {{ u.table.columns.length }} {{ u.table.columns.length === 1 ? 'column' : 'columns' }}.</p>
          @if (u.notes.length) { <ul>@for (n of u.notes; track n) { <li>{{ n }}</li> }</ul> }</div>
      }
    </div>

    @if (problem(); as p) { <p class="ask" role="alert">{{ p }}</p> }
    @if (data(); as d) {
      @if (d.tables.length) {
        <h3>Your tables</h3>
        @for (t of d.tables; track t.name) {
          <div class="file">
            <div class="row"><span class="grow"><b>{{ t.name }}</b> <span class="quiet">{{ t.row_count }} {{ t.row_count === 1 ? 'row' : 'rows' }}</span></span>
              @if (removing() === t.name) {
                <button class="btn small" (click)="remove(t.name)">Yes, remove it</button><button class="btn plain small" (click)="removing.set(null)">Keep it</button>
              } @else { <button class="btn plain small" (click)="removing.set(t.name)" [attr.aria-label]="'Remove ' + t.name">Remove</button> }</div>
            @for (c of t.columns; track c.name) { @if (c.references; as r) { <p class="quiet">{{ c.name }} links to {{ r.table }}.{{ r.column }}</p> } }
          </div>
        }
        <div><button class="btn strong" (click)="use('mine')">Write queries for my tables</button></div>
      }

      <details class="more"><summary>How to make tables link to each other</summary>
        <p>Use the same id column name in both files. If <code>students</code> has <code>student_id</code> and <code>marks</code> also has <code>student_id</code>, they are linked and you can join them.</p></details>
      <details class="more"><summary>My data is in Excel, Google Sheets, MySQL or SQLite</summary>
        <ul>
          <li><b>Excel:</b> File, Save As, then “CSV UTF-8”. Save each sheet as its own file.</li>
          <li><b>Google Sheets:</b> File, Download, then “Comma-separated values”.</li>
          <li><b>MySQL, SQLite and others:</b> export each table as CSV with column names, then upload the files here.</li>
        </ul></details>
      <details class="more" [open]="d.connection.configured"><summary>Connect a PostgreSQL database</summary>
        @if (d.connection.ok) {
          <div class="done file"><p><b>Connected to {{ d.connection.title }}.</b> IntelliQuery only reads from it.</p>
            @if (d.connection.left_out.length) { <p>Left out, because the name needs quotes or there are too many tables: {{ d.connection.left_out.join(', ') }}.</p> }
            <div><button class="btn strong" (click)="use('connected')">Write queries for it</button></div></div>
        } @else {
          @if (d.connection.message) { <p class="ask" role="alert"><b>Not connected.</b> {{ d.connection.message }}</p> }
          <ol class="steps">
            <li>In the project’s <code>backend</code> folder, open the file <code>.env</code>. If there is none, copy <code>.env.example</code> and name the copy <code>.env</code>.</li>
            <li>Add this line with your own details:<pre class="code"><code><span class="line">MY_DATABASE_URL=postgresql://name:password&#64;localhost:5432/database</span></code></pre></li>
            <li>Stop IntelliQuery with Ctrl + C and run <code>npm start</code> again. Your database is then in the Database menu.</li>
          </ol>
          <p class="quiet">The password stays in that file and is never sent to this page. An account that can only read is safest. The README shows how to make one.</p>
        }</details>
    }`,
})
export class AddDataComponent {
  protected ws = inject(Workspace);
  private api = inject(SqlApi);
  protected waiting = signal<Waiting[]>([]);
  protected added = signal<Uploaded[]>([]);
  protected data = signal<OwnData | null>(null);
  protected problem = signal<string | null>(null);
  protected removing = signal<string | null>(null);

  constructor() { this.load(); }

  private async load() {
    try {
      this.data.set(await this.api.ownData());
    } catch (e) {
      this.problem.set((e as Error).message);
    }
  }

  protected choose(input: HTMLInputElement) {
    const files = [...(input.files ?? [])];
    this.waiting.update((all) => [...all, ...files.map((file) => ({
      file, name: file.name.replace(/\.[^.]*$/, ''), busy: false, taken: false,
      problem: file.size > LIMIT ? 'This file is larger than 5 MB.' : null }))]);
    input.value = ''; // so the same file can be chosen again after fixing it
  }

  protected drop(w: Waiting) { this.waiting.update((all) => all.filter((x) => x !== w)); }

  protected async add(w: Waiting, replace: boolean) {
    if (w.busy || !w.name.trim()) return;
    if (w.file.size > LIMIT) { w.problem = 'This file is larger than 5 MB.'; return; }
    w.busy = true;
    w.problem = null;
    try {
      const made = await this.api.addTable(w.file, w.name.trim(), replace);
      this.drop(w);
      this.added.update((all) => [...all.filter((u) => u.table.name !== made.table.name), made]);
      await this.refresh();
    } catch (e) {
      w.taken = e instanceof ApiError && e.status === 409;
      w.problem = (e as Error).message;
    } finally {
      w.busy = false;
      this.waiting.update((all) => [...all]);
    }
  }

  protected async remove(name: string) {
    this.removing.set(null);
    this.problem.set(null);
    try {
      await this.api.removeTable(name);
      this.added.update((all) => all.filter((u) => u.table.name !== name));
      await this.refresh();
    } catch (e) {
      this.problem.set((e as Error).message);
    }
  }

  private async refresh() {
    await this.load();
    await this.ws.tablesChanged();
  }

  protected async use(key: string) {
    this.ws.addingData.set(false);
    await this.ws.switchTo(key);
    this.ws.open('suggest');
  }
}
