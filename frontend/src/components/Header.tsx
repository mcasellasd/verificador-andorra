"use client";

import {
  AtSign,
  BookOpen,
  CheckSquare,
  Database,
  Flame,
  Landmark,
  Scale,
  Sparkles,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { HealthResponse } from "@/types/verification";

export type ActiveTab = "news" | "x" | "statement" | "session" | "methodology" | "corpus";

interface HeaderProps {
  activeTab: ActiveTab;
  onSelectTab: (tab: ActiveTab) => void;
  health: HealthResponse | null;
  healthError: string | null;
}

const NAV_ITEMS: { id: ActiveTab; label: string; Icon: LucideIcon }[] = [
  { id: "news", label: "Verificacions", Icon: Flame },
  { id: "x", label: "X / Piulades", Icon: AtSign },
  { id: "statement", label: "Comprovar declaració", Icon: CheckSquare },
  { id: "session", label: "Consell General", Icon: Landmark },
  { id: "methodology", label: "Metodologia i fonts", Icon: BookOpen },
  { id: "corpus", label: "Corpus oficial", Icon: Database },
];

export function Header({ activeTab, onSelectTab, health, healthError }: HeaderProps) {
  return (
    <header className="site-header">
      <div className="container header-inner">
        <div className="header-topline">
          <button
            type="button"
            className="source-note"
            onClick={() => onSelectTab("methodology")}
          >
            Fonts oficials: BOPA · Consell · TC/TSJ
          </button>
          <div className="status-bar" aria-label="Estat del sistema">
            {health ? (
              <>
                <span
                  className={`status-pill ${
                    health.engine_mode === "openai" ? "status-pill--openai" : "status-pill--demo"
                  }`}
                  title="Motor d'agents adversaris actiu"
                >
                  <Sparkles size={13} aria-hidden="true" />
                  {health.engine_mode === "openai" ? "OpenAI GPT actiu" : "Mode Demo local"}
                </span>
                <span
                  className="status-pill"
                  title={`Mode Qdrant: ${health.qdrant_mode} · Embeddings: ${health.embedding_model || "hash"} (${health.vector_size || 384}d)`}
                >
                  <Database size={13} aria-hidden="true" />
                  Qdrant · {health.total_documents.toLocaleString("ca-ES")} fragments ·{" "}
                  {health.collections_ready}/4 col·leccions
                </span>
              </>
            ) : (
              <span className="status-pill">
                <span className="status-dot" aria-hidden="true" />
                {healthError ? "Backend no disponible" : "Connectant amb el backend..."}
              </span>
            )}
          </div>
        </div>

        <div className="header-main">
          <button
            type="button"
            className="brand"
            onClick={() => onSelectTab("news")}
            aria-label="Verificador Institucional d'Andorra, inici"
          >
            <span className="brand-mark" aria-hidden="true">
              <Scale size={23} />
            </span>
            <span className="brand-copy">
              <span className="brand-title">Verificador</span>
              <span className="brand-subtitle">Institucional d&apos;Andorra</span>
            </span>
          </button>

          <nav className="primary-nav" aria-label="Navegació principal">
            {NAV_ITEMS.map(({ id, label, Icon }) => (
              <button
                key={id}
                type="button"
                className="primary-nav-item"
                aria-current={activeTab === id ? "page" : undefined}
                onClick={() => onSelectTab(id)}
              >
                <Icon size={15} aria-hidden="true" />
                {label}
              </button>
            ))}
          </nav>
        </div>
      </div>
    </header>
  );
}
