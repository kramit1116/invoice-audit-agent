import type { components } from "./api-types";

type Schemas = components["schemas"];
export type Me = Schemas["Me"];
export type InvoicePage = Schemas["InvoicePage"];
export type InvoiceSummary = Schemas["InvoiceSummary"];
export type InvoiceDetail = Schemas["InvoiceDetail"];
export type InvoiceStatus = InvoiceSummary["status"];
export type Finding = Schemas["Finding"];
export type FieldInfo = Schemas["FieldInfo"];
export type Corrections = Schemas["Corrections"];
export type DecisionRequest = Schemas["DecisionRequest"];
export type EvaluationReport = Schemas["EvaluationReport"];
export type UserRow = Schemas["UserRow"];
export type NewUser = Schemas["NewUser"];
export type FailedJob = Schemas["FailedJob"];
export type AuditLogPage = Schemas["AuditLogPage"];
export type HistoryEntry = Schemas["HistoryEntry"];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly field: string | null = null,
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const isFile = body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body && !isFile ? { "Content-Type": "application/json" } : undefined,
      body: isFile ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "offline", "The server cannot be reached. Check your connection.");
  }
  if (response.ok) {
    const text = await response.text();
    return (text ? JSON.parse(text) : undefined) as T;
  }
  const problem = (await response.json().catch(() => null)) as {
    code?: string;
    message?: string;
    field?: string | null;
  } | null;
  throw new ApiError(
    response.status,
    problem?.code ?? "unknown",
    problem?.message ?? `The server answered with an error (${response.status}).`,
    problem?.field,
  );
}

export type QueueFilter = { status: InvoiceStatus[]; search: string; sort: "risk" | "newest" };

export const api = {
  me: () => request<Me>("GET", "/auth/me"),
  login: (email: string, password: string) =>
    request<Me>("POST", "/auth/login", { email, password }),
  logout: () => request<void>("POST", "/auth/logout"),
  invoices: ({ status, search, sort }: QueueFilter) => {
    const query = new URLSearchParams({ sort, limit: "100" });
    for (const name of status) query.append("status", name);
    if (search) query.set("search", search);
    return request<InvoicePage>("GET", `/invoices?${query}`);
  },
  invoice: (id: string) => request<InvoiceDetail>("GET", `/invoices/${id}`),
  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<{ id: string; is_new: boolean }>("POST", "/invoices", form);
  },
  decide: (id: string, body: DecisionRequest) =>
    request<{ version: number }>("POST", `/invoices/${id}/decisions`, body),
  evaluation: () => request<EvaluationReport[]>("GET", "/evaluation"),
  users: () => request<UserRow[]>("GET", "/admin/users"),
  addUser: (user: NewUser) => request<UserRow>("POST", "/admin/users", user),
  setUserActive: (id: string, active: boolean) =>
    request<UserRow>("PATCH", `/admin/users/${id}`, { active }),
  failed: () => request<FailedJob[]>("GET", "/admin/failed"),
  retry: (id: string) => request<void>("POST", `/admin/failed/${id}/retry`),
  auditLog: (before?: number) =>
    request<AuditLogPage>("GET", `/admin/audit-log${before ? `?before=${before}` : ""}`),
};

export const pageImage = (id: string, page: number) => `/api/invoices/${id}/pages/${page}`;
export const originalFile = (id: string) => `/api/invoices/${id}/original`;
