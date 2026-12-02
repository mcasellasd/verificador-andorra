import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  FileCheck2,
  Landmark,
  Link2,
  Scale,
  XCircle,
} from "lucide-react";

const SOURCES = [
  {
    title: "BOPA",
    subtitle: "Butlletí Oficial del Principat d'Andorra",
    description:
      "Lleis qualificades, decrets legislatius, reglaments, pressupostos generals i textos consolidats vigents.",
    Icon: Scale,
  },
  {
    title: "Consell General",
    subtitle: "Diaris de Sessions",
    description:
      "Transcripcions literals de les sessions plenàries, preguntes orals al Govern i debats en comissió.",
    Icon: Landmark,
  },
  {
    title: "Departament d'Estadística",
    subtitle: "Dades oficials d'Andorra",
    description:
      "Sèries oficials de comptes nacionals, IPC, mercat immobiliari, ocupació, salaris i comerç exterior.",
    Icon: FileCheck2,
  },
  {
    title: "Jurisprudència",
    subtitle: "Tribunal Constitucional i TSJ",
    description:
      "Sentències, autes i resolucions públiques en matèria constitucional, administrativa, civil i penal.",
    Icon: BookOpen,
  },
];

const STEPS = [
  "Selecció d'afirmacions factuals comprovables (xifres, fets o cites normatives), excloent opinions subjectives.",
  "Cerca i contrast directe amb documents oficials primaris publicats per institucions andorranes.",
  "Assignació del veredicte i redacció de l'explicació amb cites literals i referències verificables.",
  "Publicació oberta amb enllaços directes als documents perquè qualsevol ciutadà pugui comprovar-ho.",
];

export function MethodologyPanel() {
  return (
    <article className="methodology-page">
      <header className="page-intro">
        <p className="eyebrow">Criteris editorials · Transparència</p>
        <h1 className="page-title">Metodologia i fonts oficials</h1>
        <p className="page-lead">
          Cada verificació publicada s&apos;ancora exclusivament en documents públics oficials
          d&apos;Andorra i segueix un criteri transparent de classificació.
        </p>
      </header>

      <section className="editorial-section" aria-labelledby="classification-title">
        <div className="section-title-row">
          <span className="section-index">01</span>
          <div>
            <p className="eyebrow">Veredicte</p>
            <h2 id="classification-title" className="editorial-heading">
              Com classifiquem les declaracions
            </h2>
          </div>
        </div>
        <div className="classification-grid">
          <article className="classification-card classification-card--verified">
            <CheckCircle2 size={20} aria-hidden="true" />
            <h3>Verificada</h3>
            <p>
              L&apos;afirmació o xifra coincideix amb els textos legals, les sèries estadístiques o
              les resolucions oficials vigents sense omissions rellevants.
            </p>
          </article>
          <article className="classification-card classification-card--context">
            <AlertTriangle size={20} aria-hidden="true" />
            <h3>Context necessari</h3>
            <p>
              La dada té una base real als registres públics, però omet períodes transitoris,
              excepcions normatives o dades comparatives indispensables.
            </p>
          </article>
          <article className="classification-card classification-card--false">
            <XCircle size={20} aria-hidden="true" />
            <h3>Falsa o enganyosa</h3>
            <p>
              L&apos;afirmació contradiu directament la normativa publicada al BOPA, les xifres
              oficials d&apos;Estadística o les resolucions del TC i TSJ.
            </p>
          </article>
        </div>
        <p className="methodology-note">
          També podem classificar una afirmació com a imprecisa o no verificable quan les fonts
          disponibles no permeten confirmar-la amb prou precisió.
        </p>
      </section>

      <section
        className="editorial-section"
        id="fonts-oficials"
        aria-labelledby="sources-title"
      >
        <div className="section-title-row">
          <span className="section-index">02</span>
          <div>
            <p className="eyebrow">Documentació primària</p>
            <h2 id="sources-title" className="editorial-heading">
              Fonts primàries de contrast
            </h2>
          </div>
        </div>
        <div className="sources-grid">
          {SOURCES.map(({ title, subtitle, description, Icon }) => (
            <article key={title} className="source-card">
              <span className="source-icon" aria-hidden="true">
                <Icon size={19} />
              </span>
              <div>
                <p className="eyebrow">{subtitle}</p>
                <h3>{title}</h3>
                <p>{description}</p>
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="editorial-section" aria-labelledby="process-title">
        <div className="section-title-row">
          <span className="section-index">03</span>
          <div>
            <p className="eyebrow">De la declaració a la verificació</p>
            <h2 id="process-title" className="editorial-heading">
              Procés de verificació en 4 passos
            </h2>
          </div>
        </div>
        <ol className="process-list">
          {STEPS.map((step, index) => (
            <li key={step}>
              <span className="process-number">{String(index + 1).padStart(2, "0")}</span>
              <p>{step}</p>
              {index < STEPS.length - 1 && <span className="process-arrow" aria-hidden="true">→</span>}
            </li>
          ))}
        </ol>
      </section>

      <section className="correction-panel" aria-labelledby="correction-title">
        <span className="correction-icon" aria-hidden="true">
          <Link2 size={20} />
        </span>
        <div>
          <p className="eyebrow">Compromís de rigor</p>
          <h2 id="correction-title" className="editorial-heading">
            Política de rectificació
          </h2>
          <p>
            Si detectes una errada documental o s&apos;ha publicat una resolució oficial posterior
            que modifica un veredicte, la revisió s&apos;ha de fonamentar en la referència concreta
            del BOPA o del Consell General.
          </p>
        </div>
      </section>
    </article>
  );
}
