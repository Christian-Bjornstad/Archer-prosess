"""Allowed first searches. Settings contain method names, never variant values."""
from __future__ import annotations

from archer_processor.core.models import VariantRecord


PREFERENCES = {
    "ClinVar": {
        "transcript": "HGVSc fra TSV",
        "gene_cdna": "Gen og cDNA-endring",
        "protein": "Gen og enkel proteinendring",
        "allele": "Kromosom, posisjon og alleler (GRCh37)",
        "position": "Gen og posisjon (GRCh37)",
    },
    "Franklin": {
        "gene_cdna": "Gen og cDNA-endring",
        "transcript": "HGVSc med transkript",
        "genomic": "Posisjon og alleler (hg19)",
    },
    "OncoKB": {
        "gene": "Gen og protein eller cDNA",
        "genomic": "Genomisk HGVS (GRCh37)",
    },
    "COSMIC": {"cosv": "COSV-ID", "cosm": "COSM-ID"},
    "MTBP": {"genomic": "Genomisk HGVS (GRCh37)"},
}


def preference_key(database: str, variant: VariantRecord) -> str:
    dup = (
        "dup" in variant.hgvsc.casefold()
        or (not variant.hgvsc and "dup" in variant.hgvsp.casefold())
        or variant.variant_type.strip().casefold() in {"dup", "duplication"}
    )
    return database + (":dup" if dup else "")


def valid_preferences(values: object) -> bool:
    if not isinstance(values, dict):
        return False
    for key, value in values.items():
        if not isinstance(key, str) or not isinstance(value, str):
            return False
        primary = key.removesuffix(":next")
        database = primary.removesuffix(":dup")
        if value not in PREFERENCES.get(database, {}):
            return False
        if primary != key and (database not in {"ClinVar", "Franklin"}
                               or primary not in values or values[primary] == value):
            return False
    return True
