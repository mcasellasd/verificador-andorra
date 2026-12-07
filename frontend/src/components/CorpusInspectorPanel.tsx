"use client";

import { useEffect, useState } from "react";
import { Database, RefreshCw, Search, BookMarked, CalendarClock } from "lucide-react";
import {
  fetchDiariSyncStatus,
  fetchEstadisticaSyncStatus,
  fetchGlossary,
  inspectCorpus,
  searchCorpus,
  triggerDiariSync,
  triggerEstadisticaSync,
} from "@/lib/api";
import type {
  CollectionKey,
  DiariSyncStatusResponse,
  EstadisticaSyncStatusResponse,
  EvidenceFragment,
  GlossaryTerm,
  QdrantCollectionStatus,
} from "@/types/verification";
import { MarkdownDataTable } from "./MarkdownDataTable";

export function CorpusInspectorPanel() {
  const [collections, setCollections] = useState<QdrantCollectionStatus[]>([]);
  const [glossary, setGlossary] = useState<GlossaryTerm[]>([]);
  const [syncStatus, setSyncStatus] = useState<DiariSyncStatusResponse | null>(null);
  const [syncingDiari, setSyncingDiari] = useState(false);
  const [estSyncStatus, setEstSyncStatus] = useState<EstadisticaSyncStatusResponse | null>(null);
  const [syncingEst, setSyncingEst] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [filterCol, setFilterCol] = useState<CollectionKey | "">("");
  const [searching, setSearching] = useState(false);
  const [hits, setHits] = useState<EvidenceFragment[]>([]);

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [cols, glos, diari, est] = await Promise.all([
        inspectCorpus(),
        fetchGlossary(),
        fetchDiariSyncStatus().catch(() => null),
        fetchEstadisticaSyncStatus().catch(() => null),
      ]);
      setCollections(cols);
      setGlossary(glos.terms);
      if (diari) setSyncStatus(diari);
      if (est) setEstSyncStatus(est);
    } catch (err) {
      setError(err instanceof Error ? err.message : "No s'ha pogut inspeccionar Qdrant.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  useEffect(() => {
    if (!syncStatus?.is_running) return;
    const timer = window.setInterval(async () => {
      try {
        const nextStatus = await fetchDiariSyncStatus();
        setSyncStatus(nextStatus);
        if (!nextStatus.is_running) {
          const cols = await inspectCorpus();
          setCollections(cols);
        }
      } catch {
        // Ignora errors puntuals durant el polling
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [syncStatus?.is_running]);

  useEffect(() => {
    if (!estSyncStatus?.is_running) return;
    const timer = window.setInterval(async () => {
      try {
        const nextStatus = await fetchEstadisticaSyncStatus();
        setEstSyncStatus(nextStatus);
        if (!nextStatus.is_running) {
          const cols = await inspectCorpus();
          setCollections(cols);
        }
      } catch {
        // Ignora errors puntuals durant el polling
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [estSyncStatus?.is_running]);

  const handleSyncEstadistica = async () => {
    setSyncingEst(true);
    setError(null);
    try {
      const res = await triggerEstadisticaSync({ background: true, max_docs: 40 });
      if ("scheduler_enabled" in res) {
        setEstSyncStatus(res);
      } else {
        const nextStatus = await fetchEstadisticaSyncStatus();
        setEstSyncStatus(nextStatus);
        const cols = await inspectCorpus();
        setCollections(cols);
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No s'ha pogut iniciar la sincronització d'Estadística i CASS."
      );
    } finally {
      setSyncingEst(false);
    }
  };

  const handleSyncDiari = async () => {
    setSyncingDiari(true);
    setError(null);
    try {
      const res = await triggerDiariSync({ background: true, max_docs: 10 });
      if ("scheduler_enabled" in res) {
        setSyncStatus(res);
      } else {
        const nextStatus = await fetchDiariSyncStatus();
        setSyncStatus(nextStatus);
        const cols = await inspectCorpus();
        setCollections(cols);
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "No s'ha pogut iniciar la sincronització del Diari."
      );
    } finally {
      setSyncingDiari(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (query.trim().length < 3) return;
    setSearching(true);
    setError(null);
    try {
      const results = await searchCorpus(query.trim(), filterCol);
      setHits(results);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error cercant al corpus.");
    } finally {
      setSearching(false);
    }
  };

  return (
    <div style={{ display: "grid", gap: "1.5rem" }}>
      <section aria-labelledby="corpus-heading">
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "0.75rem",
            marginBlockEnd: "1rem",
          }}
        >
          <div>
            <h2 id="corpus-heading" className="section-heading">
              Capa A · Corpus oficial a Qdrant (4 col·leccions)
            </h2>
            <p className="section-desc" style={{ marginBlockEnd: 0 }}>
              Estat en viu de les col·leccions configurades a <code>config/corpus_mapping.yaml</code> i
              camps payload detectats per connectar el teu Qdrant existent.
            </p>
          </div>
          <button type="button" className="btn-secondary" onClick={loadData} disabled={loading}>
            <RefreshCw size={14} aria-hidden="true" />
            Actualitzar estat
          </button>
        </div>

        {error && (
          <div role="alert" className="error-banner">
            {error}
          </div>
        )}

        <div className="corpus-grid">
          {collections.map((col) => (
            <article key={col.logical_key} className="card corpus-card">
              <div className="corpus-header">
                <div>
                  <h3 className="corpus-title">{col.display_name}</h3>
                  <span className="corpus-key">{col.collection_name}</span>
                </div>
                <Database size={18} color="var(--accent)" aria-hidden="true" />
              </div>

              <div className="corpus-stat">
                {col.points_count}{" "}
                <span style={{ fontSize: "0.8rem", fontWeight: 500, color: "var(--ink-muted)" }}>
                  fragments · dim {col.vector_size ?? "—"}
                </span>
              </div>

              <p style={{ margin: 0, fontSize: "0.83rem", color: "var(--ink-secondary)" }}>
                {col.description}
              </p>

              {col.sample_payload_keys.length > 0 && (
                <div>
                  <span className="field-label" style={{ fontSize: "0.72rem" }}>
                    Camps payload detectats
                  </span>
                  <div className="mono-tags">
                    {col.sample_payload_keys.slice(0, 8).map((k) => (
                      <span key={k} className="mono-tag">
                        {k}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </article>
          ))}
        </div>

        <div
          className="card card-pad"
          style={{
            marginBlockStart: "1rem",
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "0.75rem",
          }}
        >
          <div style={{ display: "grid", gap: "0.25rem" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontWeight: 600 }}>
              <CalendarClock size={16} color="var(--accent)" aria-hidden="true" />
              <span>Sincronització automàtica · Consell General (Actes, BCG i Diaris)</span>
            </div>
            <p style={{ margin: 0, fontSize: "0.83rem", color: "var(--ink-secondary)" }}>
              {syncStatus ? (
                <>
                  {syncStatus.scheduler_enabled
                    ? `Activa cada ${syncStatus.interval_hours} h`
                    : "Planificació automàtica desactivada"}
                  {` · ${syncStatus.indexed_sessions_count} documents indexats`}
                  {syncStatus.last_run_at &&
                    ` · Última revisió: ${new Date(syncStatus.last_run_at).toLocaleString("ca-AD")}`}
                  {syncStatus.last_summary &&
                    ` (${syncStatus.last_summary.processed_docs} nous, ${syncStatus.last_summary.chunks_indexed} fragments)`}
                </>
              ) : (
                "Comprova i indexa incrementalment Actes del Ple, BCG i Diaris oficials des de consellgeneral.ad."
              )}
            </p>
          </div>
          <button
            type="button"
            className="btn-secondary"
            onClick={handleSyncDiari}
            disabled={syncingDiari || Boolean(syncStatus?.is_running)}
          >
            <RefreshCw size={14} aria-hidden="true" />
            {syncStatus?.is_running || syncingDiari
              ? "Sincronitzant..."
              : "Sincronitzar ara"}
          </button>
        </div>

        <div
          className="card card-pad"
          style={{
            marginBlockStart: "0.75rem",
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "0.75rem",
          }}
        >
          <div style={{ display: "grid", gap: "0.25rem" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontWeight: 600 }}>
              <CalendarClock size={16} color="var(--accent)" aria-hidden="true" />
              <span>Sincronització automàtica · Estadística, Pressupostos i CASS</span>
            </div>
            <p style={{ margin: 0, fontSize: "0.83rem", color: "var(--ink-secondary)" }}>
              {estSyncStatus ? (
                <>
                  {estSyncStatus.scheduler_enabled
                    ? `Activa cada ${estSyncStatus.interval_hours} h`
                    : "Planificació automàtica desactivada"}
                  {` · ${estSyncStatus.indexed_docs_count} sèries/informes indexats`}
                  {estSyncStatus.last_run_at &&
                    ` · Última revisió: ${new Date(estSyncStatus.last_run_at).toLocaleString("ca-AD")}`}
                  {estSyncStatus.last_summary &&
                    ` (${estSyncStatus.last_summary.processed_docs} nous, ${estSyncStatus.last_summary.chunks_indexed} fragments)`}
                </>
              ) : (
                "Indexa incrementalment publicacions, notes de premsa, API oficial d'estadistica.ad i informes PDF de la CASS."
              )}
            </p>
          </div>
          <button
            type="button"
            className="btn-secondary"
            onClick={handleSyncEstadistica}
            disabled={syncingEst || Boolean(estSyncStatus?.is_running)}
          >
            <RefreshCw size={14} aria-hidden="true" />
            {estSyncStatus?.is_running || syncingEst
              ? "Sincronitzant..."
              : "Sincronitzar ara"}
          </button>
        </div>
      </section>

      {/* Cerca directa al corpus Qdrant */}
      <section className="card card-pad" aria-labelledby="search-corpus-heading">
        <h2 id="search-corpus-heading" className="section-heading">
          Cerca semàntica + reranking del glossari andorrà
        </h2>
        <p className="section-desc">
          Prova la recuperació directa sobre Qdrant abans de passar pels agents adversaris.
        </p>

        <form onSubmit={handleSearch} className="form-grid">
          <div className="form-row-2">
            <div>
              <label htmlFor="corpus-q" className="field-label">
                Consulta oficial
              </label>
              <input
                id="corpus-q"
                type="text"
                className="input"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Ex.: pròrroga lloguer IPC, competències POUP Comú, tipus IGI..."
              />
            </div>
            <div>
              <label htmlFor="corpus-col" className="field-label">
                Col·lecció
              </label>
              <select
                id="corpus-col"
                className="select"
                value={filterCol}
                onChange={(e) => setFilterCol(e.target.value as CollectionKey | "")}
              >
                <option value="">Totes les col·leccions oficials</option>
                <option value="bopa_lleis">bopa_lleis (BOPA i normativa)</option>
                <option value="estadistica_gov">estadistica_gov (Estadística i Pressupost)</option>
                <option value="consell_general">consell_general (Sessions i votacions)</option>
                <option value="justicia_tc_tsj">justicia_tc_tsj (Jurisprudència TC/TSJ)</option>
              </select>
            </div>
          </div>

          <div>
            <button type="submit" className="btn-primary" disabled={searching || query.trim().length < 3}>
              <Search size={15} aria-hidden="true" />
              {searching ? "Cercant..." : "Cercar a Qdrant"}
            </button>
          </div>
        </form>

        {hits.length > 0 && (
          <div style={{ marginBlockStart: "1.25rem" }}>
            {hits.map((ev) => (
              <div key={ev.evidence_id} className="evidence-item">
                <div
                  style={{
                    display: "flex",
                    flexWrap: "wrap",
                    justifyContent: "space-between",
                    gap: "0.4rem",
                    marginBlockEnd: "0.35rem",
                  }}
                >
                  <strong>
                    [{ev.evidence_id}] {ev.title}
                  </strong>
                  <span className="mono-tags">
                    <span className="mono-tag">{ev.collection}</span>
                    {ev.reference_code && <span className="mono-tag">{ev.reference_code}</span>}
                    <span className="mono-tag">score: {Math.round(ev.relevance_score * 100)}%</span>
                    {ev.glossary_boost > 0 && (
                      <span className="mono-tag">+{Math.round(ev.glossary_boost * 100)}% glossari</span>
                    )}
                  </span>
                </div>
                <p style={{ margin: "0 0 0.45rem", color: "var(--ink-secondary)", fontSize: "0.9rem" }}>
                  {ev.exact_quote}
                </p>
                {ev.table_markdown && (
                  <MarkdownDataTable markdown={ev.table_markdown} caption={ev.title} />
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Glossari institucional d'Andorra */}
      <section className="card card-pad" aria-labelledby="glossary-heading">
        <h2
          id="glossary-heading"
          className="section-heading"
          style={{ display: "flex", alignItems: "center", gap: "0.45rem" }}
        >
          <BookMarked size={19} aria-hidden="true" />
          Glossari jurídic i institucional andorrà ({glossary.length} termes)
        </h2>
        <p className="section-desc">
          Injectat als prompts dels agents i al reranking de Qdrant per evitar confusions amb
          l&apos;ordenament espanyol o català (BOE vs. BOPA, Ajuntament vs. Comú, IVA vs. IGI).
        </p>

        <details className="accordion-item">
          <summary>Mostrar tots els termes del glossari oficial d&apos;Andorra</summary>
          <div className="accordion-body">
            <div className="glossary-grid" style={{ marginBlockStart: "0.65rem" }}>
              {glossary.map((item) => (
                <div key={item.term} className="glossary-item">
                  <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                    <strong>{item.term}</strong>
                    <span className="mono-tag">{item.category}</span>
                  </div>
                  <p style={{ margin: "0.4rem 0", fontSize: "0.84rem", color: "var(--ink-secondary)" }}>
                    {item.definition}
                  </p>
                  {item.avoid_confusion_with.length > 0 && (
                    <p style={{ margin: 0, fontSize: "0.78rem", color: "var(--crimson)" }}>
                      No confondre amb: {item.avoid_confusion_with.join(", ")}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </div>
        </details>
      </section>
    </div>
  );
}
