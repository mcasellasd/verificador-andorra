"use client";

import { useState } from "react";
import { FileSearch, Loader2, Sparkles } from "lucide-react";
import { verifySession } from "@/lib/api";
import type { VerdictLabel, VerificationReport } from "@/types/verification";
import { VerificationCard } from "./VerificationCard";
import { VerdictBadge } from "./VerdictBadge";

const SAMPLE_TRANSCRIPT = `Conseller d'Habitatge: El preu mitjà del lloguer a Andorra s'ha doblat des del 2020 i la llei prohibeix recuperar el pis per ús propi.
Portaveu de Finances: El Pressupost General del Govern de l'exercici 2024 va tancar amb dèficit públic.
Consellera Parroquial: Els Comuns tenen competència pròpia en ordenació urbanística parroquial mitjançant el POUP.
Portaveu Fiscal: El tipus general de l'Impost General Indirecte (IGI) a Andorra és del 4,5%.
Portaveu d'Immigració: Les renovacions d'autoritzacions d'immigració compten dins la quota general anual de nous permisos.`;

const VERDICT_META: Record<VerdictLabel, string> = {
  CERT: "Cert",
  CERT_FORA_DE_CONTEXT: "Cert fora de context",
  IMPRECIS: "Imprecís",
  FALS: "Fals",
  NO_VERIFICABLE: "No verificable",
};

export function SessionPanel() {
  const [sessionTitle, setSessionTitle] = useState("Debat d'Orientació Política · Consell General");
  const [sessionDate, setSessionDate] = useState("2026-10-15");
  const [transcript, setTranscript] = useState("");
  const [maxClaims, setMaxClaims] = useState(5);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<VerificationReport | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (transcript.trim().length < 20) return;
    setLoading(true);
    setError(null);
    try {
      const data = await verifySession({
        session_title: sessionTitle.trim() || "Sessió del Consell General",
        session_date: sessionDate || undefined,
        transcript: transcript.trim(),
        max_claims: maxClaims,
      });
      setReport(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error analitzant la sessió.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <header className="page-intro">
        <p className="eyebrow">Verificació parlamentària · Anàlisi de sessions</p>
        <h1 id="session-heading" className="page-title">
          Verificacions del Consell General
        </h1>
        <p className="page-lead">
          Enganxa la transcripció d&apos;un ple, un debat d&apos;orientació política o una roda de
          premsa. La Capa B extreu automàticament les afirmacions verificables, les classifica per
          font primària i genera una fitxa completa per sessió.
        </p>
      </header>
      <section className="card card-pad" aria-labelledby="session-heading">
        <form onSubmit={handleSubmit} className="form-grid">
          <div className="form-row-2">
            <div>
              <label htmlFor="session-title" className="field-label">
                Títol de la sessió o debat
              </label>
              <input
                id="session-title"
                type="text"
                className="input"
                value={sessionTitle}
                onChange={(e) => setSessionTitle(e.target.value)}
              />
            </div>
            <div className="form-row-2">
              <div>
                <label htmlFor="session-date" className="field-label">
                  Data de la sessió
                </label>
                <input
                  id="session-date"
                  type="date"
                  className="input"
                  value={sessionDate}
                  onChange={(e) => setSessionDate(e.target.value)}
                />
              </div>
              <div>
                <label htmlFor="max-claims" className="field-label">
                  Màxim d&apos;afirmacions
                </label>
                <select
                  id="max-claims"
                  className="select"
                  value={maxClaims}
                  onChange={(e) => setMaxClaims(Number(e.target.value))}
                >
                  {[3, 5, 8, 10].map((n) => (
                    <option key={n} value={n}>
                      Fins a {n} afirmacions
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>

          <div>
            <label htmlFor="transcript-input" className="field-label">
              Transcripció de la sessió (format recomanat: «Orador: intervenció») *
            </label>
            <textarea
              id="transcript-input"
              className="textarea textarea--transcript"
              required
              minLength={20}
              value={transcript}
              onChange={(e) => setTranscript(e.target.value)}
              placeholder="Enganxa aquí el diari de sessions o la transcripció d'àudio..."
            />
          </div>

          <div className="actions-row">
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.6rem" }}>
              <button
                type="submit"
                className="btn-primary"
                disabled={loading || transcript.trim().length < 20}
              >
                {loading ? (
                  <>
                    <Loader2 size={16} aria-hidden="true" />
                    Analitzant sessió...
                  </>
                ) : (
                  <>
                    <FileSearch size={15} aria-hidden="true" />
                    Generar fitxa de sessió
                  </>
                )}
              </button>

              <button
                type="button"
                className="btn-secondary"
                onClick={() => setTranscript(SAMPLE_TRANSCRIPT)}
              >
                <Sparkles size={14} aria-hidden="true" />
                Carregar debat d&apos;exemple (5 afirmacions)
              </button>
            </div>
          </div>
        </form>
      </section>

      {error && (
        <div role="alert" className="error-banner">
          {error}
        </div>
      )}

      {report && (
        <>
          <section className="card session-summary" aria-label="Resum quantitatiu de la sessió">
            <div>
              <p className="pane-kicker" style={{ marginBlockEnd: "0.2rem" }}>
                Fitxa publicada · {report.session_date || "Sessió actual"}
              </p>
              <strong style={{ fontSize: "1.05rem" }}>
                {report.session_title} ({report.total_claims} afirmacions verificades)
              </strong>
            </div>

            <div className="summary-counts">
              {(Object.keys(VERDICT_META) as VerdictLabel[]).map((key) => {
                const count = report.verdict_counts[key] || 0;
                if (count === 0) return null;
                return (
                  <VerdictBadge
                    key={key}
                    verdict={key}
                    labelCa={`${VERDICT_META[key]}: ${count}`}
                  />
                );
              })}
            </div>
          </section>

          <div className="results-stack">
            {report.results.map((res) => (
              <VerificationCard key={res.claim.claim_id} result={res} />
            ))}
          </div>
        </>
      )}
    </div>
  );
}
