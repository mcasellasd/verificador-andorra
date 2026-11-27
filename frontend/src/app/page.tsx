"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CheckSquare, Database, Flame, Landmark } from "lucide-react";
import { fetchHealth } from "@/lib/api";
import type { HealthResponse } from "@/types/verification";
import { Header } from "@/components/Header";
import { StatementPanel, type StatementDraft } from "@/components/StatementPanel";
import { SessionPanel } from "@/components/SessionPanel";
import { CorpusInspectorPanel } from "@/components/CorpusInspectorPanel";
import { NewsPanel } from "@/components/NewsPanel";

type ActiveTab = "statement" | "news" | "session" | "corpus";

const TABS: { id: ActiveTab; label: string }[] = [
  { id: "statement", label: "Verificar declaració" },
  { id: "news", label: "Radar polític (RSSAnd)" },
  { id: "session", label: "Sessió Consell General" },
  { id: "corpus", label: "Corpus oficial i Qdrant" },
];

export default function HomePage() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("statement");
  const [statementDraft, setStatementDraft] = useState<StatementDraft | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const tabRefs = useRef<Record<ActiveTab, HTMLButtonElement | null>>({
    statement: null,
    news: null,
    session: null,
    corpus: null,
  });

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
    tabRefs.current[next]?.scrollIntoView({
      block: "nearest",
      inline: "nearest",
    });
  };

  const handleTabKeyDown = (e: React.KeyboardEvent, idx: number) => {
    let targetIdx: number | null = null;
    if (e.key === "ArrowRight") targetIdx = (idx + 1) % TABS.length;
    else if (e.key === "ArrowLeft") targetIdx = (idx - 1 + TABS.length) % TABS.length;
    else if (e.key === "Home") targetIdx = 0;
    else if (e.key === "End") targetIdx = TABS.length - 1;

    if (targetIdx !== null) {
      e.preventDefault();
      const nextTab = TABS[targetIdx].id;
      selectTab(nextTab);
      tabRefs.current[nextTab]?.focus();
    }
  };

  return (
    <>
      <Header health={health} healthError={healthError} />

      <main className="container main-content">
        <div className="tabs-shell">
          <div role="tablist" aria-label="Modes del Verificador Institucional" className="tablist">
            {TABS.map((tab, idx) => {
              const selected = activeTab === tab.id;
              const Icon =
                tab.id === "statement"
                  ? CheckSquare
                  : tab.id === "news"
                    ? Flame
                    : tab.id === "session"
                      ? Landmark
                      : Database;
              return (
                <button
                  key={tab.id}
                  ref={(el) => {
                    tabRefs.current[tab.id] = el;
                  }}
                  type="button"
                  role="tab"
                  id={`tab-${tab.id}`}
                  aria-selected={selected}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => selectTab(tab.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                >
                  <Icon size={16} aria-hidden="true" />
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>

          <div
            role="tabpanel"
            aria-labelledby="tab-statement"
            hidden={activeTab !== "statement"}
          >
            <div className="tabpanel-inner">
              <StatementPanel draft={statementDraft} />
            </div>
          </div>

          <div
            role="tabpanel"
            aria-labelledby="tab-news"
            hidden={activeTab !== "news"}
          >
            <div className="tabpanel-inner">
              <NewsPanel
                onCorpusUpdated={refreshHealth}
                onEditInVerifier={(draft) => {
                  setStatementDraft({ ...draft, nonce: Date.now() });
                  selectTab("statement");
                }}
              />
            </div>
          </div>

          <div
            role="tabpanel"
            aria-labelledby="tab-session"
            hidden={activeTab !== "session"}
          >
            <div className="tabpanel-inner">
              <SessionPanel />
            </div>
          </div>

          <div
            role="tabpanel"
            aria-labelledby="tab-corpus"
            hidden={activeTab !== "corpus"}
          >
            <div className="tabpanel-inner">
              <CorpusInspectorPanel />
            </div>
          </div>
        </div>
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
