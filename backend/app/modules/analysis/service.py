"""Service d'analyse de documents (Sprint 4).

Responsabilités : lecture d'une version précise depuis GridFS, extraction
du texte (OCR honnête), NLP local déterministe, persistance unique par
``(document_id, version)`` et application explicite des suggestions.

L'analyse ne modifie JAMAIS le document, ses versions ni GridFS : seul
``apply_suggestion`` écrit sur le document, et uniquement sur demande.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from app.core.database import get_database, get_gridfs
from app.modules.analysis import nlp, text_extraction
from app.modules.analysis.dao import AnalysisDAO
from app.modules.analysis.exceptions import (
    AnalysisError,
    AnalysisInProgressError,
    AnalysisNoSuggestionError,
    AnalysisNotFoundError,
    AnalysisValidationError,
    OCRUnavailableError,
    UnsupportedAnalysisFormatError,
)
from app.modules.analysis.model import (
    ERREUR_EXTRACTION,
    ERREUR_FILE_UNREADABLE,
    ERREUR_NO_TEXT,
    ERREUR_OCR_UNAVAILABLE,
    EXTRACTABLE_EXTENSIONS,
    LANGUE_UNKNOWN,
    METHODE_OCR_UNAVAILABLE,
    METHODE_UNSUPPORTED,
    STATUT_COMPLETED,
    STATUT_FAILED,
    STATUT_PARTIAL,
    STATUT_PROCESSING,
)
from app.modules.analysis.schema import ApplySuggestionRequest
from app.modules.categories.dao import CategoryDAO
from app.modules.categories.model import Category
from app.modules.documents.dao import DocumentDAO, DocumentVersionDAO
from app.modules.documents.exceptions import (
    DocumentNotFoundError,
    DocumentVersionNotFoundError,
)
from app.modules.documents.model import (
    STATUT_ACTIF,
    Document,
    DocumentVersion,
    get_extension,
)
from app.modules.documents.history import HistoryAction, HistoryService
from app.modules.documents.schema import DocumentResponse
from app.modules.documents.service import (
    DocumentService,
    _validate_free_metadata,
    validate_metadata_for_category,
)
from app.modules.users.model import User, UserRole

logger = logging.getLogger(__name__)

# Un état "processing" plus ancien que ce délai est considéré comme
# bloqué (process interrompu) : la relance est alors ré-autorisée.
PROCESSING_FRESH_DELAY = timedelta(minutes=10)

# Plafond de catégories chargées pour la classification (la base reste
# la seule source : aucun identifiant codé en dur).
MAX_CATEGORIES = 1000

EMPTY_ENTITES: dict[str, list[str]] = {
    "dates": [],
    "montants": [],
    "emails": [],
    "telephones": [],
    "numeros": [],
    "pourcentages": [],
}


class AnalysisService:
    """Opérations métier d'analyse de documents."""

    def __init__(self):
        self._db = None
        self._document_dao: Optional[DocumentDAO] = None
        self._version_dao: Optional[DocumentVersionDAO] = None
        self._category_dao: Optional[CategoryDAO] = None
        self._analysis_dao: Optional[AnalysisDAO] = None
        self._fs = None
        self._history_service: Optional[HistoryService] = None

    @property
    def history_service(self) -> HistoryService:
        if self._history_service is None:
            self._history_service = HistoryService(self.db)
        return self._history_service

    @property
    def db(self):
        if self._db is None:
            self._db = get_database()
        return self._db

    @property
    def document_dao(self) -> DocumentDAO:
        if self._document_dao is None:
            self._document_dao = DocumentDAO(self.db)
        return self._document_dao

    @property
    def version_dao(self) -> DocumentVersionDAO:
        if self._version_dao is None:
            self._version_dao = DocumentVersionDAO(self.db)
        return self._version_dao

    @property
    def category_dao(self) -> CategoryDAO:
        if self._category_dao is None:
            self._category_dao = CategoryDAO(self.db)
        return self._category_dao

    @property
    def analysis_dao(self) -> AnalysisDAO:
        if self._analysis_dao is None:
            self._analysis_dao = AnalysisDAO(self.db)
        return self._analysis_dao

    @property
    def fs(self):
        if self._fs is None:
            self._fs = get_gridfs()
        return self._fs

    # -- Règles de propriété (mêmes règles que documents) -------------------

    def _load_visible_document(
        self, document_id: str, current_user: User
    ) -> dict[str, Any]:
        """Charge un document selon les règles de propriété de Sprint 3.

        - Invalide ou introuvable → 404.
        - GED_USER : uniquement ses propres documents actifs ; sinon 404
          (jamais 403 : l'existence du document ne doit pas se révéler).
        - ADMIN : tous les documents, y compris supprimés.
        """
        document = self.document_dao.find_by_id(document_id)
        if document is None:
            raise DocumentNotFoundError("Document introuvable.")
        if current_user.role != UserRole.ADMIN:
            if document.get("statut", STATUT_ACTIF) != STATUT_ACTIF:
                raise DocumentNotFoundError("Document introuvable.")
            if document.get("owner_id") != current_user.id:
                raise DocumentNotFoundError("Document introuvable.")
        return document

    def _load_version(
        self, document: dict[str, Any], version: Optional[int]
    ) -> dict[str, Any]:
        """Charge la version demandée (défaut : version courante)."""
        version_number = (
            int(version)
            if version is not None
            else int(document.get("current_version", 1))
        )
        version_doc = self.version_dao.find(document["_id"], version_number)
        if version_doc is None:
            raise DocumentVersionNotFoundError(
                f"Version {version_number} introuvable."
            )
        return version_doc

    # -- Persistance des analyses (upsert unique par version) ---------------

    def _upsert(
        self, document_id: str, version: int, fields: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        """Écrit l'analyse (insert ou update) et la relit.

        ``date_creation`` n'est renseignée qu'à la création : une relance
        conserve la date d'origine et met à jour ``date_modification``.
        """
        existing = self.analysis_dao.find(document_id, version)
        payload = dict(fields)
        if existing is None:
            payload.setdefault(
                "date_creation", datetime.now(timezone.utc)
            )
            payload.setdefault("date_analyse", None)
        return self.analysis_dao.upsert(document_id, version, payload)

    def _persist_failure(
        self,
        document: dict[str, Any],
        version_doc: dict[str, Any],
        error_code: str,
        message: str,
        method: str = METHODE_UNSUPPORTED,
    ) -> Any:
        """Persiste un échec d'analyse (statut ``failed``) et le retourne."""
        now = datetime.now(timezone.utc)
        version_number = int(version_doc["version"])
        stored = self._upsert(
            str(document["_id"]),
            version_number,
            {
                "file_id": version_doc.get("file_id"),
                "filename": version_doc.get("filename") or "",
                "content_type": version_doc.get("content_type") or "",
                "statut": STATUT_FAILED,
                "extraction_method": method,
                "ocr_used": False,
                "ocr_language": None,
                "texte_extrait": None,
                "texte_tronque": False,
                "text_length": 0,
                "langue_detectee": LANGUE_UNKNOWN,
                "predicted_category_id": None,
                "predicted_category_name": None,
                "classification_confidence": 0.0,
                "classification_candidates": [],
                "resume": None,
                "mots_cles": [],
                "entites": dict(EMPTY_ENTITES),
                "suggested_metadata": {},
                "error_code": error_code,
                "error_message": message,
                "date_analyse": now,
                "date_modification": now,
            },
        )
        actor_id = stored.get("analyzed_by") if isinstance(stored, dict) else None
        self.history_service.record_after_success(
            self.history_service.build_event(
                document_id=str(document["_id"]),
                action=HistoryAction.ANALYSIS_FAILED,
                actor_id=actor_id,
                document_version=version_number,
                outcome="failed",
                provider="deterministic",
                analysis_outcome="failed",
                extras={"error_code": error_code, "extraction_method": method},
            )
        )
        return self._to_analysis(stored)

    @staticmethod
    def _to_analysis(stored: Optional[dict[str, Any]]):
        from app.modules.analysis.model import DocumentAnalysis

        return DocumentAnalysis.from_mongo(stored)

    # -- Exécution -----------------------------------------------------------

    def run_analysis(
        self,
        document_id: str,
        current_user: User,
        version: Optional[int] = None,
    ):
        """Lance (ou relance) l'analyse d'une version du document.

        - Format non extractible → 415 avant toute persistance.
        - Analyse déjà en cours (récente) → 409.
        - Sinon : persistance ``processing`` puis état final ; une relance
          met à jour l'enregistrement unique ``(document_id, version)``.
        """
        document = self._load_visible_document(document_id, current_user)
        version_doc = self._load_version(document, version)
        version_number = int(version_doc["version"])
        filename = version_doc.get("filename") or ""

        # Format vérifié AVANT toute écriture (415 propre, pas d'analyse
        # fantôme en attente).
        if get_extension(filename) not in EXTRACTABLE_EXTENSIONS:
            raise UnsupportedAnalysisFormatError(
                "Format ne permettant aucune analyse de texte."
            )

        existing = self.analysis_dao.find(document_id, version_number)
        if existing is not None and existing.get("statut") == (
            STATUT_PROCESSING
        ):
            modified = existing.get("date_modification")
            is_fresh = isinstance(modified, datetime) and (
                datetime.now(timezone.utc) - modified
                < PROCESSING_FRESH_DELAY
            )
            if is_fresh:
                raise AnalysisInProgressError(
                    "Une analyse est déjà en cours pour cette version."
                )

        now = datetime.now(timezone.utc)
        self._upsert(
            document_id,
            version_number,
            {
                "file_id": version_doc.get("file_id"),
                "filename": filename,
                "content_type": version_doc.get("content_type") or "",
                "statut": STATUT_PROCESSING,
                "extraction_method": METHODE_UNSUPPORTED,
                "ocr_used": False,
                "ocr_language": None,
                "analyzed_by": current_user.id,
                "error_code": None,
                "error_message": None,
                "date_modification": now,
            },
        )

        try:
            return self._execute_analysis(
                document, version_doc, current_user
            )
        except AnalysisError:
            raise
        except Exception:
            # Échec inattendu : état final honnête, jamais de stack trace
            # ni de chemin dans la réponse.
            logger.exception("Échec inattendu de l'analyse d'un document.")
            return self._persist_failure(
                document,
                version_doc,
                ERREUR_EXTRACTION,
                "Une erreur est survenue pendant l'analyse.",
            )

    def _execute_analysis(
        self,
        document: dict[str, Any],
        version_doc: dict[str, Any],
        current_user: User,
    ):
        """Extraction → NLP → persistance de l'état final."""
        version_number = int(version_doc["version"])
        document_id = str(document["_id"])
        filename = version_doc.get("filename") or ""
        content_type = version_doc.get("content_type") or ""

        # Lecture depuis GridFS : jamais un chemin fourni par le client.
        try:
            grid_file = self.fs.get(version_doc.get("file_id"))
            data = grid_file.read()
        except Exception:
            logger.exception("Lecture GridFS impossible pour l'analyse.")
            return self._persist_failure(
                document,
                version_doc,
                ERREUR_FILE_UNREADABLE,
                "Impossible de lire le fichier stocké.",
            )

        try:
            extraction = text_extraction.extract_text(
                filename, content_type, data
            )
        except UnsupportedAnalysisFormatError:
            return self._persist_failure(
                document,
                version_doc,
                METHODE_UNSUPPORTED,
                "Format ne permettant aucune analyse de texte.",
            )
        except Exception:
            logger.exception("Extraction de texte impossible.")
            return self._persist_failure(
                document,
                version_doc,
                ERREUR_EXTRACTION,
                "Impossible d'extraire le texte de ce fichier.",
            )

        text = extraction.text or ""

        if not text:
            code = extraction.error_code or ERREUR_NO_TEXT
            message = extraction.error_message or (
                "Aucun texte extractible dans ce fichier."
            )
            if code == ERREUR_OCR_UNAVAILABLE:
                # Image scannée sans OCR disponible : échec persisté puis
                # 503 explicite (aucun faux texte).
                self._persist_failure(
                    document,
                    version_doc,
                    ERREUR_OCR_UNAVAILABLE,
                    message,
                    method=extraction.method,
                )
                raise OCRUnavailableError(message)
            return self._persist_failure(
                document,
                version_doc,
                code,
                message,
                method=extraction.method,
            )

        # -- NLP local déterministe ----------------------------------------
        # Seules les catégories actives de la base sont candidates.
        categories = [
            Category.from_mongo(row)
            for row in self.category_dao.list(
                skip=0,
                limit=MAX_CATEGORIES,
                include_inactive=False,
            )
        ]
        classification = nlp.classify(text, categories)
        entities = nlp.extract_entities(text)
        resume = nlp.summarize(text)
        mots_cles = nlp.keywords(text)
        langue = nlp.detect_language(text)

        suggested: dict[str, Any] = {}
        if classification.predicted_category_id:
            category_doc = self.category_dao.find_by_id(
                classification.predicted_category_id
            )
            if category_doc and category_doc.get("actif", True):
                suggested = nlp.suggest_metadata(
                    Category.from_mongo(category_doc), entities, text
                )

        statut = STATUT_COMPLETED
        error_code: Optional[str] = None
        error_message: Optional[str] = None
        if extraction.error_code == ERREUR_OCR_UNAVAILABLE:
            # PDF partiellement scanné : texte exploitable récupéré mais
            # certaines pages sont restées illisibles (OCR PDF absent).
            statut = STATUT_PARTIAL
            error_code = ERREUR_OCR_UNAVAILABLE
            error_message = extraction.error_message
        elif extraction.error_code:
            statut = STATUT_PARTIAL
            error_code = extraction.error_code
            error_message = extraction.error_message

        now = datetime.now(timezone.utc)
        stored = self._upsert(
            document_id,
            version_number,
            {
                "file_id": version_doc.get("file_id"),
                "filename": filename,
                "content_type": content_type,
                "statut": statut,
                "extraction_method": extraction.method,
                "ocr_used": extraction.ocr_used,
                "ocr_language": extraction.ocr_language,
                "texte_extrait": text,
                "texte_tronque": extraction.truncated,
                "text_length": len(text),
                "langue_detectee": langue,
                "predicted_category_id": (
                    classification.predicted_category_id
                ),
                "predicted_category_name": (
                    classification.predicted_category_name
                ),
                "classification_confidence": round(
                    classification.confidence, 4
                ),
                "classification_candidates": [
                    {
                        "category_id": candidate.category_id,
                        "category_name": candidate.category_name,
                        "score": candidate.score,
                        "confidence": candidate.confidence,
                        "matched_terms": candidate.matched_terms,
                    }
                    for candidate in classification.candidates
                ],
                "resume": resume,
                "mots_cles": mots_cles,
                "entites": entities.to_dict(),
                "suggested_metadata": suggested,
                "error_code": error_code,
                "error_message": error_message,
                "analyzed_by": current_user.id,
                "date_analyse": now,
                "date_modification": now,
            },
        )
        self.history_service.record_after_success(
            self.history_service.build_event(
                document_id=document_id,
                action=HistoryAction.ANALYSIS_COMPLETED,
                actor_id=current_user.id,
                document_version=version_number,
                provider="deterministic",
                model_id=None,
                analysis_outcome=(
                    "success" if statut == STATUT_COMPLETED else "fallback"
                ),
                confidence=classification.confidence,
                extras={
                    "extraction_method": extraction.method,
                    "ocr_used": extraction.ocr_used,
                    "ocr_language": extraction.ocr_language,
                    "statut": statut,
                },
            )
        )
        return self._to_analysis(stored)

    # -- Lecture -------------------------------------------------------------

    def get_analysis(
        self,
        document_id: str,
        current_user: User,
        version: Optional[int] = None,
    ):
        """Analyse d'une version (défaut : courante) ; 404 si absente."""
        document = self._load_visible_document(document_id, current_user)
        version_doc = self._load_version(document, version)
        stored = self.analysis_dao.find(
            document_id, int(version_doc["version"])
        )
        if stored is None:
            raise AnalysisNotFoundError(
                "Aucune analyse n'existe pour ce document."
            )
        return self._to_analysis(stored)

    # -- Application d'une suggestion ---------------------------------------

    def apply_suggestion(
        self,
        document_id: str,
        current_user: User,
        options: ApplySuggestionRequest,
    ) -> tuple[DocumentResponse, Any]:
        """Applique la suggestion d'analyse au document (écriture unique).

        - ``apply_category`` / ``apply_metadata`` sélectionnent ce qui
          est appliqué (défaut : les deux).
        - Sans ``overwrite``, seuls les champs absents ou vides sont
          renseignés : rien n'est écrasé.
        - L'état final (catégorie active + métadonnées) est revalidé avec
          les règles de Sprint 3 ; sinon 422.
        """
        document = self._load_visible_document(document_id, current_user)
        version_number = int(document.get("current_version", 1))
        stored = self.analysis_dao.find(document_id, version_number)
        if stored is None:
            raise AnalysisNotFoundError(
                "Aucune analyse n'existe pour ce document."
            )
        analysis = self._to_analysis(stored)
        if analysis.statut not in (STATUT_COMPLETED, STATUT_PARTIAL):
            raise AnalysisNoSuggestionError(
                "Cette analyse ne contient pas de suggestion applicable."
            )

        updates: dict[str, Any] = {}

        if options.apply_category and analysis.predicted_category_id:
            category_doc = self.category_dao.find_by_id(
                analysis.predicted_category_id
            )
            if category_doc is None or not category_doc.get("actif", True):
                raise AnalysisNoSuggestionError(
                    "La catégorie suggérée n'est plus disponible."
                )
            updates["category_id"] = str(category_doc["_id"])

        if options.apply_metadata and analysis.suggested_metadata:
            current_metadata = dict(document.get("metadata") or {})
            for key, value in analysis.suggested_metadata.items():
                if (
                    options.overwrite
                    or current_metadata.get(key) in (None, "", [])
                ):
                    current_metadata[key] = value
            updates["metadata"] = current_metadata

        if not updates:
            raise AnalysisNoSuggestionError(
                "Aucune suggestion applicable : les champs sont déjà "
                "renseignés."
            )

        # Revalidation complète de l'état final (règles Sprint 3).
        final_category_id = updates.get(
            "category_id", document.get("category_id")
        )
        final_metadata = updates.get(
            "metadata", dict(document.get("metadata") or {})
        )
        if final_category_id:
            category_doc = self.category_dao.find_by_id(final_category_id)
            if category_doc is None or not category_doc.get("actif", True):
                raise AnalysisNoSuggestionError(
                    "La catégorie associée n'est plus disponible."
                )
            validate_metadata_for_category(
                final_metadata, Category.from_mongo(category_doc)
            )
        else:
            _validate_free_metadata(final_metadata)

        updates["date_modification"] = datetime.now(timezone.utc)
        updated = self.document_dao.update(document_id, updates)
        if updated is None:
            raise DocumentNotFoundError("Document introuvable.")

        applied_changes = {
            key: {"previous": document.get(key), "new": value}
            for key, value in updates.items()
            if key != "date_modification"
        }
        self.history_service.record_after_success(
            self.history_service.build_event(
                document_id=str(document["_id"]),
                action=HistoryAction.SUGGESTION_APPLIED,
                actor_id=current_user.id,
                document_version=version_number,
                changes=applied_changes,
                provider="deterministic",
                model_id=None,
                suggestion_id=self.history_service.deterministic_id(
                    "suggestion", str(document["_id"]), version_number
                ),
                human_decision="accepted",
            )
        )

        current_version_doc = self.version_dao.find(
            updated["_id"], int(updated.get("current_version", 1))
        )
        response = DocumentService()._to_response(
            Document.from_mongo(updated),
            DocumentVersion.from_mongo(current_version_doc),
        )
        return response, analysis
