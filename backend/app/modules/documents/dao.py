"""DAO pour les collections ``documents`` et ``document_versions``.

MongoDB / PyMongo synchrone, mêmes patterns que ``categories/dao.py``.
"""

import re
from typing import Any, Optional

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database

from app.modules.documents.model import STATUT_ACTIF, STATUT_SUPPRIME


DOCUMENTS_COLLECTION = "documents"
VERSIONS_COLLECTION = "document_versions"
ANALYSES_COLLECTION = "document_analyses"

# Clés d'entités de l'analyse (AnalysisEntities, Sprint 4).
ANALYSIS_ENTITY_KEYS = (
    "dates",
    "montants",
    "emails",
    "telephones",
    "numeros",
    "pourcentages",
)


def _to_object_id(value: Any) -> Optional[ObjectId]:
    """Convertit une valeur en ObjectId ; None si invalide/absent."""
    if value is None:
        return None
    try:
        return ObjectId(str(value))
    except (InvalidId, TypeError):
        return None


def _revision_filter(expected: int) -> dict[str, Any]:
    """Filtre CAS sur ``metadata_revision`` (hérité absent = 0)."""
    if expected == 0:
        return {
            "$or": [
                {"metadata_revision": 0},
                {"metadata_revision": {"$exists": False}},
            ]
        }
    return {"metadata_revision": expected}


# ---------------------------------------------------------------------------
# Recherche avancée (Member 2) : pipelines d'agrégation déterministes.
#
# Les expressions sont évaluées côté serveur ($regexMatch, $objectToArray,
# $convert) : le texte complet ne transite jamais par l'API, seul un
# extrait court est construit après coup sur la page courante.
# ---------------------------------------------------------------------------


def _regex(pattern: str) -> dict[str, Any]:
    """Filtre regex insensible à la casse (motif déjà échappé)."""
    return {"$regex": pattern, "$options": "i"}


def _as_string(expr: Any) -> Any:
    """Expression aggregation → chaîne, sans jamais lever d'erreur.

    Tableaux joints par espace, objets → "", nul/absent → "".
    """
    joined = {
        "$reduce": {
            "input": expr,
            "initialValue": "",
            "in": {
                "$concat": [
                    "$$value",
                    " ",
                    {"$convert": {"input": "$$this", "to": "string",
                                  "onError": ""}},
                ]
            },
        }
    }
    return {
        "$ifNull": [
            {"$cond": [
                {"$isArray": expr},
                joined,
                {"$cond": [
                    {"$eq": [{"$type": expr}, "object"]},
                    "",
                    {"$convert": {"input": expr, "to": "string",
                                  "onError": ""}},
                ]},
            ]},
            "",
        ]
    }


def _contains(expr: Any, pattern: str) -> dict[str, Any]:
    """``$regexMatch`` insensible à la casse sur l'expression en texte."""
    return {
        "$regexMatch": {
            "input": _as_string(expr),
            "regex": pattern,
            "options": "i",
        }
    }


def _dict_values_contain(field: str, pattern: str) -> dict[str, Any]:
    """``$expr`` : au moins une valeur du sous-objet ``field`` correspond."""
    return {
        "$anyElementTrue": {
            "$map": {
                "input": {"$objectToArray": {"$ifNull": [f"${field}", {}]}},
                "as": "kv",
                "in": _contains("$$kv.v", pattern),
            }
        }
    }


def _search_or_clauses(pattern: str) -> list[dict[str, Any]]:
    """Clauses ``$or`` d'une requête ``q`` (après lookups).

    Couvre : titre, description, valeurs de metadata, nom de fichier de
    la version courante, texte extrait / résumé / mots-clés / entités de
    l'analyse de la version courante.
    """
    clauses: list[dict[str, Any]] = [
        {"titre": _regex(pattern)},
        {"description": _regex(pattern)},
        {"$expr": _dict_values_contain("metadata", pattern)},
        {"version_courante.filename": _regex(pattern)},
        {"analyse.texte_extrait": _regex(pattern)},
        {"analyse.resume": _regex(pattern)},
        {"analyse.mots_cles": _regex(pattern)},
    ]
    for key in ANALYSIS_ENTITY_KEYS:
        clauses.append({f"analyse.entites.{key}": _regex(pattern)})
    return clauses


def _first(path: str, default: Any) -> dict[str, Any]:
    """Première valeur d'un champ issu d'un ``$lookup`` (tableau 0/1)."""
    return {"$ifNull": [{"$first": {"$ifNull": [path, []]}}, default]}


def _score_expr(pattern: str) -> dict[str, Any]:
    """Score de pertinence déterministe (somme de poids).

    titre 5 · nom de fichier 4 · description 3 · texte extrait 3 ·
    résumé 2 · mots-clés 2 · metadata 2 · entités 1 (par famille).
    """
    def weighted(expr: Any, weight: int) -> dict[str, Any]:
        return {"$cond": [_contains(expr, pattern), weight, 0]}

    def array_weighted(expr: Any, weight: int) -> dict[str, Any]:
        return {
            "$cond": [
                {
                    "$anyElementTrue": {
                        "$map": {
                            "input": {"$ifNull": [expr, []]},
                            "as": "item",
                            "in": _contains("$$item", pattern),
                        }
                    }
                },
                weight,
                0,
            ]
        }

    def dict_weighted(path: str, weight: int) -> dict[str, Any]:
        return {
            "$cond": [
                {
                    "$anyElementTrue": {
                        "$map": {
                            "input": {
                                "$objectToArray": {"$ifNull": [path, {}]}
                            },
                            "as": "kv",
                            "in": _contains("$$kv.v", pattern),
                        }
                    }
                },
                weight,
                0,
            ]
        }

    entities_total = {
        "$add": [
            array_weighted(_first(f"$analyse.entites.{key}", []), 1)
            for key in ANALYSIS_ENTITY_KEYS
        ]
    }
    return {
        "$add": [
            weighted("$titre", 5),
            weighted(_first("$version_courante.filename", ""), 4),
            weighted("$description", 3),
            weighted(_first("$analyse.texte_extrait", ""), 3),
            dict_weighted("$metadata", 2),
            weighted(_first("$analyse.resume", ""), 2),
            array_weighted(_first("$analyse.mots_cles", []), 2),
            entities_total,
        ]
    }


def current_file_lookup() -> dict[str, Any]:
    """``$lookup`` de la version courante du document (0 ou 1)."""
    return {
        "$lookup": {
            "from": VERSIONS_COLLECTION,
            "let": {"doc_id": "$_id", "doc_version": "$current_version"},
            "pipeline": [
                {"$match": {"$expr": {"$and": [
                    {"$eq": ["$document_id", "$$doc_id"]},
                    {"$eq": ["$version", "$$doc_version"]},
                ]}}},
                {"$project": {
                    "_id": 1,
                    "document_id": 1,
                    "version": 1,
                    "file_id": 1,
                    "filename": 1,
                    "content_type": 1,
                    "size": 1,
                    "sha256": 1,
                    "commentaire": 1,
                    "uploaded_by": 1,
                    "date_creation": 1,
                }},
            ],
            "as": "version_courante",
        }
    }


def current_analysis_lookup() -> list[dict[str, Any]]:
    """Analyse historique ou résultat automatique publié pour la version courante."""
    from app.modules.analysis.processing import RESULTS_COLLECTION

    return [{
        "$lookup": {
            "from": ANALYSES_COLLECTION,
            "let": {"doc_id": "$_id", "doc_version": "$current_version"},
            "pipeline": [
                {"$match": {"$expr": {"$and": [
                    {"$eq": ["$document_id", "$$doc_id"]},
                    {"$eq": ["$version", "$$doc_version"]},
                ]}}},
                {"$project": {
                    "_id": 0,
                    "statut": 1,
                    "texte_extrait": 1,
                    "resume": 1,
                    "mots_cles": 1,
                    "entites": 1,
                }},
            ],
            "as": "analyse",
        }
    }, {
        "$lookup": {
            "from": RESULTS_COLLECTION,
            "let": {"result_id": "$processing.result_id"},
            "pipeline": [
                {"$match": {"$expr": {"$eq": ["$_id", "$$result_id"]}}},
                {"$project": {
                    "_id": 0, "statut": 1, "texte_extrait": 1,
                    "resume": 1, "mots_cles": 1, "entites": 1,
                }},
            ],
            "as": "_published_analysis",
        }
    }, {
        "$set": {
            "analyse": {"$cond": [
                {"$eq": ["$processing.version", "$current_version"]},
                {"$cond": [
                    {"$gt": [{"$size": "$_published_analysis"}, 0]},
                    "$_published_analysis",
                    [{"statut": "$processing.state"}],
                ]},
                "$analyse",
            ]},
        }
    }, {"$unset": "_published_analysis"}]


class DocumentDAO:
    """Accès aux données des documents."""

    def __init__(self, db: Database):
        self._db = db

    @property
    def collection(self):
        return self._db[DOCUMENTS_COLLECTION]

    def create(self, doc: dict[str, Any]) -> dict[str, Any]:
        """Insère un document (peut lever DuplicateKeyError)."""
        result = self.collection.insert_one(doc)
        if "_id" not in doc and result is not None:
            doc["_id"] = getattr(result, "inserted_id", None)
        return doc

    def find_by_id(self, document_id: Any) -> Optional[dict[str, Any]]:
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        return self.collection.find_one({"_id": oid})

    def _build_filter(
        self,
        owner_id: Optional[str] = None,
        category_id: Optional[str] = None,
        include_deleted: bool = False,
        search: Optional[str] = None,
        search_version_ids: Optional[list] = None,
    ) -> dict[str, Any]:
        query: dict[str, Any] = {}
        if not include_deleted:
            query["statut"] = STATUT_ACTIF
        if owner_id:
            query["owner_id"] = owner_id
        if category_id:
            query["category_id"] = category_id
        if search:
            pattern = {"$regex": re.escape(search), "$options": "i"}
            clauses: list[dict[str, Any]] = [{"titre": pattern}]
            if search_version_ids is not None:
                clauses.append({"_id": {"$in": search_version_ids}})
            query["$or"] = clauses
        return query

    def list(
        self,
        skip: int = 0,
        limit: int = 20,
        owner_id: Optional[str] = None,
        category_id: Optional[str] = None,
        include_deleted: bool = False,
        search: Optional[str] = None,
        search_version_ids: Optional[list] = None,
    ) -> list[dict[str, Any]]:
        """Liste paginée, tri stable (date_creation décroissante, _id)."""
        return list(
            self.collection.find(
                self._build_filter(
                    owner_id,
                    category_id,
                    include_deleted,
                    search,
                    search_version_ids,
                ),
                skip=skip,
                limit=limit,
                sort=[
                    ("date_creation", DESCENDING),
                    ("_id", DESCENDING),
                ],
            )
        )

    def count(
        self,
        owner_id: Optional[str] = None,
        category_id: Optional[str] = None,
        include_deleted: bool = False,
        search: Optional[str] = None,
        search_version_ids: Optional[list] = None,
    ) -> int:
        return self.collection.count_documents(
            self._build_filter(
                owner_id,
                category_id,
                include_deleted,
                search,
                search_version_ids,
            )
        )

    def search(
        self,
        base_filter: dict[str, Any],
        q: Optional[str] = None,
        statut_analyse: Optional[str] = None,
        sort: str = "date_creation",
        order: Optional[str] = None,
        skip: int = 0,
        limit: int = 20,
    ) -> "tuple[list[dict[str, Any]], int]":
        """Recherche avancée paginée (une seule agrégation ``$facet``).

        - ``base_filter`` : propriété/statuts/filtres construits par le
          service (jamais de requête brute côté routeur).
        - ``q`` : correspondances sur les champs du document, le nom de
          fichier de la version courante et l'analyse de la version
          courante ; tri par pertinence déterministe (score, date, _id).
        - sans ``q`` : tri ``sort`` (``date_creation`` ou ``titre``) avec
          tie-breaks stables (_id en dernier) — jamais d'ordre unstable.
        - ``statut_analyse`` : filtre sur le statut de l'analyse de la
          version courante.

        Retourne ``(documents, total)`` ; les documents portent les
        champs temporaires ``version_courante`` et ``analyse`` (projetés
        uniquement pour l'extrait et le fichier courant).
        """
        pipeline: list[dict[str, Any]] = [{"$match": dict(base_filter or {})}]
        pipeline.append(current_file_lookup())
        pipeline.extend(current_analysis_lookup())
        if statut_analyse:
            pipeline.append({"$match": {"analyse.statut": statut_analyse}})

        if q:
            pattern = re.escape(q)
            pipeline.append({"$match": {"$or": _search_or_clauses(pattern)}})
            pipeline.append(
                {"$addFields": {"_relevance": _score_expr(pattern)}}
            )
            # $sort en agrégation exige un document (ordre = ordre d'insertion).
            sort_spec = {
                "_relevance": DESCENDING,
                "date_creation": DESCENDING,
                "_id": DESCENDING,
            }
        elif sort == "titre":
            direction = ASCENDING if (order or "asc") == "asc" else DESCENDING
            sort_spec = {
                "titre": direction,
                "date_creation": DESCENDING,
                "_id": DESCENDING,
            }
        else:
            direction = DESCENDING if (order or "desc") == "desc" else ASCENDING
            sort_spec = {
                "date_creation": direction,
                "_id": direction,
            }

        pipeline.append({"$sort": sort_spec})
        pipeline.append({
            "$facet": {
                "items": [
                    {"$skip": max(0, skip)},
                    {"$limit": max(1, limit)},
                ],
                "total": [{"$count": "count"}],
            }
        })
        result = list(self.collection.aggregate(pipeline))
        if not result:
            return [], 0
        facet = result[0]
        total_rows = facet.get("total") or []
        total = int(total_rows[0]["count"]) if total_rows else 0
        return list(facet.get("items") or []), total

    def update(
        self, document_id: Any, fields: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        self.collection.update_one({"_id": oid}, {"$set": fields})
        return self.collection.find_one({"_id": oid})

    def update_if_no_pending(
        self,
        document_id: Any,
        fields: dict[str, Any],
        extra_filter: Optional[dict[str, Any]] = None,
        *,
        increment: Optional[dict[str, int]] = None,
    ) -> Optional[dict[str, Any]]:
        """Écriture atomique conditionnée à l'absence de pending history.

        Compare-and-swap : le filtre exige qu'aucun
        ``_pending_history_event`` n'existe ; un écrivain concurrent
        perd la course (retour ``None``, rien n'est écrit) au lieu
        d'écraser l'événement en attente d'un autre écrivain.

        ``extra_filter`` (optionnel) est ajouté au filtre : la validation
        l'utilise pour n'appliquer l'état cible qu'une seule fois
        (idempotence face à une écriture concurrente).
        """
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        query: dict[str, Any] = {
            "_id": oid,
            "_pending_history_event": {"$exists": False},
        }
        if extra_filter:
            query.update(extra_filter)
        update = {"$set": fields}
        if increment:
            update["$inc"] = increment
        result = self.collection.update_one(query, update)
        if getattr(result, "matched_count", 1) == 0:
            return None
        return self.collection.find_one({"_id": oid})

    def update_if_run(
        self,
        document_id: Any,
        fields: dict[str, Any],
        run_id: Optional[str],
        expected_revision: Optional[int] = None,
        claim_token: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Écriture conditionnée au run d'analyse courant du document.

        Le filtre exige ``last_analysis_run_id == run_id`` : si une
        analyse plus récente a été persistée entre la lecture de la
        suggestion et la décision, rien n'est écrit (retour ``None``).
        Avec ``expected_revision``, le filtre exige aussi la révision
        metadata lue par l'appelant (les documents hérités sans champ
        valent 0) ; l'écriture incrémente atomiquement la révision,
        donc une correction manuelle concurrente fait échouer
        l'application au lieu d'être écrasée (anti lost-update).
        Avec ``claim_token``, on vérifie le token de frappe pour éliminer
        les auteurs remplacés (un autre utilisateur a repris le claim
        après TTL expiration).
        """
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        filt: dict[str, Any] = {
            "_id": oid,
            "last_analysis_run_id": run_id,
            "validation_status": {"$ne": "validated"},
        }
        if claim_token is not None:
            filt["last_claim_token"] = claim_token
        update: dict[str, Any] = {"$set": fields}
        if expected_revision is not None:
            filt.update(_revision_filter(expected_revision))
            update["$inc"] = {"metadata_revision": 1}
        result = self.collection.update_one(filt, update)
        if getattr(result, "matched_count", 1) == 0:
            return None
        return self.collection.find_one({"_id": oid})

    def update_metadata_if_current(
        self,
        document_id: Any,
        metadata: dict[str, Any],
        run_id: Optional[str] = None,
        expected_revision: Optional[int] = None,
        claim_token: Optional[str] = None,
        review_fields: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        """Écriture metadata conditionnée (acceptation par champ).

        Filtres atomiques combinés : run courant (si fourni), révision
        metadata attendue (si fournie), et jamais sur un document
        définitivement validé (``validation_status != validated``, les
        hérités sans champ matchent). Incrémente la révision.
        Avec ``claim_token``, on vérifie le token de frappe pour éliminer
        les auteurs remplacés. Retour ``None`` si une condition a changé
        entre lecture et écriture — rien n'est écrit.
        """
        from datetime import datetime, timezone

        oid = _to_object_id(document_id)
        if oid is None:
            return None
        filt: dict[str, Any] = {
            "_id": oid,
            "validation_status": {"$ne": "validated"},
        }
        if run_id:
            filt["last_analysis_run_id"] = run_id
        if claim_token is not None:
            filt["last_claim_token"] = claim_token
        if expected_revision is not None:
            filt.update(_revision_filter(expected_revision))
        result = self.collection.update_one(
            filt,
            {
                "$set": {
                    "metadata": metadata,
                    **(review_fields or {}),
                    "date_modification": datetime.now(timezone.utc),
                },
                "$inc": {"metadata_revision": 1},
            },
        )
        if getattr(result, "matched_count", 1) == 0:
            return None
        return self.collection.find_one({"_id": oid})

    def soft_delete(
        self,
        document_id: Any,
        deleted_at: Any,
        deleted_by: Optional[str],
        date_modification: Any,
        pending_history_event: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        """Suppression logique : statut=supprime, le document reste en base.

        ``pending_history_event`` (optionnel) est écrit dans le même
        ``$set`` atomique que la suppression elle-même.
        """
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        set_fields: dict[str, Any] = {
            "statut": STATUT_SUPPRIME,
            "deleted_at": deleted_at,
            "deleted_by": deleted_by,
            "date_modification": date_modification,
        }
        if pending_history_event is not None:
            set_fields["_pending_history_event"] = pending_history_event
        self.collection.update_one({"_id": oid}, {"$set": set_fields})
        return self.collection.find_one({"_id": oid})

    def delete(self, document_id: Any) -> None:
        """Suppression physique (compensation d'erreur uniquement)."""
        oid = _to_object_id(document_id)
        if oid is None:
            return
        self.collection.delete_one({"_id": oid})


class DocumentVersionDAO:
    """Accès aux données des versions de documents."""

    def __init__(self, db: Database):
        self._db = db

    @property
    def collection(self):
        return self._db[VERSIONS_COLLECTION]

    def create(self, doc: dict[str, Any]) -> dict[str, Any]:
        """Insère une version (index unique document_id + version)."""
        result = self.collection.insert_one(doc)
        if "_id" not in doc and result is not None:
            doc["_id"] = getattr(result, "inserted_id", None)
        return doc

    def find(
        self, document_id: Any, version: int
    ) -> Optional[dict[str, Any]]:
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        return self.collection.find_one(
            {"document_id": oid, "version": int(version)}
        )

    def find_many(
        self, pairs: list[tuple[Any, int]]
    ) -> list[dict[str, Any]]:
        """Versions courantes de plusieurs documents en une requête.

        ``pairs`` : liste de couples ``(document_id, version)``.
        """
        clauses = []
        for document_id, version in pairs:
            oid = _to_object_id(document_id)
            if oid is None:
                continue
            clauses.append(
                {"document_id": oid, "version": int(version)}
            )
        if not clauses:
            return []
        if len(clauses) == 1:
            document = self.collection.find_one(clauses[0])
            return [document] if document else []
        return list(self.collection.find({"$or": clauses}))

    def list_by_document(
        self, document_id: Any, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Historique : de la version la plus récente à la plus ancienne."""
        oid = _to_object_id(document_id)
        if oid is None:
            return []
        return list(
            self.collection.find(
                {"document_id": oid},
                sort=[("version", DESCENDING)],
                limit=limit,
            )
        )

    def document_ids_matching_filename(
        self, pattern: dict[str, Any]
    ) -> list:
        """Ids des documents dont une version correspond au nom de fichier."""
        return self.collection.distinct("document_id", {"filename": pattern})

    def delete(self, version_id: Any) -> None:
        """Suppression physique (compensation d'erreur uniquement)."""
        oid = _to_object_id(version_id)
        if oid is None:
            return
        self.collection.delete_one({"_id": oid})
