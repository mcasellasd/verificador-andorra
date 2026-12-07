"use client";

import { useCallback, useEffect, useState } from "react";
import { fetchHealth } from "@/lib/api";
import type { HealthResponse } from "@/types/verification";
import { Header, type ActiveTab } from "@/components/Header";
import { StatementPanel, type StatementDraft } from "@/components/StatementPanel";
import { SessionPanel } from "@/components/SessionPanel";
import { CorpusInspectorPanel } from "@/components/CorpusInspectorPanel";
import { NewsPanel } from "@/components/NewsPanel";
import { MethodologyPanel } from "@/components/MethodologyPanel";
import { XPanel } from "@/components/XPanel";

export default function HomePage() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("news");
  const [statementDraft, setStatementDraft] = useState<StatementDraft | null>(null);
  const [xRefreshToken, setXRefreshToken] = useState(0);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const refreshHealth = useCallback(() => {
    fetchHealth()
      .then((data) => {
        setHealth(data);
        setHealthError(null);
      })
      .catch((err) => setHealthError(err instanceof Error ? err.message : "Error de connexió"));
  }, []);

  useEffect(() => {
    refreshHealth();
  }, [refreshHealth]);

  const selectTab = (next: ActiveTab) => {
    setActiveTab(next);
  };

  return (
    <>
      <Header
        activeTab={activeTab}
        onSelectTab={selectTab}
        health={health}
        healthError={healthError}
      />

      <main className="container main-content">
        <section className="page-panel" aria-label="Verificacions" hidden={activeTab !== "news"}>
          <NewsPanel
            xRefreshToken={xRefreshToken}
            onCorpusUpdated={refreshHealth}
            onOpenXTab={() => selectTab("x")}
            onEditInVerifier={(draft) => {
              setStatementDraft({ ...draft, nonce: Date.now() });
              selectTab("statement");
            }}
          />
        </section>
        <section className="page-panel" aria-label="X / Piulades" hidden={activeTab !== "x"}>
          <XPanel
            onPostsUpdated={() => setXRefreshToken((n) => n + 1)}
            onEditInVerifier={(draft) => {
              setStatementDraft({ ...draft, nonce: Date.now() });
              selectTab("statement");
            }}
          />
        </section>
        <section
          className="page-panel"
          aria-label="Comprovar declaració"
          hidden={activeTab !== "statement"}
        >
          <StatementPanel draft={statementDraft} />
        </section>
        <section
          className="page-panel"
          aria-label="Consell General"
          hidden={activeTab !== "session"}
        >
          <SessionPanel />
        </section>
        <section
          className="page-panel"
          aria-label="Metodologia i fonts"
          hidden={activeTab !== "methodology"}
        >
          <MethodologyPanel />
        </section>
        <section
          className="page-panel"
          aria-label="Corpus oficial"
          hidden={activeTab !== "corpus"}
        >
          <CorpusInspectorPanel />
        </section>
      </main>

      <footer className="site-footer">
        <div className="container">
          Verificador de fets i rigor institucional d&apos;Andorra · Arquitectat sobre Qdrant,
          RAG adversari (Defensa · Auditor · Àrbitre) i Dret Planer. Zero opinions: 100% traçabilitat
          documental.
        </div>
      </footer>
    </>
  );
}
