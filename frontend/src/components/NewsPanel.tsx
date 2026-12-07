"use client";

import { useCallback, useEffect, useId, useState } from "react";
import {
  AtSign,
  BookOpen,
  CheckCircle2,
  Database,
  ExternalLink,
  FileText,
  Flame,
  Loader2,
  Newspaper,
  PencilLine,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Users,
} from "lucide-react";
import {
  fetchRssandNews,
  fetchXPosts,
  ingestRssandOfficial,
  verifyRssandNewsItem,
  verifyStatement,
  verifyXPost,
} from "@/lib/api";
import type {
  RssandIngestResponse,
  RssandNewsItem,
  RssandNewsResponse,
  VerificationReport,
  XPostItem,
  XPostsResponse,
} from "@/types/verification";
import { VerificationCard } from "./VerificationCard";

interface NewsPanelProps {
  xRefreshToken?: number;
  onCorpusUpdated?: () => void;
  onOpenXTab?: () => void;
  onEditInVerifier?: (draft: { statement: string; speaker: string; context: string }) => void;
}

type UnifiedFeedEntry =
  | { kind: "news"; key: string; score: number; date: string; item: RssandNewsItem }
  | { kind: "x"; key: string; score: number; date: string; post: XPostItem };

const QUICK_PROMPTS: { label: string; query: string }[] = [
  {
    label: "Què diu la llei sobre l'IGI?",
    query: "Quin és el tipus general de l'IGI a Andorra i quines excepcions preveu la llei?",
  },
  {
    label: "Evolució lloguers i salaris",
    query: "Com han evolucionat els preus del lloguer i els salaris a Andorra segons les dades oficials?",
  },
  {
    label: "Contrastar dada sobre lloguer",
    query: "Els lloguers a Andorra s'han doblat en cinc anys i la llei prohibeix recuperar el pis per ús propi.",
  },
];

export function NewsPanel({
  xRefreshToken = 0,
  onCorpusUpdated,
  onOpenXTab,
  onEditInVerifier,
}: NewsPanelProps) {
  const quickAskId = useId();
  const [quickQuery, setQuickQuery] = useState("");
  const [quickLoading, setQuickLoading] = useState(false);
  const [quickError, setQuickError] = useState<string | null>(null);
  const [quickReport, setQuickReport] = useState<VerificationReport | null>(null);

  const [kind, setKind] = useState<"controversial" | "x" | "press" | "official">("controversial");
  const [searchQuery, setSearchQuery] = useState("");
  const [rssandUrlOverride, setRssandUrlOverride] = useState("");
  const [feed, setFeed] = useState<RssandNewsResponse | null>(null);
  const [xFeed, setXFeed] = useState<XPostsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [ingesting, setIngesting] = useState(false);
  const [ingestResult, setIngestResult] = useState<RssandIngestResponse | null>(null);
  const [ingestError, setIngestError] = useState<string | null>(null);

  const [verifyingKey, setVerifyingKey] = useState<string | null>(null);
  const [reportsByKey, setReportsByKey] = useState<Record<string, VerificationReport>>({});
  const [verifyErrorsByKey, setVerifyErrorsByKey] = useState<Record<string, string>>({});

  const loadFeed = useCallback(
    async (opts?: { refresh?: boolean }) => {
      setLoading(true);
      setError(null);
      try {
        const rssandKind = kind === "x" ? "controversial" : kind;
        const [newsResult, xResult] = await Promise.allSettled([
          fetchRssandNews({
            kind: rssandKind,
            q: searchQuery.trim() || undefined,
            limit: 30,
            refresh: opts?.refresh,
            rssand_url: rssandUrlOverride.trim() || undefined,
          }),
          fetchXPosts({
            kind: "controversial",
            q: searchQuery.trim() || undefined,
            limit: 30,
            refresh: opts?.refresh,
          }),
        ]);

        if (newsResult.status === "fulfilled") {
          setFeed(newsResult.value);
        } else if (kind !== "x") {
          setError(
            newsResult.reason instanceof Error
              ? newsResult.reason.message
              : "No s'ha pogut carregar el radar polític des de RSSAnd."
          );
        }

        if (xResult.status === "fulfilled") {
          setXFeed(xResult.value);
        }
      } finally {
        setLoading(false);
      }
    },
    [kind, searchQuery, rssandUrlOverride]
  );

  useEffect(() => {
    void loadFeed();
  }, [loadFeed, xRefreshToken]);

  const handleVerifyItem = async (item: RssandNewsItem) => {
    const key = item.link || item.title;
    setVerifyingKey(key);
    setVerifyErrorsByKey((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
    try {
      const report = await verifyRssandNewsItem({
        title: item.title,
        snippet: item.snippet,
        source: item.source,
        source_id: item.source_id,
        link: item.link,
        date: item.date,
        practice_area: item.practice_area,
      });
      setReportsByKey((prev) => ({ ...prev, [key]: report }));
    } catch (err) {
      setVerifyErrorsByKey((prev) => ({
        ...prev,
        [key]: err instanceof Error ? err.message : "Error auditant la declaració.",
      }));
    } finally {
      setVerifyingKey(null);
    }
  };

  const handleVerifyXPost = async (post: XPostItem) => {
    const key = `x:${post.post_id}`;
    setVerifyingKey(key);
    setVerifyErrorsByKey((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
    try {
      const res = await verifyXPost({
        url_or_text: post.text,
        author_handle: post.author_handle || undefined,
        author_name: post.author_name || undefined,
        thread_context: post.thread_context || undefined,
        save_to_radar: false,
      });
      setReportsByKey((prev) => ({ ...prev, [key]: res.report }));
    } catch (err) {
      setVerifyErrorsByKey((prev) => ({
        ...prev,
        [key]: err instanceof Error ? err.message : "Error auditant la piulada.",
      }));
    } finally {
      setVerifyingKey(null);
    }
  };

  const handleEditXPostInVerifier = (post: XPostItem) => {
    if (!onEditInVerifier) return;
    const speaker = post.author_handle
      ? `${post.author_name} (@${post.author_handle})`
      : post.author_name || "Compte d'X";
    const context = [
      "X / Piulada",
      post.published_at ? post.published_at.slice(0, 10) : "",
      post.url,
    ]
      .filter(Boolean)
      .join(" · ");
    onEditInVerifier({ statement: post.text, speaker, context });
  };

  const handleEditInVerifier = (item: RssandNewsItem) => {
    if (!onEditInVerifier) return;
    const statement = item.extracted_quote
      ? `«${item.extracted_quote}» — ${item.title}`
      : item.snippet
        ? `${item.title}. ${item.snippet}`
        : item.title;
    const speaker =
      item.detected_actors.length > 0 ? item.detected_actors.slice(0, 2).join(", ") : item.source;
    const context = [
      `Recollit a ${item.source}`,
      item.date ? item.date.slice(0, 10) : "",
      item.practice_area,
    ]
      .filter(Boolean)
      .join(" · ");
    onEditInVerifier({ statement, speaker, context });
  };

  const handleQuickAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = quickQuery.trim();
    if (trimmed.length < 8) {
      setQuickError("Escriu una pregunta o declaració d'almenys 8 caràcters.");
      return;
    }
    setQuickLoading(true);
    setQuickError(null);
    setQuickReport(null);
    try {
      const report = await verifyStatement({ statement: trimmed, top_k: 6 });
      setQuickReport(report);
    } catch (err) {
      setQuickError(err instanceof Error ? err.message : "Error consultant les fonts oficials.");
    } finally {
      setQuickLoading(false);
    }
  };

  const handleIngestOfficial = async () => {
    setIngesting(true);
    setIngestError(null);
    setIngestResult(null);
    try {
      const res = await ingestRssandOfficial({
        rssand_url: rssandUrlOverride.trim() || undefined,
        include_official_news: true,
        include_parliamentary: true,
        max_official_news: 35,
        max_parliamentary: 35,
      });
      setIngestResult(res);
      onCorpusUpdated?.();
    } catch (err) {
      setIngestError(
        err instanceof Error ? err.message : "Error sincronitzant les fonts oficials."
      );
    } finally {
      setIngesting(false);
    }
  };

  const xItems = xFeed?.items || [];
  const newsItems = feed?.items || [];
  const combinedControversialCount =
    (feed?.controversial_count || 0) + (xFeed?.controversial_count || 0);

  const unifiedEntries: UnifiedFeedEntry[] = (() => {
    if (kind === "x") {
      return xItems.map((post) => ({
        kind: "x" as const,
        key: `x:${post.post_id}`,
        score: post.controversy_score,
        date: post.published_at || post.captured_at || "",
        post,
      }));
    }
    const newsEntries: UnifiedFeedEntry[] = newsItems.map((item) => ({
      kind: "news" as const,
      key: item.link || item.title,
      score: item.controversy_score,
      date: item.date || "",
      item,
    }));
    if (kind !== "controversial") {
      return newsEntries;
    }
    const xEntries: UnifiedFeedEntry[] = xItems.map((post) => ({
      kind: "x" as const,
      key: `x:${post.post_id}`,
      score: post.controversy_score,
      date: post.published_at || post.captured_at || "",
      post,
    }));
    return [...xEntries, ...newsEntries].sort(
      (a, b) => b.score - a.score || b.date.localeCompare(a.date)
    );
  })();

  return (
    <div>
      <header className="page-intro page-intro--wide">
        <div className="rssand-header-row">
          <div>
            <p className="eyebrow">Actualitat · Verificació i Context Oficial</p>
            <h1 id="rssand-heading" className="page-title">
              Verificacions i context oficial
            </h1>
            <p className="page-lead">
              Contrast ràpid per a periodistes i ciutadania: quan una declaració o notícia inclou
              xifres o lleis comprovables emet veredicte (<strong>Cert / Imprecís / Fals</strong>);
              quan és un debat polític o una consulta oberta genera una{" "}
              <strong>Fitxa de Context Oficial</strong> amb el BOPA, Estadística i el Consell General.
            </p>
          </div>
          <button
            type="button"
            className="btn-secondary"
            disabled={ingesting}
            onClick={handleIngestOfficial}
            title="Indexa comunicats oficials i iniciatives parlamentàries (mai premsa) a Qdrant"
          >
            {ingesting ? (
              <>
                <Loader2 size={15} className="spin" aria-hidden="true" />
                Sincronitzant corpus...
              </>
            ) : (
              <>
                <Database size={15} aria-hidden="true" />
                Sincronitzar fonts oficials a Qdrant
              </>
            )}
          </button>
        </div>
      </header>

      {/* Barra directa ciutadana i periodística: Pregunta o contrasta */}
      <section className="card card-pad quick-ask-card" aria-labelledby="quick-ask-heading">
        <div className="quick-ask-header">
          <div>
            <p className="eyebrow" style={{ marginBlockEnd: "0.25rem" }}>
              Consulta directa · Mode dual automàtic
            </p>
            <h2 id="quick-ask-heading" className="section-heading" style={{ margin: 0 }}>
              Pregunta a les fonts oficials o contrasta una declaració
            </h2>
          </div>
          <span className="type-tag">
            <BookOpen size={12} aria-hidden="true" style={{ marginInlineEnd: "0.3rem" }} />
            Veredicte o Context Oficial
          </span>
        </div>

        <form className="quick-ask-form" onSubmit={(e) => void handleQuickAsk(e)}>
          <label htmlFor={quickAskId} className="sr-only">
            Pregunta o declaració a contrastar contra el corpus oficial d&apos;Andorra
          </label>
          <input
            id={quickAskId}
            type="text"
            className="input"
            placeholder="Ex.: «Què diu la llei sobre les pròrrogues de lloguer?» o enganxa una afirmació amb xifres..."
            value={quickQuery}
            onChange={(e) => setQuickQuery(e.target.value)}
          />
          <button type="submit" className="btn-primary" disabled={quickLoading}>
            {quickLoading ? (
              <>
                <Loader2 size={15} className="spin" aria-hidden="true" />
                Consultant corpus...
              </>
            ) : (
              <>
                <Search size={15} aria-hidden="true" />
                Consultar / Verificar
              </>
            )}
          </button>
        </form>

        <div className="chip-row" style={{ marginBlockStart: "0.65rem" }}>
          {QUICK_PROMPTS.map((preset) => (
            <button
              key={preset.label}
              type="button"
              className="chip-btn"
              onClick={() => {
                setQuickQuery(preset.query);
                setQuickError(null);
              }}
            >
              <Sparkles size={12} aria-hidden="true" />
              {preset.label}
            </button>
          ))}
        </div>

        {quickError && (
          <div role="alert" className="error-banner">
            {quickError}
          </div>
        )}

        {quickReport && (
          <div className="results-stack">
            {quickReport.results.map((res) => (
              <VerificationCard key={res.claim.claim_id} result={res} />
            ))}
          </div>
        )}
      </section>

      <section className="card card-pad" aria-labelledby="rssand-heading">
        {ingestResult && (
          <div className="rssand-ingest-banner" role="status">
            <CheckCircle2 size={16} aria-hidden="true" />
            <span>
              Indexats <strong>{ingestResult.total_chunks_indexed} fragments</strong> (
              {ingestResult.official_news_processed} comunicats oficials +{" "}
              {ingestResult.parliamentary_processed} iniciatives parlamentàries) a{" "}
              <code>{ingestResult.collections_updated.join(", ") || "sense canvis"}</code>.
            </span>
          </div>
        )}

        {ingestError && (
          <div className="error-banner" role="alert">
            {ingestError}
          </div>
        )}

        <div className="rssand-toolbar">
          <div className="chip-row" role="group" aria-label="Filtrar tipus de contingut">
            <button
              type="button"
              className={`chip-btn ${kind === "controversial" ? "chip-btn--active" : ""}`}
              aria-pressed={kind === "controversial"}
              onClick={() => setKind("controversial")}
            >
              <Flame size={13} aria-hidden="true" />
              Declaracions controvertides {feed || xFeed ? `(${combinedControversialCount})` : ""}
            </button>
            <button
              type="button"
              className={`chip-btn ${kind === "x" ? "chip-btn--active" : ""}`}
              aria-pressed={kind === "x"}
              onClick={() => setKind("x")}
            >
              <AtSign size={13} aria-hidden="true" />
              X / Piulades {xFeed ? `(${xFeed.controversial_count})` : ""}
            </button>
            <button
              type="button"
              className={`chip-btn ${kind === "press" ? "chip-btn--active" : ""}`}
              aria-pressed={kind === "press"}
              onClick={() => setKind("press")}
            >
              Tota la premsa {feed ? `(${feed.press_count})` : ""}
            </button>
            <button
              type="button"
              className={`chip-btn ${kind === "official" ? "chip-btn--active" : ""}`}
              aria-pressed={kind === "official"}
              onClick={() => setKind("official")}
            >
              Fonts oficials {feed ? `(${feed.official_count})` : ""}
            </button>
            {onOpenXTab && (
              <button
                type="button"
                className="chip-btn"
                onClick={onOpenXTab}
                title="Enganxa la URL o text d'una piulada d'X per auditar-la"
              >
                + Validar piulada d&apos;X
              </button>
            )}
          </div>

          <form
            className="rssand-search-form"
            onSubmit={(e) => {
              e.preventDefault();
              void loadFeed();
            }}
          >
            <input
              type="search"
              className="input"
              aria-label="Cercar declaracions o actors polítics"
              placeholder="Filtrar per actor o tema (ex. Espot, Concòrdia, lloguer, IGI, vaga)..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
            <input
              type="url"
              className="input rssand-url-input"
              aria-label="URL alternativa de RSSAnd (opcional)"
              placeholder={feed?.rssand_url || "http://localhost:3001"}
              value={rssandUrlOverride}
              onChange={(e) => setRssandUrlOverride(e.target.value)}
            />
            <button
              type="button"
              className="btn-secondary"
              disabled={loading}
              onClick={() => void loadFeed({ refresh: true })}
            >
              <RefreshCw size={14} className={loading ? "spin" : ""} aria-hidden="true" />
              Actualitzar
            </button>
          </form>
        </div>
      </section>

      {error && (
        <div role="alert" className="error-banner">
          {error} — Assegura&apos;t que <code>rssand</code> està arrencat o indica la seva URL al camp
          superior.
        </div>
      )}

      {loading && !feed && (
        <div className="card card-pad" style={{ marginBlockStart: "1rem", textAlign: "center" }}>
          <Loader2 size={20} className="spin" aria-hidden="true" /> Analitzant declaracions polítiques
          d&apos;Andorra des de RSSAnd...
        </div>
      )}

      {(feed || xFeed) && (
        <div className="rssand-news-list">
          {unifiedEntries.length === 0 ? (
            <div className="card card-pad" style={{ color: "var(--ink-muted)" }}>
              {kind === "x" ? (
                <>
                  Encara no hi ha piulades d&apos;X controvertides al radar. Obre la pestanya{" "}
                  <strong>«X / Piulades»</strong> per enganxar una URL de piulada o escanejar els
                  comptes monitoritzats.
                </>
              ) : (
                <>
                  No s&apos;han detectat declaracions polítiques controvertides amb els filtres
                  actuals. Pots provar «Tota la premsa» o enganxar directament una declaració a la
                  pestanya «Comprovar declaració».
                </>
              )}
            </div>
          ) : (
            unifiedEntries.map((entry) => {
              if (entry.kind === "x") {
                const post = entry.post;
                const key = entry.key;
                const isVerifying = verifyingKey === key;
                const report = reportsByKey[key];
                const verifyErr = verifyErrorsByKey[key];
                const dateLabel = post.published_at ? post.published_at.slice(0, 10) : "";

                return (
                  <article key={key} className="card card-pad rssand-card">
                    <div className="rssand-card-meta">
                      <div className="chip-row">
                        <span className="x-badge">
                          <AtSign size={12} aria-hidden="true" />
                          X / Piulada
                        </span>
                        {post.is_political_claim && (
                          <span
                            className="rssand-controversy-pill"
                            title="Índex de controvèrsia política i auditabilitat"
                          >
                            <Flame size={12} aria-hidden="true" />
                            Declaració política · {post.controversy_score}/100
                          </span>
                        )}
                        <span className="rssand-actor-chip">
                          <Users size={11} aria-hidden="true" />
                          {post.author_name}
                          {post.author_handle ? ` (@${post.author_handle})` : ""}
                        </span>
                      </div>
                      {dateLabel && (
                        <time className="rssand-date" dateTime={post.published_at}>
                          {dateLabel}
                        </time>
                      )}
                    </div>

                    <blockquote className="x-post-body" cite={post.url || undefined}>
                      {post.text}
                    </blockquote>

                    {post.quoted_text && (
                      <div className="x-quote-card">
                        <span className="eyebrow">
                          Piulada citada {post.quoted_author ? `· ${post.quoted_author}` : ""}
                        </span>
                        <p>{post.quoted_text}</p>
                      </div>
                    )}

                    {post.detected_signals.length > 0 && (
                      <div className="rssand-signal-row">
                        {post.detected_signals.map((sig) => (
                          <span key={sig} className="rssand-tag">
                            {sig}
                          </span>
                        ))}
                      </div>
                    )}

                    <div className="rssand-card-actions">
                      <button
                        type="button"
                        className="btn-primary"
                        disabled={isVerifying}
                        onClick={() => void handleVerifyXPost(post)}
                      >
                        {isVerifying ? (
                          <>
                            <Loader2 size={15} className="spin" aria-hidden="true" />
                            Auditant piulada...
                          </>
                        ) : (
                          <>
                            <ShieldCheck size={15} aria-hidden="true" />
                            {report ? "Tornar a auditar" : "Auditar piulada"}
                          </>
                        )}
                      </button>

                      {onEditInVerifier && (
                        <button
                          type="button"
                          className="btn-secondary"
                          onClick={() => handleEditXPostInVerifier(post)}
                        >
                          <PencilLine size={14} aria-hidden="true" />
                          Editar al Verificador
                        </button>
                      )}

                      {post.url && (
                        <a
                          href={post.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="btn-secondary"
                        >
                          Veure a X <ExternalLink size={13} aria-hidden="true" />
                        </a>
                      )}
                    </div>

                    {verifyErr && (
                      <div role="alert" className="error-banner">
                        {verifyErr}
                      </div>
                    )}

                    {report && (
                      <div className="rssand-inline-report">
                        {report.results.map((res) => (
                          <VerificationCard key={res.claim.claim_id} result={res} />
                        ))}
                      </div>
                    )}
                  </article>
                );
              }

              const item = entry.item;
              const key = entry.key;
              const isVerifying = verifyingKey === key;
              const report = reportsByKey[key];
              const verifyErr = verifyErrorsByKey[key];
              const dateLabel = item.date ? item.date.slice(0, 10) : "";

              return (
                <article key={key} className="card card-pad rssand-card">
                  <div className="rssand-card-meta">
                    <div className="chip-row">
                      {item.is_political_claim && (
                        <span className="rssand-controversy-pill" title="Índex de controvèrsia política i auditabilitat">
                          <Flame size={12} aria-hidden="true" />
                          Declaració política · {item.controversy_score}/100
                        </span>
                      )}
                      <span
                        className={`rssand-badge ${
                          item.is_press ? "rssand-badge--press" : "rssand-badge--official"
                        }`}
                      >
                        <Newspaper size={12} aria-hidden="true" />
                        {item.source}
                      </span>
                      {item.detected_actors.map((actor) => (
                        <span key={actor} className="rssand-actor-chip">
                          <Users size={11} aria-hidden="true" />
                          {actor}
                        </span>
                      ))}
                    </div>
                    {dateLabel && <time className="rssand-date">{dateLabel}</time>}
                  </div>

                  <h3 className="rssand-card-title">{item.title}</h3>

                  {item.extracted_quote && (
                    <blockquote className="rssand-quote-callout">
                      «{item.extracted_quote}»
                    </blockquote>
                  )}

                  {item.snippet && <p className="rssand-card-snippet">{item.snippet}</p>}

                  {item.detected_signals.length > 0 && (
                    <div className="rssand-signal-row">
                      {item.detected_signals.map((sig) => (
                        <span key={sig} className="rssand-tag">
                          {sig}
                        </span>
                      ))}
                    </div>
                  )}

                  <div className="rssand-card-actions">
                    <button
                      type="button"
                      className="btn-primary"
                      disabled={isVerifying}
                      onClick={() => void handleVerifyItem(item)}
                    >
                      {isVerifying ? (
                        <>
                          <Loader2 size={15} className="spin" aria-hidden="true" />
                          Llegint article i contrastant...
                        </>
                      ) : (
                        <>
                          <ShieldCheck size={15} aria-hidden="true" />
                          {report ? "Tornar a analitzar" : "Verificar i contextualitzar"}
                        </>
                      )}
                    </button>

                    {onEditInVerifier && (
                      <button
                        type="button"
                        className="btn-secondary"
                        onClick={() => handleEditInVerifier(item)}
                        title="Carrega aquesta declaració a la pestanya principal per aïllar o ajustar la frase exacta"
                      >
                        <PencilLine size={14} aria-hidden="true" />
                        Editar al Verificador
                      </button>
                    )}

                    {item.link && (
                      <a
                        href={item.link}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="btn-secondary"
                      >
                        Font original <ExternalLink size={13} aria-hidden="true" />
                      </a>
                    )}
                  </div>

                  {verifyErr && (
                    <div role="alert" className="error-banner">
                      {verifyErr}
                    </div>
                  )}

                  {report && (
                    <div className="rssand-inline-report">
                      {report.source_article_note && (
                        <div className="article-source-note" role="status">
                          <FileText size={14} aria-hidden="true" />
                          <span>{report.source_article_note}</span>
                        </div>
                      )}
                      {report.results.map((res) => (
                        <VerificationCard key={res.claim.claim_id} result={res} />
                      ))}
                    </div>
                  )}
                </article>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
