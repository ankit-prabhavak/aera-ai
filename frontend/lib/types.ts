export type Role = "owner" | "admin" | "member" | "viewer";

export interface User {
  id: string;
  email: string;
  full_name: string;
  email_verified: boolean;
  mfa_enabled: boolean;
}

export interface OrganizationMembership {
  organization_id: string;
  name: string;
  role: Role;
}

export interface Me extends User {
  organizations: OrganizationMembership[];
}

export interface Workspace {
  id: string;
  organization_id: string;
  name: string;
  description: string | null;
  created_at: string;
  my_role: Role;
  require_mfa?: boolean;
}

export interface Member {
  user_id: string;
  email: string;
  full_name: string;
  role: Role;
  /** Only present for owners; null/absent for everyone else. */
  mfa_enabled?: boolean | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface SessionResponse {
  user: User;
  access_token: string;
  expires_in: number;
}

export type DocumentStatus = "uploaded" | "processing" | "indexed" | "failed";

export interface DocumentItem {
  id: string;
  workspace_id: string;
  filename: string;
  file_type: string;
  size_bytes: number;
  version: number;
  status: DocumentStatus;
  error: string | null;
  attempts: number;
  page_count: number | null;
  chunk_count: number;
  uploaded_by: string | null;
  created_at: string;
  indexed_at: string | null;
}

export interface Citation {
  number: number;
  document_id: string;
  document_name: string;
  chunk_id: string;
  page_number: number | null;
  section_name: string | null;
  excerpt: string;
  score: number | null;
}

export interface AnswerMeta {
  category?: string;
  grounded?: boolean;
  degraded?: boolean;
  warnings?: string[];
  sources?: number;
}

/** Events on the /chat Server-Sent Events stream. `done.answer` is the verified final text. */
export type ChatEvent =
  | { type: "start"; conversation_id: string }
  | { type: "status"; stage: "retrieving" | "generating" }
  | { type: "token"; text: string }
  | { type: "done"; message_id: string; answer: string; citations: Citation[]; meta: AnswerMeta }
  | { type: "error"; code: string; message: string };

export type ExecutionStatus = "running" | "awaiting_approval" | "completed" | "rejected" | "failed";

export interface WorkflowStep {
  node: string;
  status: string;
  at: string;
  detail: Record<string, unknown>;
}

export interface WorkflowRun {
  id: string;
  workflow_type: string;
  status: ExecutionStatus;
  input: { goal: string };
  steps: WorkflowStep[];
  pending_approval: {
    title: string;
    content: string;
    citations: Citation[];
    evidence_passages: number;
    warnings?: string[];
  } | null;
  result: { outcome?: string; briefing_id?: string | null; resumable?: boolean } | null;
  error_code: string | null;
  error_message: string | null;
  resume_count: number;
  user_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface Briefing {
  id: string;
  title: string;
  content: string;
  citations: Citation[];
  created_at: string;
}

export type AnalysisKind = "summary" | "comparison" | "extraction" | "report";

export interface Analysis {
  id: string;
  kind: AnalysisKind;
  title: string;
  input: Record<string, unknown>;
  output: Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any -- shape depends on kind
  citations: Citation[];
  meta: { warnings?: string[]; coverage?: { document: string; chunks_total: number; chunks_used: number }[] };
  created_at: string;
}

export interface AnalysisListItem {
  id: string;
  kind: AnalysisKind;
  title: string;
  created_at: string;
}

export interface Analytics {
  window_days: number;
  since: string;
  daily: { date: string; queries: number }[];
  quality: {
    answers: number;
    grounded: number;
    degraded: number;
    no_evidence: number;
    grounded_rate: number | null;
    degraded_rate: number | null;
    no_evidence_rate: number | null;
  };
  latency: { samples: number; p50_ms: number | null; p95_ms: number | null };
  feedback: { up: number; down: number };
  usage: {
    operation: string;
    model: string;
    calls: number;
    failures: number;
    prompt_tokens: number;
    completion_tokens: number;
    avg_latency_ms: number | null;
  }[];
  usage_totals: { calls: number; failures: number; prompt_tokens: number; completion_tokens: number; estimated_cost: number | null };
  documents: { by_status: Record<string, number>; total: number; total_size_bytes: number };
  workflows: Record<string, number>;
  categories: Record<string, number>;
}

export interface Invitation {
  id: string;
  email: string;
  role: Role;
  expires_at: string;
  created_at: string;
}

export interface InvitationPreview {
  organization_name: string;
  workspace_name: string;
  inviter_name: string;
  email: string;
  role: Role;
}
