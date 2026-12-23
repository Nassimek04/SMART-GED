"""Vérification réelle Member 2 sur une base MongoDB temporaire jetable.

Crée puis supprime UNIQUEMENT la base ``smart_ged_verify_member2_tmp``
(jamais ``smart_ged``) et exerce la vraie pile (FastAPI + services +
DAO MongoDB) : recherche dans le texte extrait, statistiques,
historique, validation et isolation entre deux GED_USER et un ADMIN.

Usage (depuis la racine du dépôt) :
    backend\\.venv\\Scripts\\python.exe backend\\scripts\\verify_member2_mongo.py

Aucun secret n'est affiché ; la base temporaire est supprimée en
``finally`` et son absence est vérifiée avant la sortie.
"""

import os
import sys
from datetime import datetime, timedelta, timezone

# Base temporaire dédiée : positionnée AVANT tout import de l'application
# (la variable d'environnement prime sur backend/.env pour DATABASE_NAME).
TEMP_DB_NAME = "smart_ged_verify_member2_tmp"
assert TEMP_DB_NAME != "smart_ged" and "verify" in TEMP_DB_NAME
os.environ["DATABASE_NAME"] = TEMP_DB_NAME

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)

from bson import ObjectId  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.database import (  # noqa: E402
    close_database,
    get_database,
)
from app.main import app  # noqa: E402
from app.modules.auth.dependencies import get_current_user  # noqa: E402
from app.modules.users.model import Admin, GedUser  # noqa: E402

GED1_ID = "507f1f77bcf86cd7994390a1"
GED2_ID = "507f1f77bcf86cd7994390a2"
ADMIN_ID = "507f1f77bcf86cd7994390a3"
CAT_ID = ObjectId("507f1f77bcf86cd799439099")

D1 = ObjectId("507f1f77bcf86cd7994390d1")
D2 = ObjectId("507f1f77bcf86cd7994390d2")
D3 = ObjectId("507f1f77bcf86cd7994390d3")
D4 = ObjectId("507f1f77bcf86cd7994390d4")
D5 = ObjectId("507f1f77bcf86cd7994390d5")
D6 = ObjectId("507f1f77bcf86cd7994390d6")

SHARED_TOKEN = "PARTAGETOKEN8492"
GED1_TOKEN = "GEDUNTOKEN7311"

GED1 = GedUser(
    id=GED1_ID, nom="Un", prenom="GED",
    email="ged1@verify.example.com",
)
GED2 = GedUser(
    id=GED2_ID, nom="Deux", prenom="GED",
    email="ged2@verify.example.com",
)
ADMIN = Admin(
    id=ADMIN_ID, nom="Admin", prenom="Verify",
    email="admin@verify.example.com",
)

CHECKS = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    status = "OK " if condition else "ÉCHEC"
    print(f"[{status}] {label}" + (f" — {detail}" if detail else ""))
    assert condition, f"{label} {detail}"


def as_user(client: TestClient, user) -> None:
    app.dependency_overrides[get_current_user] = lambda: user


def seed(db) -> None:
    now = datetime.now(timezone.utc)
    db["categories"].insert_one(
        {
            "_id": CAT_ID,
            "nom": "Facture",
            "nom_normalise": "facture",
            "description": None,
            "couleur": None,
            "icone": None,
            "champs": [
                {"nom": "numero", "libelle": "Numéro", "type": "texte",
                 "requis": True, "options": []},
                {"nom": "montant", "libelle": "Montant",
                 "type": "nombre", "requis": False, "options": []},
            ],
            "actif": True,
            "date_creation": now,
            "date_modification": now,
            "created_by": ADMIN_ID,
            "updated_by": None,
        }
    )

    def doc(_id, owner, titre, *, statut="actif", validation="pending",
            legacy=False, category=str(CAT_ID), metadata=None,
            verification="complet", created=None, deleted=False):
        row = {
            "_id": _id,
            "titre": titre,
            "description": f"Description {titre}",
            "category_id": category,
            "owner_id": owner,
            "metadata": metadata if metadata is not None else {"numero": "F-1"},
            "statut": statut,
            "statut_verification": verification,
            "current_version": 1,
            "date_creation": created or now,
            "date_modification": now,
            "created_by": owner,
            "updated_by": None,
            "deleted_at": (now if deleted else None),
            "deleted_by": (owner if deleted else None),
        }
        if not legacy:
            row["validation_status"] = validation
            row["validated_by"] = None
            row["validated_at"] = None
            row["rejection_reason"] = None
        return row

    def version(doc_id, filename, size):
        return {
            "_id": ObjectId(),
            "document_id": doc_id,
            "version": 1,
            "file_id": ObjectId(),
            "filename": filename,
            "content_type": "application/pdf",
            "size": size,
            "sha256": "a" * 64,
            "commentaire": None,
            "uploaded_by": GED1_ID,
            "date_creation": now,
        }

    def analysis(doc_id, statut, text):
        return {
            "_id": ObjectId(),
            "document_id": doc_id,
            "version": 1,
            "file_id": ObjectId(),
            "statut": statut,
            "texte_extrait": text,
            "resume": f"Résumé {SHARED_TOKEN}",
            "mots_cles": ["facture", "fournisseur"],
            "entites": {
                "dates": ["2024-03-15"],
                "montants": ["100 MAD"],
                "emails": [],
                "telephones": [],
                "numeros": ["F-1"],
                "pourcentages": [],
            },
            "date_creation": now,
            "date_modification": now,
        }

    db["documents"].insert_many(
        [
            doc(D1, GED1_ID, "Facture fournisseur Alpha"),
            doc(D2, GED1_ID, "Contrat ancien legacy", legacy=True,
                category=None, metadata={}),
            doc(D3, GED2_ID, "Document GED deux", validation="rejected",
                metadata={"numero": "F-3"}),
            doc(D4, GED1_ID, "Document supprime", statut="supprime",
                validation="validated", created=now - timedelta(days=40),
                deleted=True),
        ]
    )
    db["document_versions"].insert_many(
        [
            version(D1, "facture-alpha.pdf", 1000),
            version(D2, "contrat-legacy.pdf", 2000),
            version(D3, "document-ged2.pdf", 3000),
            version(D4, "supprime.pdf", 4000),
        ]
    )
    db["document_analyses"].insert_many(
        [
            analysis(
                D1, "completed",
                f"Texte extrait complet {SHARED_TOKEN} et {GED1_TOKEN} "
                f"avec du contenu autour pour l extrait.",
            ),
            analysis(D3, "completed", f"Autre texte {SHARED_TOKEN} ici."),
            analysis(D4, "partial", "Texte du document supprime."),
        ]
    )

    def event(doc_id, action, actor, when, **extra):
        row = {
            "event_id": f"seed-{doc_id}-{action}-{actor}",
            "document_id": doc_id,
            "document_version": 1,
            "actor_id": actor,
            "action": action,
            "outcome": "success",
            "extras": {},
            "date_creation": when,
        }
        row.update(extra)
        return row

    db["document_history_events"].insert_many(
        [
            event(D1, "imported", GED1_ID, now - timedelta(days=2)),
            event(D2, "metadata_updated", GED1_ID, now - timedelta(days=1)),
            event(D3, "imported", GED2_ID, now - timedelta(hours=1)),
        ]
    )


def run_checks(client: TestClient, db) -> None:
    # -- Recherche dans le texte extrait + isolation ------------------------
    as_user(client, GED1)
    r = client.get(
        "/api/v1/documents/search", params={"q": SHARED_TOKEN}
    )
    check("recherche GED1 dans texte extrait : 200", r.status_code == 200,
          f"status={r.status_code}")
    body = r.json()
    check("GED1 ne trouve que son document (même token partagé)",
          body["total"] == 1 and body["items"][0]["id"] == str(D1),
          f"total={body['total']}")
    check("extrait renvoyé autour de la correspondance",
          SHARED_TOKEN in (body["items"][0].get("extrait") or ""),
          f"extrait={body['items'][0].get('extrait')!r:.80}")

    as_user(client, GED2)
    body = client.get(
        "/api/v1/documents/search", params={"q": SHARED_TOKEN}
    ).json()
    check("GED2 ne trouve que son document",
          body["total"] == 1 and body["items"][0]["id"] == str(D3),
          f"total={body['total']}")

    as_user(client, GED1)
    body = client.get(
        "/api/v1/documents/search", params={"q": GED1_TOKEN}
    ).json()
    check("token propre à GED1 visible par GED1", body["total"] == 1)

    as_user(client, GED2)
    body = client.get(
        "/api/v1/documents/search", params={"q": GED1_TOKEN}
    ).json()
    check("token de GED1 invisible pour GED2", body["total"] == 0,
          f"total={body['total']}")

    as_user(client, ADMIN)
    body = client.get(
        "/api/v1/documents/search", params={"q": SHARED_TOKEN}
    ).json()
    check("ADMIN trouve les deux documents au même token",
          body["total"] == 2, f"total={body['total']}")

    # Ancien document sans validation_status = pending.
    as_user(client, ADMIN)
    body = client.get(
        "/api/v1/documents/search",
        params={"statut_validation": "pending"},
    ).json()
    ids = {item["id"] for item in body["items"]}
    check("pending inclut le document legacy sans champ",
          str(D2) in ids and str(D1) in ids, f"ids={sorted(ids)}")

    # -- Statistiques ---------------------------------------------------------
    as_user(client, GED1)
    stats = client.get("/api/v1/dashboard/stats").json()
    check("stats GED1 : périmètre mes_documents",
          stats["perimetre"] == "mes_documents")
    check("stats GED1 : 2 documents actifs, supprimés masqués",
          stats["total_documents"] == 2
          and stats["documents_actifs"] == 2
          and stats["documents_supprimes"] is None,
          f"total={stats['total_documents']}")
    check("stats GED1 : validation pending=2 (legacy inclus)",
          stats["par_statut_validation"]
          == {"pending": 2, "validated": 0, "rejected": 0},
          f"{stats['par_statut_validation']}")
    check("stats GED1 : analyse completed=1 sans_analyse=1",
          stats["par_statut_analyse"]["completed"] == 1
          and stats["par_statut_analyse"]["sans_analyse"] == 1
          and stats["documents_sans_analyse"] == 1)
    check("stats GED1 : taille des versions courantes",
          stats["taille_totale_octets"] == 3000,
          f"taille={stats['taille_totale_octets']}")
    cats = {c["nom"]: c["count"] for c in stats["par_categorie"]}
    check("stats GED1 : catégories Facture=1 Sans catégorie=1",
          cats == {"Facture": 1, "Sans catégorie": 1}, f"{cats}")
    actions = {e["action"] for e in stats["activite_recente"]}
    check("stats GED1 : activité limitée à ses documents",
          actions == {"imported", "metadata_updated"}, f"{actions}")
    current_month = datetime.now(timezone.utc).strftime("%Y-%m")
    uploads = {m["mois"]: m["count"] for m in stats["uploads_par_mois"]}
    check("stats GED1 : uploads du mois courant = 2",
          len(stats["uploads_par_mois"]) == 12
          and uploads.get(current_month) == 2)

    as_user(client, ADMIN)
    stats = client.get("/api/v1/dashboard/stats").json()
    check("stats ADMIN : global avec supprimés",
          stats["perimetre"] == "global"
          and stats["total_documents"] == 4
          and stats["documents_actifs"] == 3
          and stats["documents_supprimes"] == 1,
          f"total={stats['total_documents']}")
    check("stats ADMIN : taille totale 10000",
          stats["taille_totale_octets"] == 10000)
    check("stats ADMIN : validation pending=2 validated=1 rejected=1",
          stats["par_statut_validation"]
          == {"pending": 2, "validated": 1, "rejected": 1})

    # -- Historique -----------------------------------------------------------
    as_user(client, GED2)
    r = client.get(f"/api/v1/documents/{D1}/history")
    check("historique cross-user GED2 -> 404", r.status_code == 404,
          f"status={r.status_code}")

    as_user(client, GED1)
    r = client.get(f"/api/v1/documents/{D1}/history")
    check("historique propriétaire -> 200 avec événement seed",
          r.status_code == 200 and r.json()["total"] == 1
          and r.json()["items"][0]["action"] == "imported",
          f"total={r.json().get('total') if r.status_code == 200 else r.status_code}")

    # -- Validation -----------------------------------------------------------
    as_user(client, GED2)
    r = client.post(f"/api/v1/documents/{D1}/validate")
    check("validation cross-user GED2 -> 404", r.status_code == 404)

    as_user(client, GED1)
    r = client.post(f"/api/v1/documents/{D1}/validate")
    check("validation propriétaire -> 200 validated",
          r.status_code == 200
          and r.json()["validation_status"] == "validated"
          and r.json()["changed"] is True,
          f"status={r.status_code} {r.text[:120]}")
    r = client.post(f"/api/v1/documents/{D1}/validate")
    check("double validation idempotente (changed=false)",
          r.status_code == 200 and r.json()["changed"] is False)
    n_validated = db["document_history_events"].count_documents(
        {"document_id": D1, "action": "validated"}
    )
    check("un seul événement validated en base", n_validated == 1,
          f"count={n_validated}")

    r = client.post(
        f"/api/v1/documents/{D2}/reject", json={"motif": "   "}
    )
    check("rejet sans motif -> 422", r.status_code == 422,
          f"status={r.status_code}")
    r = client.post(
        f"/api/v1/documents/{D2}/reject",
        json={"motif": "  Document incomplet  "},
    )
    check("rejet avec motif (document legacy)",
          r.status_code == 200
          and r.json()["validation_status"] == "rejected"
          and r.json()["rejection_reason"] == "Document incomplet",
          f"status={r.status_code}")
    r = client.post(f"/api/v1/documents/{D2}/reopen")
    check("réouverture -> pending sans motif",
          r.status_code == 200
          and r.json()["validation_status"] == "pending"
          and r.json()["rejection_reason"] is None)

    as_user(client, ADMIN)
    r = client.post(f"/api/v1/documents/{D3}/validate")
    check("ADMIN valide le document d'un GED_USER",
          r.status_code == 200
          and r.json()["validation_status"] == "validated")
    r = client.post(f"/api/v1/documents/{D4}/validate")
    check("validation d'un document supprimé (ADMIN) -> 409",
          r.status_code == 409, f"status={r.status_code}")

    # Gardes 409/422 sur des documents ajoutés après les stats.
    now = datetime.now(timezone.utc)
    db["documents"].insert_one(
        {
            "_id": D5, "titre": "Vérification en cours",
            "description": None, "category_id": None,
            "owner_id": GED1_ID, "metadata": {}, "statut": "actif",
            "statut_verification": "incomplet",
            "validation_status": "pending",
            "current_version": 1,
            "date_creation": now, "date_modification": now,
            "created_by": GED1_ID,
        }
    )
    db["documents"].insert_one(
        {
            "_id": D6, "titre": "Champ obligatoire invalide",
            "description": None, "category_id": str(CAT_ID),
            "owner_id": GED1_ID, "metadata": {"numero": 123},
            "statut": "actif", "statut_verification": "corrige",
            "validation_status": "pending",
            "current_version": 1,
            "date_creation": now, "date_modification": now,
            "created_by": GED1_ID,
        }
    )
    as_user(client, GED1)
    r = client.post(f"/api/v1/documents/{D5}/validate")
    check("vérification non terminée -> 409", r.status_code == 409,
          f"status={r.status_code}")
    r = client.post(f"/api/v1/documents/{D6}/validate")
    check("champ obligatoire invalide -> 422", r.status_code == 422,
          f"status={r.status_code}")


def main() -> int:
    db = get_database()
    # Garde-fou absolu : la base utilisée par l'application EST la
    # temporaire dédiée, jamais la base réelle du projet.
    assert db.name == TEMP_DB_NAME, f"Base inattendue : {db.name!r}"
    assert db.name != "smart_ged"
    print(f"Base temporaire : {db.name} (supprimée en fin de vérification)")
    client = TestClient(app)
    try:
        db.client.drop_database(TEMP_DB_NAME)
        seed(db)
        run_checks(client, db)
    finally:
        app.dependency_overrides.clear()
        db.client.drop_database(TEMP_DB_NAME)
        names = db.client.list_database_names()
        assert TEMP_DB_NAME not in names, "Nettoyage MongoDB incomplet !"
        close_database()
        print(
            f"Nettoyage confirme : {TEMP_DB_NAME} absente de "
            f"list_database_names() ({len(names)} base(s) restante(s))."
        )
    print(f"Vérification MongoDB Member 2 : {CHECKS} contrôles réussis.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
