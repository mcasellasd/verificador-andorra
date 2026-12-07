export type CollectionKey =
  | "bopa_lleis"
  | "consell_general"
  | "estadistica_gov"
  | "justicia_tc_tsj";

export type ClaimType =
  | "DADA_QUANTITATIVA"
  | "NORMATIVA_PROCEDIMENTAL"
  | "HEMEROTECA_PARLAMENTARIA"
  | "NO_VERIFICABLE_OPINIO";

export type VerdictLabel =
  | "CERT"
  | "CERT_FORA_DE_CONTEXT"
  | "IMPRECIS"
  | "FALS"
  | "NO_VERIFICABLE";

export interface ExtractedClaim {
  claim_id: string;
  statement: string;
  speaker: string | null;
  claim_type: ClaimType;
  target_collections: CollectionKey[];
  search_queries: string[];
  detected_glossary_terms: string[];
  is_verifiable: boolean;
  rationale_extraction: string;
}

export interface EvidenceFragment {
  evidence_id: string;
  collection: CollectionKey;
  collection_name: string;
  title: string;
  date: string;
  reference_code: string;
  exact_quote: string;
  table_markdown: string | null;
  source_url: string;
  relevance_score: number;
  glossary_boost: number;
  metadata: Record<string, unknown>;
}

export interface DefenseAnalysis {
  plausible_interpretation: string;
  supporting_evidence_ids: string[];
  nuances_and_context: string[];
  confidence: number;
}

export interface AuditAnalysis {
  factual_discrepancies: string[];
  contradicting_evidence_ids: string[];
  legal_or_statistical_check: string;
  terminology_warnings: string[];
  confidence: number;
}

export interface CitationLink {
  evidence_id: string;
  label: string;
  collection: CollectionKey;
  source_url: string;
  literal_excerpt: string;
}

export interface ArbiterVerdict {
  verdict: VerdictLabel;
  verdict_label_ca: string;
  confidence: number;
  justification: string;
  key_official_quote: string;
  citations: CitationLink[];
}

export interface PlainLanguageSummary {
  headline: string;
  three_line_summary: string[];
  what_citizens_should_know: string;
}

export type AnalysisMode = "fact_check" | "official_context";

export interface OfficialContextBrief {
  topic_title: string;
  why_context_mode: string;
  legal_framework: string[];
  official_data: string[];
  parliamentary_record: string[];
  key_questions_to_watch: string[];
  citations: CitationLink[];
}

export interface ClaimVerificationResult {
  analysis_mode?: AnalysisMode;
  claim: ExtractedClaim;
  evidence: EvidenceFragment[];
  defense: DefenseAnalysis;
  audit: AuditAnalysis;
  verdict: ArbiterVerdict;
  plain_language: PlainLanguageSummary;
  official_context?: OfficialContextBrief | null;
}

export interface VerificationReport {
  report_id: string;
  mode: "single_statement" | "session_transcript" | "article_news";
  engine_mode: "openai" | "demo";
  session_title: string | null;
  session_date: string | null;
  source_article_used?: boolean;
  source_article_chars?: number;
  source_article_note?: string | null;
  created_at: string;
  total_claims: number;
  verdict_counts: Record<string, number>;
  results: ClaimVerificationResult[];
}

export interface QdrantCollectionStatus {
  logical_key: CollectionKey;
  collection_name: string;
  display_name: string;
  description: string;
  exists: boolean;
  points_count: number;
  vector_size: number | null;
  sample_payload_keys: string[];
  mapped_fields: Record<string, string>;
}

export interface HealthResponse {
  status: string;
  engine_mode: "openai" | "demo";
  embedding_provider?: string;
  embedding_model?: string;
  vector_size?: number;
  qdrant_mode: string;
  qdrant_url: string;
  rssand_api_url?: string;
  total_documents: number;
  collections_ready: number;
}

export interface RssandNewsItem {
  title: string;
  link: string;
  date: string;
  source: string;
  source_id: string;
  is_press: boolean;
  snippet: string;
  practice_area: string;
  legal_relevance: string;
  legal_stage: string;
  document_type: string;
  entry_into_force: string | null;
  is_political_claim: boolean;
  controversy_score: number;
  detected_actors: string[];
  detected_signals: string[];
  extracted_quote: string | null;
}

export interface RssandNewsResponse {
  rssand_url: string;
  timestamp: string | null;
  cached: boolean;
  total: number;
  controversial_count: number;
  press_count: number;
  official_count: number;
  items: RssandNewsItem[];
}

export interface RssandIngestResponse {
  status: string;
  rssand_url: string;
  official_news_processed: number;
  parliamentary_processed: number;
  total_chunks_indexed: number;
  collections_updated: string[];
}

export interface GlossaryTerm {
  term: string;
  category: string;
  definition: string;
  synonyms: string[];
  avoid_confusion_with: string[];
  related_collections: string[];
}

export interface DiariSyncRunSummary {
  started_at: string;
  finished_at: string;
  status: "ok" | "partial" | "error" | "dry_run";
  discovered_total: number;
  already_indexed: number;
  processed_docs: number;
  chunks_indexed: number;
  indexed_codes: string[];
  skipped_codes: string[];
  errors: string[];
}

export interface DiariSyncStatusResponse {
  scheduler_enabled: boolean;
  interval_hours: number;
  is_running: boolean;
  last_run_at: string | null;
  next_run_at: string | null;
  indexed_sessions_count: number;
  last_summary: DiariSyncRunSummary | null;
}

export interface EstadisticaSyncStatusResponse {
  scheduler_enabled: boolean;
  interval_hours: number;
  is_running: boolean;
  last_run_at: string | null;
  next_run_at: string | null;
  indexed_docs_count: number;
  last_summary: DiariSyncRunSummary | null;
}

export interface XAccountConfig {
  handle: string;
  display_name: string;
  role: string;
  category: "institucio" | "govern" | "parlament" | "partit" | "altre";
  party: string;
  enabled: boolean;
}

export interface XPostItem {
  post_id: string;
  tweet_id: string | null;
  url: string;
  author_handle: string;
  author_name: string;
  author_role: string;
  text: string;
  thread_context: string | null;
  quoted_text: string | null;
  quoted_author: string | null;
  published_at: string;
  captured_at: string;
  origin: "manual" | "radar_api" | "radar_rss";
  extraction_method: string;
  source_badge: string;
  is_monitored_account: boolean;
  is_political_claim: boolean;
  is_verifiable_claim: boolean;
  controversy_score: number;
  detected_actors: string[];
  detected_signals: string[];
  extracted_quote: string | null;
}

export interface XRadarScanSummary {
  started_at: string;
  finished_at: string;
  provider: "x_api_v2" | "rss_bridge" | "manual_only";
  status: "ok" | "partial" | "manual_only" | "error";
  accounts_checked: number;
  fetched_posts: number;
  new_posts: number;
  controversial_posts: number;
  message: string;
  errors: string[];
}

export interface XAccountsStatusResponse {
  provider_mode: "x_api_v2" | "rss_bridge" | "manual_only";
  scheduler_enabled: boolean;
  interval_minutes: number;
  is_scanning: boolean;
  last_scan_at: string | null;
  next_scan_at: string | null;
  total_accounts: number;
  enabled_accounts: number;
  total_posts_captured: number;
  controversial_posts_count: number;
  last_summary: XRadarScanSummary | null;
  accounts: XAccountConfig[];
}

export interface XPostsResponse {
  provider_mode: "x_api_v2" | "rss_bridge" | "manual_only";
  last_scan_at: string | null;
  total: number;
  controversial_count: number;
  all_count: number;
  monitored_accounts_count: number;
  items: XPostItem[];
}

export interface XVerifyResponse {
  post: XPostItem;
  report: VerificationReport;
}
