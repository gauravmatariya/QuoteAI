"""Typed cross-module service contracts so parallel teams integrate cleanly."""

from __future__ import annotations

from typing import Any, Protocol

from backend.app.models.schemas import ExtractedLineDraft, ExtractedLineFields, SourceKind


class ExtractionServiceProtocol(Protocol):
    def extract_document(
        self,
        *,
        content: bytes,
        filename: str,
        source_kind: SourceKind,
        content_type: str | None = None,
    ) -> tuple[list[ExtractedLineDraft], dict[str, Any]]:
        """Extract raw & structured line drafts + doc metadata without mutating DB."""
        ...

    def parse_line_text(self, raw_text: str) -> ExtractedLineFields:
        """Parse industrial specs from raw line text."""
        ...


class MatchingServiceProtocol(Protocol):
    def match_single_line(
        self,
        *,
        line: ExtractedLineFields,
        raw_text: str,
        products: list[dict[str, Any]],
        customer_aliases: list[dict[str, Any]],
        ocr_requires_confirmation: bool = False,
    ) -> dict[str, Any]:
        """Return {match_state, candidates, missing_fields, conflicts, feature_meta}."""
        ...


# Canonical cross-module imports:
# - backend.app.services.catalog.importer:
#     generate_catalog_template_csv() -> bytes
#     generate_catalog_template_xlsx() -> bytes
#     preview_catalog_import(db, org_id, filename, data, sheet_name=None, column_mapping=None) -> dict
#     commit_catalog_import(db, org_id, batch_id, actor_id, actor_email, session=None) -> dict
#     rollback_catalog_batch(db, org_id, batch_id, actor_id, actor_email, session=None) -> dict
# - backend.app.services.extraction.extractor:
#     extract_document(content, filename, source_kind, content_type=None) -> tuple[list[ExtractedLineDraft], dict]
#     parse_line_text(raw_text) -> ExtractedLineFields
# - backend.app.services.matching.engine:
#     match_single_line(line, raw_text, products, customer_aliases, ocr_requires_confirmation=False) -> dict
#     match_rfq_lines(lines, products, customer_aliases) -> list[dict]
#     MODEL_VERSION: str
#     PARSER_VERSION: str
