import type {
  CollectionKey,
  EvidenceFragment,
  GlossaryTerm,
  HealthResponse,
  QdrantCollectionStatus,
  RssandIngestResponse,
  RssandNewsItem,
  RssandNewsResponse,
  VerificationReport,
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
