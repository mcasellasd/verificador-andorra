import type {
  CollectionKey,
  DiariSyncRunSummary,
  DiariSyncStatusResponse,
  EstadisticaSyncStatusResponse,
  EvidenceFragment,
  GlossaryTerm,
  HealthResponse,
  QdrantCollectionStatus,
  RssandIngestResponse,
  RssandNewsItem,
  RssandNewsResponse,
  VerificationReport,
  XAccountConfig,
  XAccountsStatusResponse,
  XPostItem,
  XPostsResponse,
  XRadarScanSummary,
  XVerifyResponse,
} from "@/types/verification";

const API_BASE = (process.env.NEXT_PUBLIC_API_URL || "").replace(/\/+$/, "");

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });

  if (!res.ok) {
    let detail = `Error HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") {
        detail = body.detail;
      }
    } catch {
      // ignora errors de parsing del cos
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return apiFetch<HealthResponse>("/api/health");
}

export function inspectCorpus(): Promise<QdrantCollectionStatus[]> {
  return apiFetch<QdrantCollectionStatus[]>("/api/corpus/inspect");
}

export function searchCorpus(
  query: string,
  collection?: CollectionKey | ""
): Promise<EvidenceFragment[]> {
  const params = new URLSearchParams({ q: query, top_k: "6" });
  if (collection) {
    params.set("collection", collection);
  }
  return apiFetch<EvidenceFragment[]>(`/api/corpus/search?${params.toString()}`);
}

export function fetchGlossary(): Promise<{ total_terms: number; terms: GlossaryTerm[] }> {
  return apiFetch<{ total_terms: number; terms: GlossaryTerm[] }>("/api/glossary");
}

export function verifyStatement(payload: {
  statement: string;
  speaker?: string;
  context?: string;
  collections?: CollectionKey[];
  top_k?: number;
}): Promise<VerificationReport> {
  return apiFetch<VerificationReport>("/api/verify/statement", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function verifySession(payload: {
  session_title: string;
  session_date?: string;
  transcript: string;
  max_claims?: number;
  top_k?: number;
}): Promise<VerificationReport> {
  return apiFetch<VerificationReport>("/api/verify/session", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchRssandNews(params?: {
  kind?: "controversial" | "all" | "press" | "official";
  area?: string;
  q?: string;
  limit?: number;
  refresh?: boolean;
  rssand_url?: string;
}): Promise<RssandNewsResponse> {
  const qs = new URLSearchParams();
  if (params?.kind) qs.set("kind", params.kind);
  if (params?.area && params.area !== "all") qs.set("area", params.area);
  if (params?.q) qs.set("q", params.q);
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.refresh) qs.set("refresh", "true");
  if (params?.rssand_url) qs.set("rssand_url", params.rssand_url);
  const query = qs.toString();
  return apiFetch<RssandNewsResponse>(`/api/integrations/rssand/news${query ? `?${query}` : ""}`);
}

export function verifyRssandNewsItem(item: Pick<
  RssandNewsItem,
  "title" | "snippet" | "source" | "source_id" | "link" | "date" | "practice_area"
>): Promise<VerificationReport> {
  return apiFetch<VerificationReport>("/api/integrations/rssand/verify-news", {
    method: "POST",
    body: JSON.stringify(item),
  });
}

export function ingestRssandOfficial(payload?: {
  rssand_url?: string;
  include_official_news?: boolean;
  include_parliamentary?: boolean;
  max_official_news?: number;
  max_parliamentary?: number;
}): Promise<RssandIngestResponse> {
  return apiFetch<RssandIngestResponse>("/api/integrations/rssand/ingest", {
    method: "POST",
    body: JSON.stringify(payload || {}),
  });
}

export function fetchXAccounts(): Promise<XAccountsStatusResponse> {
  return apiFetch<XAccountsStatusResponse>("/api/integrations/x/accounts");
}

export function upsertXAccount(payload: {
  handle: string;
  display_name?: string;
  role?: string;
  category?: XAccountConfig["category"];
  party?: string;
  enabled?: boolean;
}): Promise<XAccountConfig> {
  return apiFetch<XAccountConfig>("/api/integrations/x/accounts", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchXPosts(params?: {
  kind?: "controversial" | "all";
  handle?: string;
  q?: string;
  limit?: number;
  refresh?: boolean;
}): Promise<XPostsResponse> {
  const qs = new URLSearchParams();
  if (params?.kind) qs.set("kind", params.kind);
  if (params?.handle) qs.set("handle", params.handle);
  if (params?.q) qs.set("q", params.q);
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.refresh) qs.set("refresh", "true");
  const query = qs.toString();
  return apiFetch<XPostsResponse>(`/api/integrations/x/posts${query ? `?${query}` : ""}`);
}

export function inspectXPost(payload: {
  url_or_text: string;
  author_handle?: string;
  author_name?: string;
  thread_context?: string;
}): Promise<XPostItem> {
  return apiFetch<XPostItem>("/api/integrations/x/inspect", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function verifyXPost(payload: {
  url_or_text: string;
  author_handle?: string;
  author_name?: string;
  thread_context?: string;
  collections?: CollectionKey[];
  top_k?: number;
  save_to_radar?: boolean;
}): Promise<XVerifyResponse> {
  return apiFetch<XVerifyResponse>("/api/integrations/x/verify", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function scanXRadar(maxPerAccount = 8): Promise<XRadarScanSummary> {
  return apiFetch<XRadarScanSummary>(
    `/api/integrations/x/radar/scan?max_per_account=${encodeURIComponent(String(maxPerAccount))}`,
    { method: "POST" }
  );
}

export function fetchDiariSyncStatus(): Promise<DiariSyncStatusResponse> {
  return apiFetch<DiariSyncStatusResponse>("/api/corpus/consell-general/sync/status");
}

export function triggerDiariSync(payload?: {
  min_year?: number;
  max_year?: number;
  max_docs?: number;
  include_portlet?: boolean;
  include_archive?: boolean;
  include_seu_actes?: boolean;
  include_seu_bcg?: boolean;
  enable_ocr?: boolean;
  force?: boolean;
  dry_run?: boolean;
  background?: boolean;
}): Promise<DiariSyncRunSummary | DiariSyncStatusResponse> {
  return apiFetch<DiariSyncRunSummary | DiariSyncStatusResponse>(
    "/api/corpus/consell-general/sync",
    {
      method: "POST",
      body: JSON.stringify(payload || {}),
    }
  );
}

export function fetchEstadisticaSyncStatus(): Promise<EstadisticaSyncStatusResponse> {
  return apiFetch<EstadisticaSyncStatusResponse>("/api/corpus/estadistica/sync/status");
}

export function triggerEstadisticaSync(payload?: {
  min_year?: number;
  max_year?: number;
  max_docs?: number;
  include_publicacions?: boolean;
  include_pdfs?: boolean;
  include_api?: boolean;
  include_cass?: boolean;
  include_seed_baseline?: boolean;
  force?: boolean;
  dry_run?: boolean;
  background?: boolean;
}): Promise<DiariSyncRunSummary | EstadisticaSyncStatusResponse> {
  return apiFetch<DiariSyncRunSummary | EstadisticaSyncStatusResponse>(
    "/api/corpus/estadistica/sync",
    {
      method: "POST",
      body: JSON.stringify(payload || {}),
    }
  );
}
