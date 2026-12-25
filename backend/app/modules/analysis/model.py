"""Modèle du domaine Analyse de document (collection ``document_analyses``).

Une analyse est unique par ``(document_id, version)`` : relancer
l'analyse d'une même version met à jour le même enregistrement.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional


ANALYSES_COLLECTION = "document_analyses"

# Statuts d'une analyse.
STATUT_PENDING = "pending"
STATUT_PROCESSING = "processing"
STATUT_COMPLETED = "completed"
STATUT_PARTIAL = "partial"
STATUT_FAILED = "failed"

STATUTS = frozenset(
    {STATUT_PENDING, STATUT_PROCESSING, STATUT_COMPLETED,
     STATUT_PARTIAL, STATUT_FAILED}
)

# Méthodes d'extraction du texte.
METHODE_NATIVE_TEXT = "native_text"
METHODE_PDF_TEXT = "pdf_text"
METHODE_DOCX_TEXT = "docx_text"
METHODE_XLSX_TEXT = "xlsx_text"
METHODE_PPTX_TEXT = "pptx_text"
METHODE_OCR_IMAGE = "ocr_image"
METHODE_OCR_UNAVAILABLE = "ocr_unavailable"
METHODE_UNSUPPORTED = "unsupported"
METHODE_MIXED = "mixed"  # texte natif + OCR (non atteint sans OCR PDF)

# Codes d'erreur (génériques, jamais de stack trace ni de chemin).
ERREUR_OCR_UNAVAILABLE = "ocr_unavailable"
ERREUR_NO_TEXT = "no_extractable_text"
ERREUR_EXTRACTION = "extraction_failed"
ERREUR_FILE_UNREADABLE = "file_unreadable"

# Langues détectées.
LANGUE_FR = "fr"
LANGUE_EN = "en"
LANGUE_UNKNOWN = "unknown"

# Limites documentées (Sprint 4).
MAX_TEXT_LENGTH = 200_000       # caractères stockés (troncature propre)
MAX_PDF_PAGES = 100             # pages PDF lues
MAX_DOCX_ITEMS = 20_000         # paragraphes + cellules DOCX
MAX_SHEETS = 50                 # feuilles XLSX
MAX_XLSX_ROWS = 5_000           # lignes par feuille
MAX_XLSX_COLS = 100             # colonnes par feuille
MAX_SLIDES = 200                # slides PPTX
MAX_SHAPES_PER_SLIDE = 200      # formes par slide
MAX_IMAGE_SIDE = 5_000          # côté max d'image (redimensionnement)
OCR_TIMEOUT_SECONDS = 30        # timeout OCR (pytesseract)

# Extensions dont l'extraction est implémentée.
EXTRACTABLE_EXTENSIONS = frozenset(
    {"txt", "pdf", "docx", "xlsx", "pptx", "png", "jpg", "jpeg"}
)

# Images passées par l'OCR.
IMAGE_EXTENSIONS = frozenset({"png", "jpg", "jpeg"})


@dataclass
class DocumentAnalysis:
    """Analyse persistée (collection ``document_analyses``)."""

    id: str
    document_id: str
    version: int
    file_id: str
    filename: str
    content_type: str
    statut: str
    extraction_method: str
    ocr_used: bool
    ocr_language: Optional[str]
    texte_extrait: Optional[str]
    texte_tronque: bool
    text_length: int
    langue_detectee: str
    predicted_category_id: Optional[str]
    predicted_category_name: Optional[str]
    classification_confidence: float
    classification_candidates: list[dict[str, Any]]
    resume: Optional[str]
    mots_cles: list[str]
    entites: dict[str, Any]
    suggested_metadata: dict[str, Any]
    error_code: Optional[str]
    error_message: Optional[str]
    analyzed_by: Optional[str]
    date_creation: datetime
    date_modification: datetime
    date_analyse: Optional[datetime]
    # Attribution du provider (Groq vs déterministe) — additif, rétrocompatible.
    provider: Optional[str] = None
    model_id: Optional[str] = None
    analysis_outcome: Optional[str] = None  # success | failed | fallback
    fallback_reason: Optional[str] = None
    duration_seconds: Optional[float] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    evidence: dict[str, Any] = field(default_factory=dict)
    analysis_run_id: Optional[str] = None
    suggestion_sources: dict[str, Any] = field(default_factory=dict)
    disagreements: list[dict[str, Any]] = field(default_factory=list)
    category_binding: Optional[dict[str, Any]] = None

    @classmethod
    def from_mongo(
        cls, doc: Optional[dict[str, Any]]
    ) -> Optional["DocumentAnalysis"]:
        """Construit une Analyse depuis un document MongoDB."""
        if not doc:
            return None
        return cls(
            id=str(doc["_id"]),
            document_id=str(doc.get("document_id", "")),
            version=int(doc.get("version", 0)),
            file_id=str(doc.get("file_id", "")),
            filename=doc.get("filename", ""),
            content_type=doc.get("content_type", ""),
            statut=doc.get("statut", STATUT_PENDING),
            extraction_method=doc.get("extraction_method", ""),
            ocr_used=bool(doc.get("ocr_used", False)),
            ocr_language=doc.get("ocr_language"),
            texte_extrait=doc.get("texte_extrait"),
            texte_tronque=bool(doc.get("texte_tronque", False)),
            text_length=int(doc.get("text_length", 0)),
            langue_detectee=doc.get("langue_detectee", LANGUE_UNKNOWN),
            predicted_category_id=doc.get("predicted_category_id"),
            category_binding=doc.get("category_binding"),
            predicted_category_name=doc.get("predicted_category_name"),
            classification_confidence=float(
                doc.get("classification_confidence", 0.0)
            ),
            classification_candidates=list(
                doc.get("classification_candidates") or []
            ),
            resume=doc.get("resume"),
            mots_cles=list(doc.get("mots_cles") or []),
            entites=dict(doc.get("entites") or {}),
            suggested_metadata=dict(doc.get("suggested_metadata") or {}),
            error_code=doc.get("error_code"),
            error_message=doc.get("error_message"),
            analyzed_by=doc.get("analyzed_by"),
            date_creation=doc.get("date_creation"),
            date_modification=doc.get("date_modification"),
            date_analyse=doc.get("date_analyse"),
            provider=doc.get("provider"),
            model_id=doc.get("model_id"),
            analysis_outcome=doc.get("analysis_outcome"),
            fallback_reason=doc.get("fallback_reason"),
            duration_seconds=doc.get("duration_seconds"),
            prompt_tokens=doc.get("prompt_tokens"),
            completion_tokens=doc.get("completion_tokens"),
            total_tokens=doc.get("total_tokens"),
            evidence=dict(doc.get("evidence") or {}),
            analysis_run_id=doc.get("analysis_run_id"),
            suggestion_sources=dict(doc.get("suggestion_sources") or {}),
            disagreements=list(doc.get("disagreements") or []),
        )
