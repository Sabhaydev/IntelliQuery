import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom, Observable, timeout } from 'rxjs';
import { Analysis, ClauseCard, Draft, Explanation, Health, QuerySpec, Result, SqlReply, TableInfo } from '../models';

/** Typed calls to the FastAPI backend. Failures become an Error with a readable message. */
@Injectable({ providedIn: 'root' })
export class SqlApi {
  private http = inject(HttpClient);

  health = () => this.run(this.http.get<Health>('/api/health'));
  tables = () => this.run(this.http.get<TableInfo[]>('/api/schema/tables'));
  clauses = () => this.run(this.http.get<ClauseCard[]>('/api/clauses'));
  analyze = (query: string, goal: string) => this.post<Analysis>('analyze', { query, user_goal: goal || null });
  explain = (query: string) => this.post<Explanation>('explain', { query });
  execute = (query: string) => this.post<Result>('execute', { query });
  format = (query: string) => this.post<SqlReply>('format', { query });
  build = (spec: QuerySpec, base: string | null) => this.post<SqlReply>('build', { spec, base_query: base });
  draftWithAi = (goal: string) =>
    this.post<Draft>('generate', { goal, use_ai: true, ai_consent: true }, 130_000);

  private post<T>(path: string, body: object, wait = 15_000): Promise<T> {
    return this.run(this.http.post<T>(`/api/sql/${path}`, body), wait);
  }

  private async run<T>(request: Observable<T>, wait = 15_000): Promise<T> {
    try {
      return await firstValueFrom(request.pipe(timeout(wait)));
    } catch (e) {
      const detail = e instanceof HttpErrorResponse ? e.error?.detail : null;
      throw new Error(typeof detail === 'string' ? detail
        : 'The IntelliQuery server is not answering. Check that it is running, then try again.');
    }
  }
}
