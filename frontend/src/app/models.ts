export type Family = 'select' | 'source' | 'filter' | 'group' | 'sort';

export interface Issue {
  code: string; severity: 'error' | 'warning' | 'info'; message: string; hint: string | null;
  start: number | null; end: number | null; line: number | null; column: number | null;
}
export interface Construct {
  name: string; category: 'clause' | 'join' | 'operator' | 'aggregate' | 'modifier';
  family: Family; text: string; start: number; end: number;
}
export interface Suggestion {
  id: string; construct: string; category: 'relevant' | 'optional' | 'required'; source: 'goal' | 'query';
  why_for_this_query: string; when_to_use: string; example: string; revised_query: string; expected_effect: string;
}
export interface GoalReading {
  status: 'none' | 'understood' | 'needs_clarification' | 'satisfied'; assumptions: string[]; question: string | null;
}
export interface Analysis {
  success: boolean; detected: string[]; constructs: Construct[]; tables: string[]; unsupported: string[];
  suggestions: Suggestion[]; goal: GoalReading; warnings: Issue[]; errors: Issue[];
}
export interface ClauseCard {
  name: string; category: string; family: Family; meaning: string; why: string; when: string;
  syntax: string; example: string; mistakes: string[]; result_impact: string;
}
export interface ExplainedClause { construct: Construct; in_your_query: string; card: ClauseCard; }
export interface Explanation {
  success: boolean; summary: string | null; breakdown: ExplainedClause[]; errors: Issue[]; warnings: Issue[];
}
export type Cell = string | number | boolean | null;
export interface Result {
  success: boolean; columns: string[]; rows: Cell[][]; row_count: number; truncated: boolean;
  elapsed_ms: number | null; errors: Issue[];
}
export interface Step {
  name: string; family: string; start: number; end: number; note: string | null; problem: string | null;
  columns: string[]; rows: Cell[][]; keep: boolean[] | null; row_count: number; more: boolean;
}
export interface Steps { steps: Step[]; message: string | null; }
export interface SqlReply { success: boolean; sql: string | null; errors: Issue[]; }
export interface Draft extends SqlReply {
  source: 'rules' | 'ai'; explanation: string | null; assumptions: string[]; needs_clarification: boolean; question: string | null;
}
export interface ColumnRef { table: string; column: string; }
export interface ColumnInfo {
  name: string; type: string; kind: 'number' | 'text' | 'other'; nullable: boolean; primary_key: boolean; references: ColumnRef | null;
}
export interface TableInfo { name: string; columns: ColumnInfo[]; }
export interface Dataset { key: string; title: string; note: string; starter: string; placeholder: string; examples: string[]; }
export interface OwnTable { name: string; row_count: number; columns: ColumnInfo[]; }
export interface OwnData {
  tables: OwnTable[];
  connection: { configured: boolean; ok: boolean; title: string | null; message: string | null; left_out: string[] };
}
export interface Uploaded { table: OwnTable; notes: string[]; }
export interface Challenge { id: string; title: string; practises: string; level: 'Easy' | 'Medium' | 'Hard'; task: string; hints: string[]; ordered: boolean; }
export interface Verdict { passed: boolean; message: string; result: Result; }
export interface Health { status: 'ok' | 'database_unavailable'; ai_available: boolean; ai_model: string | null; }

export type AggregateName = 'COUNT' | 'SUM' | 'AVG' | 'MIN' | 'MAX';
export interface AggregateSpec { function: AggregateName; table: string; column: string | null; distinct?: boolean; }
export interface QuerySpec {
  from_table?: string; distinct?: boolean; columns?: ColumnRef[]; aggregates?: AggregateSpec[];
  joins?: { table: string; type: string }[];
  filters?: (ColumnRef & { operator: string; value?: string; values?: string[] })[];
  group_by?: ColumnRef[]; having?: { aggregate: AggregateSpec; operator: string; value: number }[];
  order_by?: { column?: ColumnRef; aggregate?: AggregateSpec; direction: 'ASC' | 'DESC' }[];
  limit?: number; show_order?: number[];
}
export interface Comparison { title: string; revised: string; before: Result | null; after: Result; }
