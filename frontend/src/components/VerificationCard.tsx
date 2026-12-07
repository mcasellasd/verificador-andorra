"use client";

import {
  BarChart3,
  BookOpen,
  Compass,
  ExternalLink,
  FileText,
  Landmark,
  Scale,
  SearchCheck,
  ShieldCheck,
} from "lucide-react";
import type { ClaimType, ClaimVerificationResult, CollectionKey } from "@/types/verification";
import { VerdictBadge } from "./VerdictBadge";
import { MarkdownDataTable } from "./MarkdownDataTable";

const CLAIM_TYPE_LABELS: Record<ClaimType, string> = {
  DADA_QUANTITATIVA: "Tipus 1 · Dada quantitativa",
  NORMATIVA_PROCEDIMENTAL: "Tipus 2 · Normativa / Procedimental",
  HEMEROTECA_PARLAMENTARIA: "Tipus 3 · Hemeroteca parlamentària",
  NO_VERIFICABLE_OPINIO: "Debat / Consulta oficial",
};

const COLLECTION_LABELS: Record<CollectionKey, string> = {
  bopa_lleis: "BOPA / Lleis",
  consell_general: "Consell General",
  estadistica_gov: "Estadística / Pressupost",
  justicia_tc_tsj: "Jurisprudència TC/TSJ",
};

interface VerificationCardProps {
  result: ClaimVerificationResult;
}

export function VerificationCard({ result }: VerificationCardProps) {
  const { claim, evidence, defense, audit, verdict, plain_language, official_context } = result;
  const isContextMode = result.analysis_mode === "official_context" && Boolean(official_context);
  const primaryTableEvidence = evidence.find((e) => e.table_markdown);
  const citations = isContextMode && official_context?.citations.length
    ? official_context.citations
    : verdict.citations;

  return (
    <article
      className={`card v-card ${isContextMode ? "v-card--context" : ""}`}
      aria-label={isContextMode ? `Context oficial ${claim.claim_id}` : `Verificació ${claim.claim_id}`}
    >
      <div className="v-card-header">
        {isContextMode ? (
          <span className="verdict-badge verdict-badge--CONTEXT_OFICIAL">
            <BookOpen size={15} aria-hidden="true" />
            <span>Context oficial</span>
          </span>
        ) : (
          <VerdictBadge
            verdict={verdict.verdict}
            labelCa={verdict.verdict_label_ca}
            confidence={verdict.confidence}
          />
        )}

        <div className="v-card-meta">
          <span className="type-tag">{claim.claim_id}</span>
          <span className="type-tag">
            {isContextMode ? "Què diuen les lleis i les dades" : CLAIM_TYPE_LABELS[claim.claim_type]}
          </span>
          {claim.speaker && (
            <span>
              Actor: <strong>{claim.speaker}</strong>
            </span>
          )}
        </div>
      </div>

      <div className="v-card-body">
        {isContextMode && official_context ? (
          <>
            <div className="context-header-block">
              <p className="pane-kicker">Fitxa de context documental oficial</p>
              <h3 className="context-topic-title">{official_context.topic_title}</h3>
              <p className="context-why">{official_context.why_context_mode}</p>
              <blockquote className="context-origin-quote">
                Tema / declaració analitzada: «{claim.statement}»
              </blockquote>
            </div>

            {(official_context.legal_framework.length > 0 ||
              official_context.official_data.length > 0 ||
              official_context.parliamentary_record.length > 0) && (
              <div className="context-dossier-grid">
                {official_context.legal_framework.length > 0 && (
                  <section className="context-bucket context-bucket--legal">
                    <p className="context-bucket-title">
                      <Scale size={14} aria-hidden="true" />
                      Marc legal vigent (BOPA / TC-TSJ)
                    </p>
                    <ul className="agent-list">
                      {official_context.legal_framework.map((item, idx) => (
                        <li key={idx}>{item}</li>
                      ))}
                    </ul>
                  </section>
                )}

                {official_context.official_data.length > 0 && (
                  <section className="context-bucket context-bucket--data">
                    <p className="context-bucket-title">
                      <BarChart3 size={14} aria-hidden="true" />
                      Xifres oficials (Estadística / Pressupost / CASS)
                    </p>
                    <ul className="agent-list">
                      {official_context.official_data.map((item, idx) => (
                        <li key={idx}>{item}</li>
                      ))}
                    </ul>
                  </section>
                )}

                {official_context.parliamentary_record.length > 0 && (
                  <section className="context-bucket context-bucket--parl">
                    <p className="context-bucket-title">
                      <Landmark size={14} aria-hidden="true" />
                      Hemeroteca del Consell General
                    </p>
                    <ul className="agent-list">
                      {official_context.parliamentary_record.map((item, idx) => (
                        <li key={idx}>{item}</li>
                      ))}
                    </ul>
                  </section>
                )}
              </div>
            )}

            {official_context.key_questions_to_watch.length > 0 && (
              <div className="context-watch-box">
                <p className="context-bucket-title" style={{ marginBlockEnd: "0.35rem" }}>
                  <Compass size={14} aria-hidden="true" />
                  Claus per seguir o contrastar aquest debat
                </p>
                <ul className="agent-list" style={{ marginTop: 0 }}>
                  {official_context.key_questions_to_watch.map((q, idx) => (
                    <li key={idx}>{q}</li>
                  ))}
                </ul>
              </div>
            )}
          </>
        ) : (
          <>
            {/* Contrast directe: declaració analitzada vs fragment literal oficial */}
            <div className="contrast-grid">
              <div className="contrast-pane">
                <p className="pane-kicker">Declaració analitzada</p>
                <blockquote className="claim-quote">«{claim.statement}»</blockquote>
                {claim.detected_glossary_terms.length > 0 && (
                  <div className="mono-tags" style={{ marginBlockStart: "0.75rem" }}>
                    {claim.detected_glossary_terms.map((term) => (
                      <span key={term} className="mono-tag">
                        {term}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div className="contrast-pane contrast-pane--official">
                <p className="pane-kicker">Fragment oficial literal de referència</p>
                <p className="official-quote">«{verdict.key_official_quote}»</p>
              </div>
            </div>

            {/* Justificació neutral de l'Àrbitre */}
            <div>
              <p className="pane-kicker">Dictamen de l&apos;Àrbitre (Capa C)</p>
              <p className="arbiter-justification">{verdict.justification}</p>
            </div>
          </>
        )}

        {/* Capa D: Dret Planer (3 línies) */}
        <section className="dret-planer-box" aria-label="Resum en llenguatge planer">
          <p className="dret-planer-kicker">
            <BookOpen size={14} aria-hidden="true" />
            En 3 línies · Llenguatge planer
          </p>
          <p className="dret-planer-headline">{plain_language.headline}</p>
          <ol className="dret-planer-list">
            {plain_language.three_line_summary.map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ol>
          <p className="dret-planer-foot">
            <strong>Clau ciutadana:</strong> {plain_language.what_citizens_should_know}
          </p>
        </section>

        {/* Taula estadística oficial si n'hi ha */}
        {primaryTableEvidence?.table_markdown && (
          <MarkdownDataTable
            markdown={primaryTableEvidence.table_markdown}
            caption={`${primaryTableEvidence.title} (${primaryTableEvidence.reference_code || primaryTableEvidence.date})`}
          />
        )}

        {/* Enllaços directes traçables al BOPA / Estadística / Consell General / TC */}
        {citations.length > 0 && (
          <div>
            <p className="pane-kicker">Fonts oficials citades (traçabilitat directa)</p>
            <div className="citations-list">
              {citations.map((cit) =>
                cit.source_url ? (
                  <a
                    key={`${cit.evidence_id}-${cit.label}`}
                    href={cit.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="citation-link"
                  >
                    <span>
                      [{cit.evidence_id}] {cit.label}
                    </span>
                    <ExternalLink size={13} aria-hidden="true" />
                  </a>
                ) : (
                  <span key={`${cit.evidence_id}-${cit.label}`} className="citation-link">
                    [{cit.evidence_id}] {cit.label}
                  </span>
                )
              )}
            </div>
          </div>
        )}

        {/* Acordions natius no exclusius (<details>/<summary>, sense headings dins summary) */}
        <div className="accordion-group">
          {!isContextMode && (
            <details className="accordion-item">
              <summary>
                Contrast adversari: Contextualitzador (Defensa) vs. Auditor (Fiscalia)
              </summary>
              <div className="accordion-body">
                <div className="adversarial-grid">
                  <div className="agent-box agent-box--defense">
                    <p
                      className="agent-title"
                      style={{
                        color: "#1d4ed8",
                        display: "flex",
                        alignItems: "center",
                        gap: "0.35rem",
                      }}
                    >
                      <ShieldCheck size={14} aria-hidden="true" />
                      Agent 1 · Contextualitzador (Defensa) · {Math.round(defense.confidence * 100)}%
                    </p>
                    <p style={{ margin: 0 }}>{defense.plausible_interpretation}</p>
                    {defense.nuances_and_context.length > 0 && (
                      <ul className="agent-list">
                        {defense.nuances_and_context.map((item, idx) => (
                          <li key={idx}>{item}</li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="agent-box agent-box--audit">
                    <p
                      className="agent-title"
                      style={{
                        color: "var(--crimson)",
                        display: "flex",
                        alignItems: "center",
                        gap: "0.35rem",
                      }}
                    >
                      <SearchCheck size={14} aria-hidden="true" />
                      Agent 2 · Auditor (Fiscalia) · {Math.round(audit.confidence * 100)}%
                    </p>
                    <p style={{ margin: 0 }}>{audit.legal_or_statistical_check}</p>
                    {audit.factual_discrepancies.length > 0 && (
                      <ul className="agent-list">
                        {audit.factual_discrepancies.map((item, idx) => (
                          <li key={idx}>{item}</li>
                        ))}
                      </ul>
                    )}
                    {audit.terminology_warnings.length > 0 && (
                      <div className="warning-pill">
                        <strong>Alerta terminològica (Andorra vs. exterior):</strong>{" "}
                        {audit.terminology_warnings.join(" ")}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </details>
          )}

          <details className="accordion-item">
            <summary>
              Fragments oficials recuperats del corpus Qdrant ({evidence.length})
            </summary>
            <div className="accordion-body">
              {evidence.length === 0 ? (
                <p style={{ color: "var(--ink-muted)" }}>
                  No s&apos;han recuperat fragments oficials per a aquesta consulta.
                </p>
              ) : (
                evidence.map((ev) => (
                  <div key={ev.evidence_id} className="evidence-item">
                    <div
                      style={{
                        display: "flex",
                        flexWrap: "wrap",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "0.4rem",
                        marginBlockEnd: "0.35rem",
                      }}
                    >
                      <span
                        style={{
                          fontWeight: 600,
                          display: "inline-flex",
                          alignItems: "center",
                          gap: "0.35rem",
                        }}
                      >
                        <FileText size={14} aria-hidden="true" />
                        [{ev.evidence_id}] {ev.title}
                      </span>
                      <span className="mono-tags">
                        <span className="mono-tag">{COLLECTION_LABELS[ev.collection]}</span>
                        {ev.reference_code && <span className="mono-tag">{ev.reference_code}</span>}
                        {ev.date && <span className="mono-tag">{ev.date}</span>}
                        <span className="mono-tag">rel: {Math.round(ev.relevance_score * 100)}%</span>
                      </span>
                    </div>
                    <p style={{ margin: "0 0 0.4rem", color: "var(--ink-secondary)" }}>
                      {ev.exact_quote}
                    </p>
                    {ev.source_url && (
                      <a
                        href={ev.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        style={{ fontSize: "0.82rem" }}
                      >
                        Obrir document oficial ↗
                      </a>
                    )}
                  </div>
                ))
              )}
            </div>
          </details>
        </div>
      </div>
    </article>
  );
}
