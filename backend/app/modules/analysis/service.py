"""Service d'analyse de documents (Sprint 4).

Responsabilités : lecture d'une version précise depuis GridFS, extraction
du texte (OCR honnête), NLP local déterministe, persistance unique par
``(document_id, version)`` et application explicite des suggestions.

L'analyse ne modifie JAMAIS le document, ses versions ni GridFS : seul
``apply_suggestion`` écrit sur le document, et uniquement sur demande.
"""

import logging
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from app.core.database import get_database, get_gridfs
from app.modules.analysis import nlp, text_extraction
from app.modules.analysis.dao import AnalysisDAO
from app.core.ai_config import get_groq_settings
from app.modules.analysis.exceptions import (
    AnalysisError,
    AnalysisInProgressError,
    AnalysisNoSuggestionError,
    AnalysisNotFoundError,
    AnalysisStaleSuggestionError,
    AnalysisValidationError,
    OCRUnavailableError,
    UnsupportedAnalysisFormatError,
)
from app.modules.analysis.llm import (
    GroqAnalysisError,
    GroqLLMClient,
    fuse_suggestions,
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
from app.modules.analysis.schema import ApplySuggestionRequest, FieldDecisionRequest
from app.modules.categories.dao import CategoryDAO
from app.modules.categories.barrier import CategoryBarrier, revision
from app.modules.categories.model import Category
from app.modules.documents.dao import DocumentDAO, DocumentVersionDAO
from app.modules.documents.exceptions import (
    DocumentNotFoundError,
    DocumentValidationConflictError,
    DocumentVersionNotFoundError,
)
from app.modules.documents.model import (
    STATUT_ACTIF,
    VALIDATION_VALIDATED,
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
        self._llm_client: Optional[GroqLLMClient] = None

    @property
    def llm_client(self) -> GroqLLMClient:
        if self._llm_client is None:
            self._llm_client = GroqLLMClient()
        return self._llm_client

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
        *,
        actor_id=None,
        publish=None,
    ) -> Any:
        """Persiste un échec d'analyse (statut ``failed``) et le retourne."""
        now = datetime.now(timezone.utc)
        version_number = int(version_doc["version"])
        payload = {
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
        }
        if actor_id is not None:
            payload["analyzed_by"] = actor_id
        if publish is None:
            stored = self._upsert(str(document["_id"]), version_number, payload)
            actor_id = stored.get("analyzed_by") if isinstance(stored, dict) else None
        event = self.history_service.build_event(
                document_id=str(document["_id"]),
                action=HistoryAction.ANALYSIS_FAILED,
                actor_id=actor_id,
                document_version=version_number,
                outcome="failed",
                provider="deterministic",
                analysis_outcome="failed",
                extras={"error_code": error_code, "extraction_method": method},
        )
        if publish is not None:
            return publish(payload, event)
        self.history_service.record_after_success(event)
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
        *,
        idempotency_key: str | None = None,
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
        if (document.get("processing") or {}).get("version") == version_number:
            from app.modules.analysis.processing import ProcessingQueue

            updated = ProcessingQueue(self.db).retry(document, current_user.id, idempotency_key)
            if updated is None:
                raise AnalysisInProgressError("Cette relance a déjà été demandée ou l’analyse a changé.")
            return self._processing_status(updated, version_doc)
        if str(version_number) in (document.get("processing_results") or {}):
            raise AnalysisStaleSuggestionError("Seule la version courante peut être relancée.")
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
                document, version_doc, current_user.id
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
        actor_id: str | None,
        *,
        publish=None,
    ):
        """Extraction → NLP → persistance de l'état final."""
        version_number = int(version_doc["version"])
        document_id = str(document["_id"])
        filename = version_doc.get("filename") or ""
        content_type = version_doc.get("content_type") or ""
        def failure(code, message, method=METHODE_UNSUPPORTED):
            return self._persist_failure(
                document, version_doc, code, message, method,
                actor_id=actor_id, publish=publish,
            )

        # Lecture depuis GridFS : jamais un chemin fourni par le client.
        try:
            grid_file = self.fs.get(version_doc.get("file_id"))
            data = grid_file.read()
        except Exception:
            logger.exception("Lecture GridFS impossible pour l'analyse.")
            return failure(
                ERREUR_FILE_UNREADABLE,
                "Impossible de lire le fichier stocké.",
            )

        try:
            extraction = text_extraction.extract_text(
                filename, content_type, data
            )
        except UnsupportedAnalysisFormatError:
            return failure(
                METHODE_UNSUPPORTED,
                "Format ne permettant aucune analyse de texte.",
            )
        except Exception:
            logger.exception("Extraction de texte impossible.")
            return failure(
                ERREUR_EXTRACTION,
                "Impossible d'extraire le texte de ce fichier.",
            )

        text = extraction.text or ""

        if not text:
            code = extraction.error_code or ERREUR_NO_TEXT
            message = extraction.error_message or (
                "Aucun texte extractible dans ce fichier."
            )
            if code == ERREUR_OCR_UNAVAILABLE and publish is None:
                # Image scannée sans OCR disponible : échec persisté puis
                # 503 explicite (aucun faux texte).
                failure(
                    ERREUR_OCR_UNAVAILABLE,
                    message,
                    method=extraction.method,
                )
                raise OCRUnavailableError(message)
            return failure(
                code,
                message,
                method=extraction.method,
            )

        # -- NLP hybride : Groq (si configuré) sinon déterministe -----------
        # Seules les catégories actives de la base sont candidates.
        categories = [
            Category.from_mongo(row)
            for row in self.category_dao.list(
                skip=0,
                limit=MAX_CATEGORIES,
                include_inactive=False,
            )
        ]
        langue = nlp.detect_language(text)
        run_id = uuid.uuid4().hex
        provider = "deterministic"
        model_id: Optional[str] = None
        analysis_outcome = "success"
        fallback_reason: Optional[str] = None
        llm_duration: Optional[float] = None
        prompt_tokens: Optional[int] = None
        completion_tokens: Optional[int] = None
        total_tokens: Optional[int] = None
        evidence_map: dict[str, Any] = {}

        # Déterministe toujours calculé (fusion + candidats transparents).
        det_classification = nlp.classify(text, categories)
        det_entities = nlp.extract_entities(text)
        det_suggested: dict[str, Any] = {}
        if det_classification.predicted_category_id:
            category_doc = self.category_dao.find_by_id(
                det_classification.predicted_category_id
            )
            if category_doc and category_doc.get("actif", True):
                det_suggested = nlp.suggest_metadata(
                    Category.from_mongo(category_doc), det_entities, text
                )

        llm_result = None
        groq_settings = get_groq_settings()
        if groq_settings.is_enabled:
            try:
                llm_result = self.llm_client.analyze(text, categories)
            except GroqAnalysisError as exc:
                fallback_reason = exc.reason
                analysis_outcome = "fallback"
        else:
            fallback_reason = groq_settings.fallback_reason_when_disabled

        suggestion_sources: dict[str, Any] = {}
        disagreements: list[dict[str, Any]] = []
        if llm_result is not None:
            provider = "groq"
            model_id = llm_result.model_id
            analysis_outcome = "success"
            llm_duration = llm_result.duration_seconds
            prompt_tokens = llm_result.prompt_tokens
            completion_tokens = llm_result.completion_tokens
            total_tokens = llm_result.total_tokens
            fusion = fuse_suggestions(
                text=text,
                categories=categories,
                groq_result=llm_result,
                det_suggested=det_suggested,
                det_predicted_id=det_classification.predicted_category_id,
            )
            predicted_cat = next(
                (c for c in categories
                 if str(c.id) == fusion.predicted_category_id),
                None,
            )
            confidence = (
                llm_result.confidence
                if fusion.category_source in ("groq", "agreement")
                else det_classification.confidence
            )
            classification = type(
                "ClassificationView", (), {
                    "predicted_category_id": fusion.predicted_category_id,
                    "predicted_category_name": (
                        predicted_cat.nom if predicted_cat else None),
                    "confidence": confidence,
                    "candidates": det_classification.candidates,
                },
            )()
            entities_dict = det_entities.to_dict()
            _entity_key = {
                "date": "dates", "dates": "dates",
                "montant": "montants", "montants": "montants",
                "email": "emails", "emails": "emails",
                "telephone": "telephones", "telephones": "telephones",
                "numero": "numeros", "numeros": "numeros",
                "pourcentage": "pourcentages", "pourcentages": "pourcentages",
            }
            for ent in llm_result.entities:
                key = _entity_key.get(str(ent["type"]).lower(), str(ent["type"]))
                bucket = entities_dict.setdefault(key, [])
                if ent["value"] not in bucket:
                    bucket.append(ent["value"])
            resume = llm_result.description or nlp.summarize(text)
            mots_cles = list(llm_result.keywords) or nlp.keywords(text)
            suggested = dict(fusion.suggested_metadata)
            suggestion_sources = dict(fusion.sources)
            disagreements = list(fusion.disagreements)
            evidence_map = dict(fusion.evidence)
        else:
            classification = det_classification
            entities_dict = det_entities.to_dict()
            resume = nlp.summarize(text)
            mots_cles = nlp.keywords(text)
            suggested = dict(det_suggested)
            suggestion_sources = {k: "deterministic" for k in suggested}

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
        payload = {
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
            "predicted_category_id": classification.predicted_category_id,
            "predicted_category_name": classification.predicted_category_name,
            "category_binding": {
                "category_id": document.get("category_id"),
                "assignment_id": document.get("category_assignment_id"),
                "revisions": {
                    str(category.id): category.revision for category in categories
                    if category.id in (document.get("category_id"), classification.predicted_category_id)
                },
            },
            "classification_confidence": round(classification.confidence, 4),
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
            "entites": entities_dict,
            "suggested_metadata": suggested,
            "error_code": error_code,
            "error_message": error_message,
            "analyzed_by": actor_id,
            "date_analyse": now,
            "date_modification": now,
            "provider": provider,
            "model_id": model_id,
            "analysis_outcome": analysis_outcome,
            "fallback_reason": fallback_reason,
            "duration_seconds": llm_duration,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "evidence": evidence_map,
            "analysis_run_id": run_id,
            "suggestion_sources": suggestion_sources,
            "disagreements": disagreements,
        }
        event = self.history_service.build_event(
            document_id=document_id,
            action=HistoryAction.ANALYSIS_COMPLETED,
            actor_id=actor_id,
            document_version=version_number,
            provider=provider,
            model_id=model_id,
            analysis_outcome=analysis_outcome,
            confidence=classification.confidence,
            extras={
                "extraction_method": extraction.method,
                "ocr_used": extraction.ocr_used,
                "ocr_language": extraction.ocr_language,
                "statut": statut,
                "fallback_reason": fallback_reason,
                "duration_seconds": llm_duration,
                "total_tokens": total_tokens,
                "analysis_run_id": run_id,
                "suggestion_sources": suggestion_sources,
                "disagreements": disagreements,
            },
        )
        if publish is not None:
            return publish(payload, event)
        stored = self._upsert(document_id, version_number, payload)
        # Le run courant devient la référence atomique anti-périmée sur
        # le document (best-effort : un échec fera échouer l'application
        # conditionnelle plutôt qu'autoriser une suggestion périmée).
        try:
            self.document_dao.collection.update_one(
                {"_id": document["_id"], "current_version": version_number,
                 "processing": {"$exists": False}},
                {"$set": {"last_analysis_run_id": run_id}},
            )
        except Exception:
            logger.exception(
                "last_analysis_run_id non persisté pour le document %s.",
                document_id,
            )
        self.history_service.record_after_success(event)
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
        job = document.get("processing") or {}
        if job.get("version") == version_doc["version"] and not job.get("result_id"):
            return self._processing_status(document, version_doc)
        stored = self.analysis_dao.find(
            document_id, int(version_doc["version"])
        )
        if stored is None:
            raise AnalysisNotFoundError(
                "Aucune analyse n'existe pour ce document."
            )
        return self._to_analysis(stored)

    def _processing_status(self, document, version):
        return self._to_analysis({
            "_id": document["_id"],
            "document_id": document["_id"],
            "version": version["version"],
            "file_id": version.get("file_id"),
            "filename": version.get("filename"),
            "content_type": version.get("content_type"),
            "statut": document["processing"]["state"],
            "date_creation": version.get("date_creation"),
            "date_modification": document.get("date_modification"),
        })

    # -- Application d'une suggestion ---------------------------------------

    @staticmethod
    def _ensure_not_definitively_validated(document: dict[str, Any]) -> None:
        """Un document définitivement validé (Member 2) est figé : aucune
        suggestion (globale ou par champ) ne peut plus modifier ses
        métadonnées — le CAS DAO ``validation_status != validated``
        reste le garde-fou atomique final."""
        if document.get("validation_status") == VALIDATION_VALIDATED:
            raise DocumentValidationConflictError(
                "Document définitivement validé : métadonnées figées."
            )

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
        self._ensure_not_definitively_validated(document)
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
        if (
            options.expected_run_id is not None
            and options.expected_run_id != analysis.analysis_run_id
        ):
            raise AnalysisStaleSuggestionError(
                "Suggestion périmée : l'analyse a été relancée depuis. "
                "Rechargez l'analyse courante avant de décider."
            )

        with self._suggestion_permits(document, analysis) as categories:
            return self._apply_suggestion(
                document_id, current_user, options, document, analysis, version_number, categories,
            )

    @contextmanager
    def _suggestion_permits(self, document, analysis):
        current = document.get("category_id")
        with CategoryBarrier(self.db).decision(document, [current, analysis.predicted_category_id]) as categories:
            binding = analysis.category_binding
            if binding is None:
                stale = document.get("category_assignment_id") or any(revision(row) for row in categories.values())
            else:
                stale = (
                    binding["category_id"] != current
                    or binding["assignment_id"] != document.get("category_assignment_id")
                    or any(binding["revisions"].get(key) != revision(row) for key, row in categories.items())
                )
            if stale:
                raise AnalysisStaleSuggestionError(
                    "Suggestion périmée : relancez l’analyse pour la catégorie actuelle."
                )
            yield categories

    def _apply_suggestion(self, document_id, current_user, options, document, analysis, version_number, categories):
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
            # Récupérer les champs rejetés par l'utilisateur pour les ignorer
            rejected_fields = self.history_service.dao.find_rejected_fields(
                document_id, run_id=analysis.analysis_run_id
            )
            for key, value in analysis.suggested_metadata.items():
                # Ignorer les champs rejetés et les champs déjà renseignés
                if key in rejected_fields:
                    continue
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

        # Revérification anti-périmée juste avant l'écriture : si l'analyse
        # a été relancée entre le chargement et maintenant, on refuse
        # plutôt que d'appliquer une suggestion supersédée.
        refetched = self.analysis_dao.find(document_id, version_number)
        if (
            analysis.analysis_run_id
            and isinstance(refetched, dict)
            and refetched.get("analysis_run_id")
            not in (None, analysis.analysis_run_id)
        ):
            raise AnalysisStaleSuggestionError(
                "Suggestion périmée : l'analyse a été relancée depuis. "
                "Rechargez l'analyse courante avant de décider."
            )

        # Réservation atomique du run (CAS) puis écriture conditionnelle
        # au run : un rejeu concurrent ou une relance entre-temps
        # rendent matched=0 → refus périmé, jamais d'écriture aveugle.
        run_id_to_apply = analysis.analysis_run_id
        claim_token = None
        if run_id_to_apply:
            claim_token = self.analysis_dao.claim_run(
                document_id, version_number, run_id_to_apply
            )
            if claim_token is None:
                raise AnalysisStaleSuggestionError(
                    "Suggestion périmée : l'analyse a été relancée depuis. "
                    "Rechargez l'analyse courante avant de décider."
                )
            # Stocker le token de frappe sur le document pour vérification
            # lors de l'écriture (prévient un rejeu concurrent ou une prise
            # de claim après TTL expiration). Revérifier avant l'écriture :
            # un takeover pendant le stockage invalide ce détenteur.
            self.document_dao.update(
                document_id, {"last_claim_token": claim_token}
            )
            if not self.analysis_dao.verify_claim_token(
                document_id, version_number, run_id_to_apply, claim_token
            ):
                self.analysis_dao.release_claim(
                    document_id, version_number, run_id_to_apply,
                    claim_token=claim_token,
                )
                raise AnalysisStaleSuggestionError(
                    "Suggestion périmée : l'analyse a été relancée depuis. "
                    "Rechargez l'analyse courante avant de décider."
                )

        updates["date_modification"] = datetime.now(timezone.utc)
        category = categories.get(str(final_category_id))
        updates.update(DocumentService().reassessment_fields(
            {**document, **updates}, Category.from_mongo(category) if category else None,
        ))
        if updates.get("category_id", document.get("category_id")) != document.get("category_id"):
            updates.update({"category_assignment_id": uuid.uuid4().hex, "assessed_category_revision": None})
        if run_id_to_apply:
            # CAS révision : la révision lue au chargement doit toujours
            # être celle du document — sinon une correction manuelle
            # concurrente serait écrasée (lost update). Échec du CAS ou
            # exception d'écriture → réservation libérée, rien d'écrit.
            try:
                updated = self.document_dao.update_if_run(
                    document_id,
                    updates,
                    run_id_to_apply,
                    expected_revision=int(
                        document.get("metadata_revision") or 0
                    ),
                    claim_token=claim_token,
                )
            except Exception:
                self.analysis_dao.release_claim(
                    document_id, version_number, run_id_to_apply,
                    claim_token=claim_token,
                )
                raise
            if updated is None:
                # Nouvelle analyse a supersédé : libérer la réservation
                # pour ne pas bloquer de futures décisions légitimes.
                self.analysis_dao.release_claim(
                    document_id, version_number, run_id_to_apply,
                    claim_token=claim_token,
                )
                raise AnalysisStaleSuggestionError(
                    "Suggestion périmée : l'analyse a été relancée depuis. "
                    "Rechargez l'analyse courante avant de décider."
                )
        else:
            updated = self.document_dao.update_if_run(
                document_id, updates, None,
                expected_revision=int(document.get("metadata_revision") or 0),
            )
            if updated is None:
                raise AnalysisStaleSuggestionError(
                    "Suggestion périmée : rechargez le document avant de décider."
                )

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
                provider=analysis.provider or "deterministic",
                model_id=analysis.model_id,
                suggestion_id=self.history_service.deterministic_id(
                    "suggestion", str(document["_id"]), version_number,
                    analysis.analysis_run_id or "",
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

    def reject_suggestion(
        self, document_id: str, current_user: User, options
    ):
        """Rejet explicite de la suggestion courante (décision humaine).

        Ne modifie ni le document ni l'analyse : seul un événement de
        traçabilité ``suggestion_rejected`` est enregistré. Protégé
        contre les suggestions périmées via ``expected_run_id``.
        """
        document = self._load_visible_document(document_id, current_user)
        version_number = int(document.get("current_version", 1))
        stored = self.analysis_dao.find(document_id, version_number)
        if stored is None:
            raise AnalysisNotFoundError(
                "Aucune analyse n'existe pour ce document."
            )
        analysis = self._to_analysis(stored)
        if (
            options.expected_run_id is not None
            and options.expected_run_id != analysis.analysis_run_id
        ):
            raise AnalysisStaleSuggestionError(
                "Suggestion périmée : l'analyse a été relancée depuis. "
                "Rechargez l'analyse courante avant de décider."
            )
        claim_token = (
            self.analysis_dao.claim_run(
                document_id, version_number, analysis.analysis_run_id
            )
            if analysis.analysis_run_id
            else None
        )
        if analysis.analysis_run_id and (
            claim_token is None
            or not self.analysis_dao.verify_claim_token(
                document_id, version_number, analysis.analysis_run_id,
                claim_token,
            )
        ):
            raise AnalysisStaleSuggestionError(
                "Suggestion périmée : l'analyse a été relancée depuis. "
                "Rechargez l'analyse courante avant de décider."
            )
        # Pour le rejet, on ne modifie pas le document, donc pas de besoin de
        # stocker le token. Si un autre utilisateur a pris le claim entre le
        # chargement et ici, l'échec ci-dessus (claim_run -> None) protège.
        self.history_service.record_after_success(
            self.history_service.build_event(
                document_id=str(document["_id"]),
                action=HistoryAction.SUGGESTION_REJECTED,
                actor_id=current_user.id,
                document_version=version_number,
                provider=analysis.provider or "deterministic",
                model_id=analysis.model_id,
                suggestion_id=self.history_service.deterministic_id(
                    "suggestion", str(document["_id"]), version_number,
                    analysis.analysis_run_id or "",
                ),
                human_decision="rejected",
                extras={"reason": options.reason} if options.reason else {},
            )
        )
        return analysis

    def _load_analysis_for_field_decision(
        self, document_id: str, current_user: User, field: str, options
    ):
        """Gardes communes acceptation/rejet par champ ; retourne
        (document, version_number, analysis, valeur suggérée)."""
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
        if (
            options.expected_run_id is not None
            and options.expected_run_id != analysis.analysis_run_id
        ):
            raise AnalysisStaleSuggestionError(
                "Suggestion périmée : l'analyse a été relancée depuis. "
                "Rechargez l'analyse courante avant de décider."
            )
        suggested = (analysis.suggested_metadata or {}).get(field)
        if suggested is None or suggested == "":
            raise AnalysisNoSuggestionError(
                f"Aucune valeur suggérée pour le champ « {field} »."
            )
        return document, version_number, analysis, suggested

    def apply_suggestion_field(
        self,
        document_id: str,
        current_user: User,
        field: str,
        options: FieldDecisionRequest,
    ) -> tuple[DocumentResponse, Any]:
        """Accepte UN champ suggéré (décision humaine par champ).

        Écriture atomiquement conditionnée au run courant ET à la
        révision metadata attendue (défaut : celle chargée) ET à
        « non validé définitivement » : une correction manuelle, une
        validation définitive ou une relance concurrentes font échouer
        en 409 sans rien écrire. Aucun claim global du run : les champs
        se décident indépendamment, la déduplication repose sur la CAS
        de révision + l'id d'événement déterministe par champ.
        """
        document, version_number, analysis, suggested = (
            self._load_analysis_for_field_decision(
                document_id, current_user, field, options
            )
        )
        self._ensure_not_definitively_validated(document)

        with self._suggestion_permits(document, analysis) as categories:
            category = categories.get(str(document.get("category_id")))
            return self._accept_field(
                document_id, current_user, field, options, document, version_number, analysis, suggested,
                Category.from_mongo(category) if category else None,
            )

    def _accept_field(self, document_id, current_user, field, options, document, version_number, analysis, suggested, category):
        current_metadata = dict(document.get("metadata") or {})
        previous_value = current_metadata.get(field)
        new_metadata = dict(current_metadata)
        new_metadata[field] = suggested

        # Revalidation de l'état final (règles Sprint 3) avant écriture.
        final_category_id = document.get("category_id")
        if final_category_id:
            category_doc = self.category_dao.find_by_id(final_category_id)
            if category_doc is None or not category_doc.get("actif", True):
                raise AnalysisNoSuggestionError(
                    "La catégorie associée n'est plus disponible."
                )
            validate_metadata_for_category(
                new_metadata, Category.from_mongo(category_doc)
            )
        else:
            _validate_free_metadata(new_metadata)

        expected_revision = (
            options.expected_metadata_revision
            if options.expected_metadata_revision is not None
            else int(document.get("metadata_revision") or 0)
        )
        if expected_revision != int(document.get("metadata_revision") or 0):
            raise AnalysisStaleSuggestionError("Métadonnées modifiées entre-temps : rechargez le document.")
        updated = self.document_dao.update_metadata_if_current(
            document_id,
            new_metadata,
            run_id=analysis.analysis_run_id,
            expected_revision=expected_revision,
            review_fields=DocumentService().reassessment_fields(
                {**document, "metadata": new_metadata}, category,
            ),
        )
        if updated is None:
            raise AnalysisStaleSuggestionError(
                "Conflit de concurrence : le document a changé "
                "(correction, validation ou nouvelle analyse). "
                "Rechargez avant de décider."
            )

        source = (analysis.suggestion_sources or {}).get(field)
        self.history_service.record_after_success(
            self.history_service.build_event(
                document_id=str(document["_id"]),
                action=HistoryAction.SUGGESTION_APPLIED,
                actor_id=current_user.id,
                document_version=version_number,
                changes={
                    field: {
                        "previous": previous_value,
                        "new": suggested,
                    }
                },
                provider=analysis.provider or "deterministic",
                model_id=analysis.model_id,
                suggestion_id=self.history_service.deterministic_id(
                    "suggestion-field",
                    str(document["_id"]),
                    version_number,
                    analysis.analysis_run_id or "",
                    field,
                ),
                human_decision="accepted",
                extras={
                    "field": field, "source": source,
                    "run_id": analysis.analysis_run_id,
                },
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

    def reject_suggestion_field(
        self,
        document_id: str,
        current_user: User,
        field: str,
        options: FieldDecisionRequest,
    ):
        """Rejette UN champ suggéré : aucune écriture document, seul
        l'événement ``suggestion_rejected`` (par champ) est tracé."""
        document, version_number, analysis, _suggested = (
            self._load_analysis_for_field_decision(
                document_id, current_user, field, options
            )
        )
        source = (analysis.suggestion_sources or {}).get(field)
        self.history_service.record_after_success(
            self.history_service.build_event(
                document_id=str(document["_id"]),
                action=HistoryAction.SUGGESTION_REJECTED,
                actor_id=current_user.id,
                document_version=version_number,
                provider=analysis.provider or "deterministic",
                model_id=analysis.model_id,
                suggestion_id=self.history_service.deterministic_id(
                    "suggestion-field-reject",
                    str(document["_id"]),
                    version_number,
                    analysis.analysis_run_id or "",
                    field,
                ),
                human_decision="rejected",
                extras={
                    "field": field,
                    "source": source,
                    "run_id": analysis.analysis_run_id,
                    **({"reason": options.reason} if options.reason else {}),
                },
            )
        )
        return analysis
