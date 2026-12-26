import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom, Observable, timeout } from 'rxjs';
import { Analysis, Challenge, ClauseCard, Dataset, Draft, Explanation, Health, OwnData, QuerySpec, Result, SqlReply, Steps, TableInfo, Uploaded, Verdict } from '../models';

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

/** Typed calls to the FastAPI backend. Failures become an Error with a readable message. */
@Injectable({ providedIn: 'root' })
export class SqlApi {
  private http = inject(HttpClient);
  /** Which sample database every call is about. */
  schema = 'sample';

  health = () => this.run(this.http.get<Health>('/api/health'));
  datasets = () => this.run(this.http.get<Dataset[]>('/api/datasets'));
  tables = () => this.run(this.http.get<TableInfo[]>('/api/schema/tables', { params: { schema: this.schema } }));
  challenges = () => this.run(this.http.get<Challenge[]>('/api/challenges', { params: { schema: this.schema } }));
  answer = (id: string) => this.run(this.http.get<SqlReply>(`/api/challenges/${id}/answer`));
  check = (challenge: string, query: string) => this.run(this.http.post<Verdict>('/api/challenges/check', { challenge, query }));
  ownData = () => this.run(this.http.get<OwnData>('/api/data'));
  addTable = (file: Blob, name: string, replace: boolean) => this.run(this.http.post<Uploaded>('/api/data/tables', file,
    { params: { name, replace }, headers: { 'Content-Type': 'text/csv' } }), 60_000);
  removeTable = (name: string) => this.run(this.http.delete<void>(`/api/data/tables/${encodeURIComponent(name)}`));
  clauses = () => this.run(this.http.get<ClauseCard[]>('/api/clauses'));
  analyze = (query: string, goal: string) => this.post<Analysis>('analyze', { query, user_goal: goal || null });
  explain = (query: string) => this.post<Explanation>('explain', { query });
  execute = (query: string) => this.post<Result>('execute', { query });
  steps = (query: string) => this.post<Steps>('steps', { query });
  format = (query: string) => this.post<SqlReply>('format', { query });
  build = (spec: QuerySpec, base: string | null) => this.post<SqlReply>('build', { spec, base_query: base });
  draftWithAi = (goal: string) =>
    this.post<Draft>('generate', { goal, use_ai: true, ai_consent: true }, 130_000);

  private post<T>(path: string, body: object, wait = 15_000): Promise<T> {
    return this.run(this.http.post<T>(`/api/sql/${path}`, { schema: this.schema, ...body }), wait);
  }

  private async run<T>(request: Observable<T>, wait = 15_000): Promise<T> {
    try {
      return await firstValueFrom(request.pipe(timeout(wait)));
    } catch (e) {
      const detail = e instanceof HttpErrorResponse ? e.error?.detail : null;
      throw new ApiError(typeof detail === 'string' ? detail
        : 'The IntelliQuery server is not answering. Check that it is running, then try again.', e instanceof HttpErrorResponse ? e.status : 0);
    }
  }
}
