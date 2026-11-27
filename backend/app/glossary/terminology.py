from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache

from app.config import load_glossary_config


def normalize_text(text: str) -> str:
    """Normalitza text en català (minúscules i sense diacrítics) per a matching robust."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", without_accents).strip()


# Mapa de termes externs freqüentment confosos pels LLM generalistes amb l'ordenament andorrà
FOREIGN_LEGAL_CONFUSIONS: dict[str, tuple[str, str]] = {
    "boe": ("BOPA", "A Andorra el diari oficial és el BOPA (Butlletí Oficial del Principat d'Andorra), no el BOE."),
    "dogc": ("BOPA", "A Andorra la publicació normativa oficial és el BOPA, no el DOGC."),
    "ley organica": (
        "Llei qualificada",
        "L'ordenament andorrà utilitza 'Llei qualificada' (Constitució d'Andorra), no 'Ley Orgánica'.",
    ),
    "llei organica": (
        "Llei qualificada",
        "A Andorra les lleis de majoria reforçada s'anomenen 'Lleis qualificades', no 'lleis orgàniques'.",
    ),
    "ajuntament": (
        "Comú",
        "L'administració local parroquial a Andorra és el Comú (7 parròquies), no l'Ajuntament.",
    ),
    "iva": (
        "IGI",
        "L'impost indirecte general a Andorra és l'IGI (Impost General Indirecte, tipus general 4,5%), no l'IVA.",
    ),
    "inss": (
        "CASS",
        "L'entitat gestora de seguretat social a Andorra és la CASS, no l'INSS.",
    ),
    "real decreto": (
        "Decret legislatiu / Decret",
        "A Andorra el Govern aprova Decrets i Decrets legislatius (per delegació del Consell General), no Reials Decrets.",
    ),
    "lau": (
        "Llei d'arrendaments de finques urbanes",
        "Els lloguers a Andorra es regeixen per la Llei d'arrendaments de finques urbanes i les lleis de pròrroga del Consell General, no la LAU espanyola.",
    ),
    "nie": (
        "Autorització d'immigració / NIA",
        "A Andorra el registre administratiu estranger es tramita via Servei d'Immigració (autorització de residència / NIA), no NIE.",
    ),
    "cif": (
        "NRT",
        "L'identificador tributari a Andorra és el NRT (Número de Registre Tributari), no el CIF.",
    ),
}


@dataclass(frozen=True)
class GlossaryEntry:
    term: str
    category: str
    definition: str
    synonyms: list[str] = field(default_factory=list)
    avoid_confusion_with: list[str] = field(default_factory=list)
    related_collections: list[str] = field(default_factory=list)


class AndorraGlossary:
    """Glossari jurídic i institucional d'Andorra per a expansió de consultes i reranking."""

    def __init__(self, entries: list[GlossaryEntry]) -> None:
        self.entries = entries

    def detect_terms(self, text: str) -> list[GlossaryEntry]:
        normalized = f" {normalize_text(text)} "
        matched: list[GlossaryEntry] = []
        for entry in self.entries:
            candidates = [entry.term, *entry.synonyms]
            for candidate in candidates:
                norm_candidate = normalize_text(candidate)
                if not norm_candidate:
                    continue
                pattern = rf"(?<![a-z0-9]){re.escape(norm_candidate)}(?![a-z0-9])"
                if re.search(pattern, normalized):
                    matched.append(entry)
                    break
        return matched

    def detect_foreign_confusions(self, text: str) -> list[str]:
        normalized = f" {normalize_text(text)} "
        warnings: list[str] = []
        for foreign_term, (_, explanation) in FOREIGN_LEGAL_CONFUSIONS.items():
            pattern = rf"(?<![a-z0-9]){re.escape(foreign_term)}(?![a-z0-9])"
            if re.search(pattern, normalized):
                warnings.append(explanation)
        return warnings

    def expand_query(self, query: str) -> str:
        """Afegeix sinònims institucionals andorrans per reforçar la recuperació semàntica."""
        matches = self.detect_terms(query)
        if not matches:
            return query
        extra_terms: list[str] = []
        norm_query = normalize_text(query)
        for entry in matches[:4]:
            for synonym in [entry.term, *entry.synonyms[:2]]:
                if normalize_text(synonym) not in norm_query:
                    extra_terms.append(synonym)
        if not extra_terms:
            return query
        return f"{query} ({', '.join(dict.fromkeys(extra_terms))})"

    def compute_glossary_boost(self, query: str, document_text: str, collection_key: str) -> float:
        """Calcula un ajust de reranking [0.0, 0.20] basat en coincidència terminològica andorrana."""
        query_matches = self.detect_terms(query)
        if not query_matches:
            return 0.0
        doc_norm = normalize_text(document_text)
        boost = 0.0
        for entry in query_matches:
            candidates = [entry.term, *entry.synonyms]
            if any(normalize_text(c) in doc_norm for c in candidates):
                boost += 0.06
            if collection_key in entry.related_collections:
                boost += 0.02
        return round(min(boost, 0.20), 4)

    def format_prompt_context(self, text: str) -> str:
        """Retorna un bloc concís del glossari rellevant per injectar als prompts d'OpenAI."""
        matches = self.detect_terms(text)
        warnings = self.detect_foreign_confusions(text)
        lines: list[str] = []
        if matches:
            lines.append("GLOSSARI INSTITUCIONAL D'ANDORRA DETECTAT:")
            for entry in matches:
                avoid = (
                    f" [NO confondre amb: {', '.join(entry.avoid_confusion_with)}]"
                    if entry.avoid_confusion_with
                    else ""
                )
                lines.append(f"- {entry.term}: {entry.definition}{avoid}")
        if warnings:
            lines.append("ALERTES DE TERMINOLOGIA EXTERNA:")
            for w in warnings:
                lines.append(f"- {w}")
        return "\n".join(lines)

    def to_dict_list(self) -> list[dict]:
        return [
            {
                "term": e.term,
                "category": e.category,
                "definition": e.definition,
                "synonyms": e.synonyms,
                "avoid_confusion_with": e.avoid_confusion_with,
                "related_collections": e.related_collections,
            }
            for e in self.entries
        ]


@lru_cache(maxsize=1)
def get_glossary() -> AndorraGlossary:
    raw = load_glossary_config()
    entries = [
        GlossaryEntry(
            term=item["term"],
            category=item.get("category", "general"),
            definition=item["definition"],
            synonyms=item.get("synonyms", []),
            avoid_confusion_with=item.get("avoid_confusion_with", []),
            related_collections=item.get("related_collections", []),
        )
        for item in raw.get("terms", [])
    ]
    return AndorraGlossary(entries)
