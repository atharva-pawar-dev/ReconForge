/** Typed HTTP & WebSocket client for ReconForge local backend. */
import type {
  AuthSessionResponse,
  CacheRefreshResponse,
  DemoGenerateResponse,
  DiffQueryResponse,
  FsBrowseResponse,
  FsGrantsResponse,
  HealthResponse,
  InspectResponse,
  PairExcelPreviewResponse,
  ReadyResponse,
  RerunPreflightResponse,
  RuleSettings,
  RunArtifact,
  RunComparisonResponse,
  RunMode,
  RunRecord,
  SavedProfile,
} from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details?: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  const res = await fetch(url, {
    ...init,
    cache: init?.cache ?? (method === "GET" ? "no-store" : undefined),
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!res.ok) {
    let code = `HTTP_${res.status}`;
    let message = `Request failed (${res.status})`;
    let details: unknown;
    try {
      const body = await res.json();
      if (body?.error) {
        code = body.error.code ?? code;
        message = body.error.message ?? message;
        details = body.error.details ?? body.error.candidates;
      } else if (body?.detail) {
        message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // Ignore JSON parse fallback
    }
    throw new ApiError(res.status, code, message, details);
  }
  return (await res.json()) as T;
}

export const apiClient = {
  getSession: () => requestJson<AuthSessionResponse>("/api/auth/session"),
  login: (token: string) =>
    requestJson<{ authenticated: boolean; auth_required: boolean; role: "operator" | "viewer" }>(
      "/api/auth/login",
      {
        method: "POST",
        body: JSON.stringify({ token }),
      }
    ),
  logout: () =>
    requestJson<{ authenticated: boolean }>("/api/auth/logout", {
      method: "POST",
    }),
  getHealth: () => requestJson<HealthResponse>("/api/health"),
  getReady: () => requestJson<ReadyResponse>("/api/ready"),

  browseFs: (path?: string) => {
    const qs = path ? `?path=${encodeURIComponent(path)}` : "";
    return requestJson<FsBrowseResponse>(`/api/fs/browse${qs}`);
  },

  pickNativePath: (payload: {
    kind: "file" | "directory";
    filter_preset?: "data" | "manifest" | "any";
    initial_path?: string;
    title?: string;
  }) =>
    requestJson<{
      cancelled: boolean;
      path: string | null;
      name: string | null;
      kind: "file" | "directory";
      size_bytes: number | null;
      grant_id?: string | null;
    }>("/api/fs/pick", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getFsGrants: () => requestJson<FsGrantsResponse>("/api/fs/grants"),

  revokeFsGrant: (grantId: string) =>
    requestJson<{ revoked: boolean; grant_id: string }>(`/api/fs/grants/${encodeURIComponent(grantId)}`, {
      method: "DELETE",
    }),

  generateDemo: (seed = 42, rowsPerFeed = 120) =>
    requestJson<DemoGenerateResponse>("/api/demo/generate", {
      method: "POST",
      body: JSON.stringify({ seed, rows_per_feed: rowsPerFeed }),
    }),

  inspect: (payload: {
    mode: RunMode;
    source_path?: string;
    target_path?: string;
    manifest_path?: string;
    pair_prefixes?: string[];
    environment_aliases?: string[];
    header_override_src?: boolean | null;
    header_override_tgt?: boolean | null;
    delimiter_override_src?: string | null;
    delimiter_override_tgt?: string | null;
    suggest_keys?: boolean;
  }) =>
    requestJson<InspectResponse>("/api/inspect", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  createRun: (payload: {
    name?: string;
    mode: RunMode;
    source_path?: string;
    target_path?: string;
    manifest_path?: string;
    pair_overrides?: {
      feed_name: string;
      source_path: string;
      target_path: string;
      included: boolean;
      key_override: string[];
    }[];
    profile_id?: string | null;
    rerun_of_run_id?: string | null;
    idempotency_key?: string;
    rules: RuleSettings;
  }) => {
    const { idempotency_key, ...rest } = payload;
    return requestJson<{ run_id: string; status: string; run: RunRecord }>("/api/runs", {
      method: "POST",
      headers: idempotency_key ? { "X-Idempotency-Key": idempotency_key } : undefined,
      body: JSON.stringify({ ...rest, idempotency_key }),
    });
  },

  getRerunPreflight: (runId: string) =>
    requestJson<RerunPreflightResponse>(
      `/api/runs/${encodeURIComponent(runId)}/rerun-preflight`
    ),

  rerunValidation: (
    runId: string,
    payload?: {
      name?: string;
      pair_overrides?: {
        feed_name: string;
        source_path: string;
        target_path: string;
        included: boolean;
        key_override: string[];
      }[];
      rules?: RuleSettings;
      idempotency_key?: string;
    }
  ) =>
    requestJson<{ run_id: string; status: string; run: RunRecord }>(
      `/api/runs/${encodeURIComponent(runId)}/rerun`,
      {
        method: "POST",
        headers: payload?.idempotency_key
          ? { "X-Idempotency-Key": payload.idempotency_key }
          : undefined,
        body: JSON.stringify(payload ?? {}),
      }
    ),

  refreshCache: () =>
    requestJson<CacheRefreshResponse>("/api/system/refresh-cache", {
      method: "POST",
    }),

  listRuns: (params?: {
    limit?: number;
    offset?: number;
    status?: string;
    outcome?: string;
    search?: string;
    sort_by?: string;
    sort_dir?: string;
  }) => {
    const sp = new URLSearchParams();
    if (params?.limit) sp.set("limit", String(params.limit));
    if (params?.offset) sp.set("offset", String(params.offset));
    if (params?.status) sp.set("status", params.status);
    if (params?.outcome) sp.set("outcome", params.outcome);
    if (params?.search) sp.set("search", params.search);
    if (params?.sort_by) sp.set("sort_by", params.sort_by);
    if (params?.sort_dir) sp.set("sort_dir", params.sort_dir);
    const qs = sp.toString();
    return requestJson<{ total: number; limit: number; offset: number; items: RunRecord[] }>(
      `/api/runs${qs ? `?${qs}` : ""}`
    );
  },

  getRun: (runId: string) => requestJson<RunRecord>(`/api/runs/${encodeURIComponent(runId)}`),

  cancelRun: (runId: string) =>
    requestJson<{ run_id: string; status: string; run: RunRecord }>(
      `/api/runs/${encodeURIComponent(runId)}/cancel`,
      { method: "POST" }
    ),

  compareRuns: (baselineRunId: string, candidateRunId: string) =>
    requestJson<RunComparisonResponse>(
      `/api/runs/compare?baseline_run_id=${encodeURIComponent(baselineRunId)}&candidate_run_id=${encodeURIComponent(candidateRunId)}`
    ),

  queryPairDiffs: (
    runId: string,
    pairIndex: number,
    params: {
      cursor?: number;
      limit?: number;
      status?: string;
      column?: string;
      pk_search?: string;
      failing_columns_only?: boolean;
    }
  ) => {
    const sp = new URLSearchParams();
    sp.set("cursor", String(params.cursor ?? 0));
    sp.set("limit", String(params.limit ?? 100));
    if (params.status) sp.set("status", params.status);
    if (params.column) sp.set("column", params.column);
    if (params.pk_search) sp.set("pk_search", params.pk_search);
    if (params.failing_columns_only) sp.set("failing_columns_only", "true");
    return requestJson<DiffQueryResponse>(
      `/api/runs/${encodeURIComponent(runId)}/pairs/${pairIndex}/diffs?${sp.toString()}`
    );
  },

  listArtifacts: (runId: string) =>
    requestJson<{ run_id: string; artifacts: RunArtifact[] }>(
      `/api/runs/${encodeURIComponent(runId)}/artifacts`
    ),

  getPairExcelPreview: (
    runId: string,
    pairIndex: number,
    params?: {
      sheet?: string;
      offset?: number;
      limit?: number;
      only_failures?: boolean;
      status?: string;
      search?: string;
      signal?: AbortSignal;
    }
  ) => {
    const sp = new URLSearchParams();
    if (params?.sheet) sp.set("sheet", params.sheet);
    sp.set("offset", String(params?.offset ?? 0));
    sp.set("limit", String(params?.limit ?? 200));
    if (params?.only_failures) sp.set("only_failures", "true");
    if (params?.status) sp.set("status", params.status);
    if (params?.search) sp.set("search", params.search);
    return requestJson<PairExcelPreviewResponse>(
      `/api/runs/${encodeURIComponent(runId)}/pairs/${pairIndex}/excel-preview?${sp.toString()}`,
      { signal: params?.signal }
    );
  },

  listProfiles: () => requestJson<{ items: SavedProfile[] }>("/api/profiles"),

  createProfile: (payload: { name: string; description: string; rules: RuleSettings }) =>
    requestJson<SavedProfile>("/api/profiles", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateProfile: (profileId: string, payload: { name: string; description: string; rules: RuleSettings }) =>
    requestJson<SavedProfile>(`/api/profiles/${encodeURIComponent(profileId)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  deleteProfile: (profileId: string) =>
    requestJson<{ deleted: boolean; profile_id: string }>(
      `/api/profiles/${encodeURIComponent(profileId)}`,
      { method: "DELETE" }
    ),

  importProfile: (payload: Record<string, unknown>) =>
    requestJson<SavedProfile>("/api/profiles/import", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};

export function buildRunWebSocketUrl(runId: string, afterSeq = 0): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws/runs/${encodeURIComponent(runId)}?after_seq=${afterSeq}`;
}
