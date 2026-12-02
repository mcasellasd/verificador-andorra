"use client";

import { useEffect, useState } from "react";
import { Loader2, Send } from "lucide-react";
import { verifyStatement } from "@/lib/api";
import type { CollectionKey, VerificationReport } from "@/types/verification";
import { VerificationCard } from "./VerificationCard";

export interface StatementDraft {
  statement: string;
  speaker: string;
  context: string;
  nonce: number;
}

interface StatementPanelProps {
  draft?: StatementDraft | null;
}

const COLLECTIONS: { key: CollectionKey; label: string }[] = [
  { key: "bopa_lleis", label: "BOPA i Lleis" },
  { key: "estadistica_gov", label: "Estadística i Pressupost" },
  { key: "consell_general", label: "Consell General" },
  { key: "justicia_tc_tsj", label: "Jurisprudència TC/TSJ" },
];

const EXAMPLE_STATEMENTS = [
  {
    label: "Lloguers i ús propi (BOPA + Estadística)",
    statement:
      "El preu mitjà del lloguer a Andorra s'ha doblat des del 2020 i la llei prohibeix recuperar el pis per ús propi del propietari.",
    speaker: "Debat d'habitatge",
    context: "Sessió ordinària del Consell General",
  },
  {
    label: "Competències dels Comuns (Llei qualificada + TC)",
    statement:
      "Els Comuns tenen competència pròpia en ordenació urbanística parroquial mitjançant el POUP, però no poden modificar el règim general dels contractes civils d'arrendament.",
    speaker: "Declaració institucional",
    context: "Comissió d'Economia i Urbanisme",
  },
  {
    label: "Hemeroteca de votació (Consell General)",
    statement:
      "El Partit Socialdemòcrata va votar en contra de la pròrroga dels lloguers a la llei d'habitatge del 2025.",
    speaker: "Tertúlia política",
    context: "Roda de premsa post-ple",
  },
  {
    label: "Alerta terminològica (IVA vs. IGI / BOE vs. BOPA)",
    statement:
      "L'Ajuntament hauria de publicar al BOE una rebaixa de l'IVA general, que a Andorra és del 4,5%.",
    speaker: "Titular de xarxes socials",
    context: "Debat fiscal",
  },
];

export function StatementPanel({ draft }: StatementPanelProps) {
  const [statement, setStatement] = useState("");
  const [speaker, setSpeaker] = useState("");
  const [context, setContext] = useState("");
  const [selectedCollections, setSelectedCollections] = useState<CollectionKey[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<VerificationReport | null>(null);

  useEffect(() => {
    if (!draft) return;
    setStatement(draft.statement);
    setSpeaker(draft.speaker);
    setContext(draft.context);
    setReport(null);
    setError(null);
  }, [draft]);

  const toggleCollection = (key: CollectionKey) => {
    setSelectedCollections((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (statement.trim().length < 8) return;
    setLoading(true);
    setError(null);
    try {
      const data = await verifyStatement({
        statement: statement.trim(),
        speaker: speaker.trim() || undefined,
        context: context.trim() || undefined,
        collections: selectedCollections.length > 0 ? selectedCollections : undefined,
      });
      setReport(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error inesperat verificant la declaració.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <header className="page-intro">
        <p className="eyebrow">Verificació factual · Fonts oficials</p>
        <h1 id="stmt-heading" className="page-title">
          Comprova una declaració o notícia
        </h1>
        <p className="page-lead">
          Enganxa una afirmació política, institucional o mediàtica. El motor recuperarà els
          fragments literals del corpus Qdrant d&apos;Andorra, executarà el contrast adversari
          (Defensa vs. Auditor) i generarà un veredicte traçable amb explicació en Dret Planer.
        </p>
      </header>
      <section className="card card-pad" aria-labelledby="stmt-heading">
        <form onSubmit={handleSubmit} className="form-grid">
          <div>
            <label htmlFor="statement-input" className="field-label">
              Declaració a contrastar *
            </label>
            <textarea
              id="statement-input"
              className="textarea"
              required
              minLength={8}
              value={statement}
              onChange={(e) => setStatement(e.target.value)}
              placeholder="Ex.: «El Pressupost General del 2024 va tancar amb dèficit» o «Els Comuns no tenen competència en urbanisme»..."
            />
          </div>

          <div className="form-row-2">
            <div>
              <label htmlFor="speaker-input" className="field-label">
                Orador / càrrec (opcional)
              </label>
              <input
                id="speaker-input"
                type="text"
                className="input"
                value={speaker}
                onChange={(e) => setSpeaker(e.target.value)}
                placeholder="Ex.: Conseller general / Ministra d'Habitatge"
              />
            </div>
            <div>
              <label htmlFor="context-input" className="field-label">
                Context (opcional)
              </label>
              <input
                id="context-input"
                type="text"
                className="input"
                value={context}
                onChange={(e) => setContext(e.target.value)}
                placeholder="Ex.: Debat d'Orientació Política / Roda de premsa"
              />
            </div>
          </div>

          <div>
            <span className="field-label">
              Filtrar col·leccions oficials (deixa sense marcar per selecció automàtica de Capa B)
            </span>
            <div className="chip-row" role="group" aria-label="Col·leccions Qdrant">
              {COLLECTIONS.map((col) => {
                const active = selectedCollections.includes(col.key);
                return (
                  <button
                    key={col.key}
                    type="button"
                    aria-pressed={active}
                    className={`chip-btn ${active ? "chip-btn--active" : ""}`}
                    onClick={() => toggleCollection(col.key)}
                  >
                    {col.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="actions-row">
            <button type="submit" className="btn-primary" disabled={loading || statement.trim().length < 8}>
              {loading ? (
                <>
                  <Loader2 size={16} className="spin" aria-hidden="true" />
                  Executant contrast adversari...
                </>
              ) : (
                <>
                  <Send size={15} aria-hidden="true" />
                  Verificar contra fonts oficials
                </>
              )}
            </button>
            <span style={{ fontSize: "0.8rem", color: "var(--ink-muted)" }}>
              Cap font externa · 100% ancorat al corpus oficial indexat
            </span>
          </div>
        </form>

        <div className="examples-strip">
          <p className="examples-label">Exemples ràpids de prova (Andorra)</p>
          <div className="chip-row">
            {EXAMPLE_STATEMENTS.map((ex) => (
              <button
                key={ex.label}
                type="button"
                className="chip-btn"
                onClick={() => {
                  setStatement(ex.statement);
                  setSpeaker(ex.speaker);
                  setContext(ex.context);
                }}
              >
                {ex.label}
              </button>
            ))}
          </div>
        </div>
      </section>

      {error && (
        <div role="alert" className="error-banner">
          {error}
        </div>
      )}

      {report && (
        <div className="results-stack">
          {report.results.map((res) => (
            <VerificationCard key={res.claim.claim_id} result={res} />
          ))}
        </div>
      )}
    </div>
  );
}
