"use client";

import { Scale, Database, Sparkles } from "lucide-react";
import type { HealthResponse } from "@/types/verification";

interface HeaderProps {
  health: HealthResponse | null;
  healthError: string | null;
}

export function Header({ health, healthError }: HeaderProps) {
  return (
    <header className="site-header">
      <div className="andorra-ribbon" aria-hidden="true" />
      <div className="container header-inner">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <Scale size={22} />
          </div>
          <div>
            <h1 className="brand-title">Verificador Institucional d&apos;Andorra</h1>
            <p className="brand-subtitle">
              Contrast factual ancorat al BOPA, Consell General, Estadística i Jurisprudència (TC/TSJ)
            </p>
          </div>
        </div>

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
                Qdrant ({health.qdrant_mode}): {health.total_documents.toLocaleString("ca-ES")} fragments ·{" "}
                {health.collections_ready}/4 col·leccions
                {health.embedding_provider ? ` · ${health.embedding_provider}` : ""}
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
    </header>
  );
}
