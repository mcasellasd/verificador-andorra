"use client";

import { useCallback, useEffect, useId, useState } from "react";
import {
  AtSign,
  CheckCircle2,
  ExternalLink,
  Flame,
  Loader2,
  PencilLine,
  Plus,
  Radio,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Users,
} from "lucide-react";
import {
  fetchXAccounts,
  fetchXPosts,
  inspectXPost,
  scanXRadar,
  upsertXAccount,
  verifyXPost,
} from "@/lib/api";
import type {
  VerificationReport,
  XAccountConfig,
  XAccountsStatusResponse,
  XPostItem,
  XPostsResponse,
  XRadarScanSummary,
} from "@/types/verification";
import { VerificationCard } from "./VerificationCard";

interface XPanelProps {
  onEditInVerifier?: (draft: { statement: string; speaker: string; context: string }) => void;
  onPostsUpdated?: () => void;
}

const EXAMPLE_TWEETS: {
  label: string;
  handle: string;
  text: string;
  context?: string;
}[] = [
  {
    label: "Habitatge i pròrrogues",
    handle: "@GovernAndorra",
    text: "Hem aprovat pròrrogues de lloguer i destinat més de 15 milions d'euros a habitatge assequible per protegir les famílies d'Andorra.",
  },
  {
    label: "IGI i fiscalitat",
    handle: "@Concordia_AD",
    text: "La llei de l'IGI manté el tipus general al 4,5%, però l'augment del cost de la vida ha duplicat la pressió fiscal indirecta sobre els salaris.",
  },
  {
    label: "Acord d'Associació UE",
    handle: "@XavierEspot",
    text: "L'Acord d'Associació amb la Unió Europea garanteix la preservació de la sobirania fiscal d'Andorra i no obliga a harmonitzar l'IRPF ni l'IGI.",
  },
];

function providerLabel(mode: XAccountsStatusResponse["provider_mode"] | undefined): string {
  if (mode === "x_api_v2") return "X API v2 activa";
  if (mode === "rss_bridge") return "Pont RSS d'X actiu";
  return "Mode manual + Radar local";
}

export function XPanel({ onEditInVerifier, onPostsUpdated }: XPanelProps) {
  const inputId = useId();
  const handleInputId = useId();
  const threadInputId = useId();

  // Mode 1: manual URL or tweet text
  const [urlOrText, setUrlOrText] = useState("");
  const [authorHandle, setAuthorHandle] = useState("");
  const [threadContext, setThreadContext] = useState("");
  const [saveToRadar, setSaveToRadar] = useState(true);

  const [inspecting, setInspecting] = useState(false);
  const [verifyingManual, setVerifyingManual] = useState(false);
  const [manualError, setManualError] = useState<string | null>(null);
  const [previewPost, setPreviewPost] = useState<XPostItem | null>(null);
  const [manualReport, setManualReport] = useState<VerificationReport | null>(null);

  // Mode 2: X Radar & watchlist
  const [status, setStatus] = useState<XAccountsStatusResponse | null>(null);
  const [postsResp, setPostsResp] = useState<XPostsResponse | null>(null);
  const [feedKind, setFeedKind] = useState<"controversial" | "all">("controversial");
  const [selectedHandle, setSelectedHandle] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState("");
  const [loadingFeed, setLoadingFeed] = useState(false);
  const [feedError, setFeedError] = useState<string | null>(null);

  const [scanning, setScanning] = useState(false);
  const [scanSummary, setScanSummary] = useState<XRadarScanSummary | null>(null);

  // Add account inline form
  const [newHandle, setNewHandle] = useState("");
  const [newDisplayName, setNewDisplayName] = useState("");
  const [newRole, setNewRole] = useState("");
  const [newCategory, setNewCategory] = useState<XAccountConfig["category"]>("parlament");
  const [addingAccount, setAddingAccount] = useState(false);
  const [accountMessage, setAccountMessage] = useState<string | null>(null);

  // Per-card verification state
  const [verifyingPostId, setVerifyingPostId] = useState<string | null>(null);
  const [reportsByPostId, setReportsByPostId] = useState<Record<string, VerificationReport>>({});
  const [errorsByPostId, setErrorsByPostId] = useState<Record<string, string>>({});

  const loadRadar = useCallback(
    async (opts?: { refresh?: boolean }) => {
      setLoadingFeed(true);
      setFeedError(null);
      try {
        const [accStatus, posts] = await Promise.all([
          fetchXAccounts(),
          fetchXPosts({
            kind: feedKind,
            handle: selectedHandle || undefined,
            q: searchQuery.trim() || undefined,
            limit: 40,
            refresh: opts?.refresh,
          }),
        ]);
        setStatus(accStatus);
        setPostsResp(posts);
      } catch (err) {
        setFeedError(
          err instanceof Error ? err.message : "No s'ha pogut carregar el Radar d'X."
        );
      } finally {
        setLoadingFeed(false);
      }
    },
    [feedKind, selectedHandle, searchQuery]
  );

  useEffect(() => {
    void loadRadar();
  }, [loadRadar]);

  const handlePreview = async () => {
    const trimmed = urlOrText.trim();
    if (trimmed.length < 5) {
      setManualError("Enganxa la URL d'una piulada d'X o un text d'almenys 5 caràcters.");
      return;
    }
    setInspecting(true);
    setManualError(null);
    try {
      const post = await inspectXPost({
        url_or_text: trimmed,
        author_handle: authorHandle.trim() || undefined,
        thread_context: threadContext.trim() || undefined,
      });
      setPreviewPost(post);
    } catch (err) {
      setManualError(err instanceof Error ? err.message : "Error analitzant la piulada.");
    } finally {
      setInspecting(false);
    }
  };

  const handleVerifyManual = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = urlOrText.trim();
    if (trimmed.length < 5) {
      setManualError("Enganxa la URL d'una piulada d'X o el text literal per auditar-lo.");
      return;
    }
    setVerifyingManual(true);
    setManualError(null);
    setManualReport(null);
    try {
      const res = await verifyXPost({
        url_or_text: trimmed,
        author_handle: authorHandle.trim() || undefined,
        thread_context: threadContext.trim() || undefined,
        save_to_radar: saveToRadar,
      });
      setPreviewPost(res.post);
      setManualReport(res.report);
      if (saveToRadar) {
        await loadRadar();
        onPostsUpdated?.();
      }
    } catch (err) {
      setManualError(err instanceof Error ? err.message : "Error auditant la piulada.");
    } finally {
      setVerifyingManual(false);
    }
  };

  const handleScanNow = async () => {
    setScanning(true);
    setFeedError(null);
    try {
      const summary = await scanXRadar(8);
      setScanSummary(summary);
      await loadRadar();
      onPostsUpdated?.();
    } catch (err) {
      setFeedError(err instanceof Error ? err.message : "Error escanejant els comptes d'X.");
    } finally {
      setScanning(false);
    }
  };

  const handleAddAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newHandle.trim()) return;
    setAddingAccount(true);
    setAccountMessage(null);
    try {
      const saved = await upsertXAccount({
        handle: newHandle.trim(),
        display_name: newDisplayName.trim() || undefined,
        role: newRole.trim() || undefined,
        category: newCategory,
        enabled: true,
      });
      setNewHandle("");
      setNewDisplayName("");
      setNewRole("");
      setAccountMessage(`Compte @${saved.handle} afegit al Radar d'X.`);
      await loadRadar();
    } catch (err) {
      setAccountMessage(err instanceof Error ? err.message : "No s'ha pogut afegir el compte.");
    } finally {
      setAddingAccount(false);
    }
  };

  const handleVerifyRadarPost = async (post: XPostItem) => {
    setVerifyingPostId(post.post_id);
    setErrorsByPostId((prev) => {
      const next = { ...prev };
      delete next[post.post_id];
      return next;
    });
    try {
      const res = await verifyXPost({
        url_or_text: post.text,
        author_handle: post.author_handle || undefined,
        author_name: post.author_name || undefined,
        thread_context:
          [
            post.quoted_text
              ? `Piulada citada (${post.quoted_author || "X"}): ${post.quoted_text}`
              : "",
            post.thread_context || "",
          ]
            .filter(Boolean)
            .join(" | ") || undefined,
        save_to_radar: false,
      });
      setReportsByPostId((prev) => ({ ...prev, [post.post_id]: res.report }));
    } catch (err) {
      setErrorsByPostId((prev) => ({
        ...prev,
        [post.post_id]: err instanceof Error ? err.message : "Error auditant la piulada.",
      }));
    } finally {
      setVerifyingPostId(null);
    }
  };

  const handleEditPostInVerifier = (post: XPostItem) => {
    if (!onEditInVerifier) return;
    const speaker = post.author_handle
      ? `${post.author_name} (@${post.author_handle})`
      : post.author_name || "Compte d'X";
    const context = [
      "X / Piulada",
      post.published_at ? post.published_at.slice(0, 10) : "",
      post.url,
      post.thread_context || "",
    ]
      .filter(Boolean)
      .join(" · ");
    onEditInVerifier({ statement: post.text, speaker, context });
  };

  return (
    <div>
      <header className="page-intro page-intro--wide">
        <div className="rssand-header-row">
          <div>
            <p className="eyebrow">X (Twitter) · Verificació en temps real</p>
            <h1 id="x-panel-heading" className="page-title">
              Validador i Radar de piulades d&apos;X
            </h1>
            <p className="page-lead">
              Enganxa l&apos;enllaç o el text d&apos;una piulada política per detectar-hi afirmacions
              contrastables i auditar-les contra el BOPA, el Consell General, el TC/TSJ i Estadística.
              Les declaracions d&apos;alt valor s&apos;integren automàticament al feed de «Declaracions
              controvertides» amb l&apos;etiqueta <strong>X / Piulada</strong>.
            </p>
          </div>
          <span
            className={`status-pill ${
              status?.provider_mode && status.provider_mode !== "manual_only"
                ? "status-pill--openai"
                : ""
            }`}
          >
            <Radio size={13} aria-hidden="true" />
            {providerLabel(status?.provider_mode)}
          </span>
        </div>
      </header>

      {/* MODE 1: Manual URL / Text Tweet Verifier */}
      <section className="card card-pad" aria-labelledby="x-manual-heading">
        <h2 id="x-manual-heading" className="section-heading">
          1. Mode manual · Enganxa URL de la piulada o text
        </h2>
        <p className="section-desc">
          Si enganxes una URL (<code>https://x.com/usuari/status/...</code>), el motor n&apos;extreu
          automàticament el text, l&apos;autor i la piulada citada o resposta del fil quan és pública.
          També pots enganxar directament el text literal.
        </p>

        <form className="form-grid" onSubmit={(e) => void handleVerifyManual(e)}>
          <div>
            <label htmlFor={inputId} className="field-label">
              URL de la piulada d&apos;X o text literal
            </label>
            <textarea
              id={inputId}
              className="textarea"
              placeholder="Exemple: https://x.com/GovernAndorra/status/1234567890123456789  o enganxa el text de la piulada..."
              value={urlOrText}
              onChange={(e) => setUrlOrText(e.target.value)}
              required
            />
          </div>

          <details className="accordion-item">
            <summary>Context opcional del compte o del fil (handle @usuari, piulada pare)</summary>
            <div className="accordion-body form-grid">
              <div className="form-row-2">
                <div>
                  <label htmlFor={handleInputId} className="field-label">
                    Compte d&apos;X (@usuari)
                  </label>
                  <input
                    id={handleInputId}
                    type="text"
                    className="input"
                    placeholder="ex. @XavierEspot, @GovernAndorra, @Concordia_AD"
                    value={authorHandle}
                    onChange={(e) => setAuthorHandle(e.target.value)}
                  />
                </div>
                <div>
                  <label htmlFor={threadInputId} className="field-label">
                    Context del fil o debat
                  </label>
                  <input
                    id={threadInputId}
                    type="text"
                    className="input"
                    placeholder="ex. Fil sobre la Llei òmnibus d'habitatge / debat al Consell General"
                    value={threadContext}
                    onChange={(e) => setThreadContext(e.target.value)}
                  />
                </div>
              </div>
            </div>
          </details>

          <div className="actions-row">
            <label className="x-checkbox-label">
              <input
                type="checkbox"
                checked={saveToRadar}
                onChange={(e) => setSaveToRadar(e.target.checked)}
              />
              Desar la piulada al Radar d&apos;X i al feed de «Declaracions controvertides»
            </label>

            <div className="chip-row">
              <button
                type="button"
                className="btn-secondary"
                disabled={inspecting || verifyingManual}
                onClick={() => void handlePreview()}
              >
                {inspecting ? (
                  <>
                    <Loader2 size={14} className="spin" aria-hidden="true" />
                    Extraient...
                  </>
                ) : (
                  <>
                    <Search size={14} aria-hidden="true" />
                    Previsualitzar afirmacions
                  </>
                )}
              </button>

              <button
                type="submit"
                className="btn-primary"
                disabled={verifyingManual || inspecting}
              >
                {verifyingManual ? (
                  <>
                    <Loader2 size={15} className="spin" aria-hidden="true" />
                    Auditant piulada...
                  </>
                ) : (
                  <>
                    <ShieldCheck size={15} aria-hidden="true" />
                    Auditar piulada contra fonts oficials
                  </>
                )}
              </button>
            </div>
          </div>
        </form>

        <div className="examples-strip">
          <p className="examples-label">Exemples ràpids per provar el validador d&apos;X</p>
          <div className="chip-row">
            {EXAMPLE_TWEETS.map((ex) => (
              <button
                key={ex.label}
                type="button"
                className="chip-btn"
                onClick={() => {
                  setUrlOrText(ex.text);
                  setAuthorHandle(ex.handle);
                  setThreadContext(ex.context || "");
                  setManualError(null);
                }}
              >
                <Sparkles size={12} aria-hidden="true" />
                {ex.handle} · {ex.label}
              </button>
            ))}
          </div>
        </div>

        {manualError && (
          <div role="alert" className="error-banner">
            {manualError}
          </div>
        )}

        {previewPost && (
          <div className="x-preview-card" role="status" aria-live="polite">
            <div className="rssand-card-meta">
              <div className="chip-row">
                <span className="x-badge">
                  <AtSign size={12} aria-hidden="true" />
                  X / Piulada
                </span>
                {previewPost.is_political_claim && (
                  <span className="rssand-controversy-pill">
                    <Flame size={12} aria-hidden="true" />
                    Declaració política · {previewPost.controversy_score}/100
                  </span>
                )}
                <span className="type-tag">
                  {previewPost.is_verifiable_claim
                    ? "Conté afirmacions contrastables"
                    : "Baix contingut factual verificable"}
                </span>
                {previewPost.author_handle && (
                  <span className="rssand-actor-chip">@{previewPost.author_handle}</span>
                )}
              </div>
              <span className="type-tag">{previewPost.extraction_method}</span>
            </div>

            <blockquote className="x-post-body" cite={previewPost.url || undefined}>
              {previewPost.text}
            </blockquote>

            {previewPost.quoted_text && (
              <div className="x-quote-card">
                <span className="eyebrow">
                  Piulada citada {previewPost.quoted_author ? `· ${previewPost.quoted_author}` : ""}
                </span>
                <p>{previewPost.quoted_text}</p>
              </div>
            )}

            {previewPost.detected_signals.length > 0 && (
              <div className="rssand-signal-row">
                {previewPost.detected_signals.map((sig) => (
                  <span key={sig} className="rssand-tag">
                    {sig}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}

        {manualReport && (
          <div className="results-stack">
            {manualReport.results.map((res) => (
              <VerificationCard key={res.claim.claim_id} result={res} />
            ))}
          </div>
        )}
      </section>

      {/* MODE 2: Automatic X Radar */}
      <section className="card card-pad x-radar-section" aria-labelledby="x-radar-heading">
        <div className="rssand-header-row">
          <div>
            <h2 id="x-radar-heading" className="section-heading">
              2. Mode automàtic · Radar de comptes polítics d&apos;Andorra a X
            </h2>
            <p className="section-desc">
              Monitoritza periòdicament els comptes oficials, ministres, Consell General i partits
              andorrans. Només destaca les piulades amb xifres, promeses, normes o acusacions
              contrastables.
            </p>
          </div>

          <button
            type="button"
            className="btn-secondary"
            disabled={scanning}
            onClick={() => void handleScanNow()}
          >
            {scanning ? (
              <>
                <Loader2 size={14} className="spin" aria-hidden="true" />
                Escanejant X...
              </>
            ) : (
              <>
                <RefreshCw size={14} aria-hidden="true" />
                Escanejar comptes ara
              </>
            )}
          </button>
        </div>

        {scanSummary && (
          <div
            className={
              scanSummary.status === "error" ? "error-banner" : "rssand-ingest-banner"
            }
            role="status"
          >
            <CheckCircle2 size={16} aria-hidden="true" />
            <span>{scanSummary.message}</span>
          </div>
        )}

        {/* Watchlist accounts */}
        {status && (
          <div className="x-watchlist-box">
            <div className="x-watchlist-header">
              <p className="examples-label" style={{ margin: 0 }}>
                Comptes monitoritzats ({status.enabled_accounts}/{status.total_accounts}) · Filtra per
                compte
              </p>
              {status.last_scan_at && (
                <span className="rssand-date">
                  Últim escaneig: {status.last_scan_at.slice(0, 16).replace("T", " ")} UTC
                </span>
              )}
            </div>

            <div className="chip-row" role="group" aria-label="Filtrar per compte d'X monitoritzat">
              <button
                type="button"
                className={`chip-btn ${selectedHandle === "" ? "chip-btn--active" : ""}`}
                aria-pressed={selectedHandle === ""}
                onClick={() => setSelectedHandle("")}
              >
                Tots els comptes
              </button>
              {status.accounts.map((acc) => (
                <button
                  key={acc.handle}
                  type="button"
                  className={`chip-btn x-account-chip ${
                    selectedHandle.toLowerCase() === acc.handle.toLowerCase()
                      ? "chip-btn--active"
                      : ""
                  }`}
                  aria-pressed={selectedHandle.toLowerCase() === acc.handle.toLowerCase()}
                  onClick={() =>
                    setSelectedHandle((prev) =>
                      prev.toLowerCase() === acc.handle.toLowerCase() ? "" : acc.handle
                    )
                  }
                  title={`${acc.display_name}${acc.role ? ` — ${acc.role}` : ""}`}
                >
                  @{acc.handle}
                </button>
              ))}
            </div>

            <details className="accordion-item" style={{ marginBlockStart: "0.85rem" }}>
              <summary>
                <Plus size={14} aria-hidden="true" /> Afegir un nou compte polític o institucional al
                Radar d&apos;X
              </summary>
              <div className="accordion-body">
                <form className="form-grid" onSubmit={(e) => void handleAddAccount(e)}>
                  <div className="form-row-2">
                    <input
                      type="text"
                      className="input"
                      aria-label="Nom d'usuari d'X"
                      placeholder="@usuari (ex. @CerniEscale)"
                      value={newHandle}
                      onChange={(e) => setNewHandle(e.target.value)}
                      required
                    />
                    <input
                      type="text"
                      className="input"
                      aria-label="Nom visible"
                      placeholder="Nom complet o partit"
                      value={newDisplayName}
                      onChange={(e) => setNewDisplayName(e.target.value)}
                    />
                  </div>
                  <div className="form-row-2">
                    <input
                      type="text"
                      className="input"
                      aria-label="Càrrec o rol"
                      placeholder="Càrrec (ex. Conseller General / Ministre)"
                      value={newRole}
                      onChange={(e) => setNewRole(e.target.value)}
                    />
                    <select
                      className="select"
                      aria-label="Categoria del compte"
                      value={newCategory}
                      onChange={(e) =>
                        setNewCategory(e.target.value as XAccountConfig["category"])
                      }
                    >
                      <option value="institucio">Institució oficial</option>
                      <option value="govern">Govern / Ministre</option>
                      <option value="parlament">Consell General / Conseller</option>
                      <option value="partit">Partit / Grup parlamentari</option>
                      <option value="altre">Altre actor públic</option>
                    </select>
                  </div>
                  <div className="actions-row">
                    {accountMessage ? (
                      <span className="rssand-date" role="status">
                        {accountMessage}
                      </span>
                    ) : (
                      <span />
                    )}
                    <button type="submit" className="btn-secondary" disabled={addingAccount}>
                      {addingAccount ? "Afegint..." : "Afegir compte al radar"}
                    </button>
                  </div>
                </form>
              </div>
            </details>
          </div>
        )}

        {/* Feed filters */}
        <div className="rssand-toolbar" style={{ marginBlockStart: "1rem" }}>
          <div className="chip-row" role="group" aria-label="Filtrar piulades del Radar">
            <button
              type="button"
              className={`chip-btn ${feedKind === "controversial" ? "chip-btn--active" : ""}`}
              aria-pressed={feedKind === "controversial"}
              onClick={() => setFeedKind("controversial")}
            >
              <Flame size={13} aria-hidden="true" />
              Declaracions controvertides {postsResp ? `(${postsResp.controversial_count})` : ""}
            </button>
            <button
              type="button"
              className={`chip-btn ${feedKind === "all" ? "chip-btn--active" : ""}`}
              aria-pressed={feedKind === "all"}
              onClick={() => setFeedKind("all")}
            >
              Totes les piulades {postsResp ? `(${postsResp.all_count})` : ""}
            </button>
          </div>

          <form
            className="rssand-search-form"
            onSubmit={(e) => {
              e.preventDefault();
              void loadRadar();
            }}
          >
            <input
              type="search"
              className="input"
              aria-label="Cercar piulades per text o actor"
              placeholder="Filtrar piulades (ex. IGI, lloguer, pressupost, UE)..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
            <button
              type="button"
              className="btn-secondary"
              disabled={loadingFeed}
              onClick={() => void loadRadar()}
            >
              <RefreshCw size={14} className={loadingFeed ? "spin" : ""} aria-hidden="true" />
              Actualitzar
            </button>
          </form>
        </div>

        {feedError && (
          <div role="alert" className="error-banner">
            {feedError}
          </div>
        )}

        {postsResp && (
          <div className="rssand-news-list">
            {postsResp.items.length === 0 ? (
              <div className="card card-pad" style={{ color: "var(--ink-muted)" }}>
                Encara no hi ha piulades capturades amb aquest filtre. Enganxa una URL o un text al{" "}
                <strong>Mode manual</strong> superior per auditar-la i afegir-la al Radar, o
                configura <code>X_BEARER_TOKEN</code> / <code>X_RSS_BRIDGE_URL</code> per activar la
                captura automàtica cada {status?.interval_minutes || 30} minuts.
              </div>
            ) : (
              postsResp.items.map((post) => {
                const isVerifying = verifyingPostId === post.post_id;
                const report = reportsByPostId[post.post_id];
                const verifyErr = errorsByPostId[post.post_id];
                const dateLabel = post.published_at ? post.published_at.slice(0, 10) : "";

                return (
                  <article key={post.post_id} className="card card-pad rssand-card">
                    <div className="rssand-card-meta">
                      <div className="chip-row">
                        <span className="x-badge">
                          <AtSign size={12} aria-hidden="true" />
                          X / Piulada
                        </span>
                        {post.is_political_claim && (
                          <span className="rssand-controversy-pill">
                            <Flame size={12} aria-hidden="true" />
                            Declaració política · {post.controversy_score}/100
                          </span>
                        )}
                        <span className="rssand-actor-chip">
                          <Users size={11} aria-hidden="true" />
                          {post.author_name}
                          {post.author_handle ? ` (@${post.author_handle})` : ""}
                        </span>
                        {post.author_role && <span className="rssand-tag">{post.author_role}</span>}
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

                    {post.thread_context && (
                      <p className="rssand-card-snippet">
                        <strong>Context del fil:</strong> {post.thread_context}
                      </p>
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
                        onClick={() => void handleVerifyRadarPost(post)}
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
                          onClick={() => handleEditPostInVerifier(post)}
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
              })
            )}
          </div>
        )}
      </section>
    </div>
  );
}
