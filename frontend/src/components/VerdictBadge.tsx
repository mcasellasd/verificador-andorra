"use client";

import {
  CheckCircle2,
  AlertTriangle,
  AlertCircle,
  XCircle,
  HelpCircle,
} from "lucide-react";
import type { VerdictLabel } from "@/types/verification";

interface VerdictBadgeProps {
  verdict: VerdictLabel;
  labelCa: string;
  confidence?: number;
}

export function VerdictBadge({ verdict, labelCa, confidence }: VerdictBadgeProps) {
  const Icon = {
    CERT: CheckCircle2,
    CERT_FORA_DE_CONTEXT: AlertTriangle,
    IMPRECIS: AlertCircle,
    FALS: XCircle,
    NO_VERIFICABLE: HelpCircle,
  }[verdict];

  return (
    <span className={`verdict-badge verdict-badge--${verdict}`}>
      <Icon size={15} aria-hidden="true" />
      <span>{labelCa}</span>
      {typeof confidence === "number" && (
        <span style={{ opacity: 0.8, fontWeight: 500 }}>
          · {Math.round(confidence * 100)}%
        </span>
      )}
    </span>
  );
}
