"""Tests pour documents/service.py (service + DAO + GridFS mockés)."""

import asyncio
import hashlib
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from bson import ObjectId
from gridfs.errors import GridFSError, NoFile
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from app.modules.categories.model import Category
from app.modules.documents.exceptions import (
    DocumentFieldInvalidError,
    DocumentNotFoundError,
    DocumentVerificationError,
    DocumentValidationError,
    DocumentVersionNotFoundError,
    FileTooLargeError,
    GridFSOperationError,
    InvalidFileError,
    MetadataValidationError,
    UnsupportedFileTypeError,
    VersionConflictError,
)
from app.modules.documents.model import MAX_FILE_SIZE
from app.modules.documents.schema import DocumentUpdate
from app.modules.documents.service import DocumentService


VALID_ID = "507f1f77bcf86cd799439011"
OTHER_ID = "507f1f77bcf86cd799439012"


# ---------------------------------------------------------------------------
# Fakes (GridFS + UploadFile) : aucune vraie base ni fichier disque
# ---------------------------------------------------------------------------

class FakeUploadFile:
    """UploadFile compatible (read async) sans disque."""

    def __init__(
        self,
        content: bytes = b"%PDF-1.4 contenu",
        filename: str = "facture.pdf",
        content_type: str | None = "application/pdf",
        infinite: bool = False,
    ):
        self._content = content
        self._pos = 0
        self.filename = filename
        self.content_type = content_type
        self._infinite = infinite

    async def read(self, size: int = -1) -> bytes:
        if self._infinite:
            # Jamais de fin : simule un flux qui dépasse la limite.
            return b"x" * max(size, 1)
        if size is None or size < 0:
            chunk = self._content[self._pos:]
            self._pos = len(self._content)
            return chunk
        chunk = self._content[self._pos:self._pos + size]
        self._pos += len(chunk)
        return chunk


class FakeGridIn:
    def __init__(self, store: dict, discard: bool = False, **kwargs):
        self._id = ObjectId()
        self._store = store
        self._discard = discard
        self._closed = False
        self._aborted = False
        self.filename = kwargs.get("filename")
        self.content_type = kwargs.get("content_type")
        store[self._id] = {
            "filename": self.filename,
            "content_type": self.content_type,
            "data": bytearray(),
        }

    def write(self, data: bytes) -> None:
        if self._closed:
            raise ValueError("closed")
        if not self._discard:
            self._store[self._id]["data"].extend(data)

    def close(self) -> None:
        self._closed = True

    def abort(self) -> None:
        self._aborted = True
        self._store.pop(self._id, None)


class FakeGridOut:
    def __init__(self, data: bytes):
        self._data = data
        self._pos = 0

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            chunk = self._data[self._pos:]
            self._pos = len(self._data)
            return chunk
        chunk = self._data[self._pos:self._pos + size]
        self._pos += len(chunk)
        return chunk


class FakeGridFS:
    def __init__(self, discard_writes: bool = False):
        self.files: dict[ObjectId, dict] = {}
        self.discard_writes = discard_writes
        self.fail_new_file = False
        self.fail_delete = False

    def new_file(self, **kwargs):
        if self.fail_new_file:
            raise GridFSError("panne GridFS")
        return FakeGridIn(
            self.files, discard=self.discard_writes, **kwargs
        )

    def get(self, file_id):
        if file_id not in self.files:
            raise NoFile(file_id)
        return FakeGridOut(bytes(self.files[file_id]["data"]))

    def delete(self, file_id):
        if self.fail_delete:
            raise GridFSError("panne delete")
        self.files.pop(file_id, None)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def env():
    db = MagicMock(spec=Database)
    store: dict = {}

    def getitem(name):
        if name not in store:
            store[name] = MagicMock(name=name)
        return store[name]

    db.__getitem__.side_effect = getitem
    fs = FakeGridFS()
    with patch(
        "app.modules.documents.service.get_database", return_value=db
    ), patch(
        "app.modules.documents.service.get_gridfs", return_value=fs
    ):
        versions_mock = store.setdefault(
            "document_versions", MagicMock()
        )
        # Par défaut : aucun document n'a de version (current_file=None).
        versions_mock.find_one.return_value = None
        yield SimpleNamespace(
            db=db,
            docs=store.setdefault("documents", MagicMock()),
            vers=versions_mock,
            cats=store.setdefault("categories", MagicMock()),
            fs=fs,
        )


def seed_document(
    env,
    owner_id="user-1",
    statut="actif",
    current_version=1,
    category_id=None,
    metadata=None,
    doc_id=VALID_ID,
    **overrides,
):
    doc = {
        "_id": ObjectId(doc_id),
        "titre": "Facture fournisseur",
        "description": None,
        "category_id": category_id,
        "owner_id": owner_id,
        "metadata": metadata or {},
        "statut": statut,
        "current_version": current_version,
        "date_creation": "2024-01-01T00:00:00Z",
        "date_modification": "2024-01-01T00:00:00Z",
        "created_by": owner_id,
        "updated_by": None,
        "deleted_at": None,
        "deleted_by": None,
    }
    doc.update(overrides)
    env.docs.find_one.return_value = doc
    return doc


def simulate_mongo_update(env, base_doc):
    """Mimique Mongo : ``update_one`` applique le $set sur les lectures."""
    applied: dict = {}

    def fake_update(query, update, *args, **kwargs):
        applied.update(update.get("$set", {}))

    def fake_find_one(*args, **kwargs):
        doc = dict(base_doc)
        doc.update(applied)
        return doc

    env.docs.update_one.side_effect = fake_update
    env.docs.find_one.side_effect = fake_find_one


def seed_version(
    env,
    version=1,
    content=b"%PDF-1.4 contenu",
    doc_id=VALID_ID,
    filename="facture.pdf",
    **overrides,
):
    row = {
        "_id": ObjectId(),
        "document_id": ObjectId(doc_id),
        "version": version,
        "file_id": ObjectId(),
        "filename": filename,
        "content_type": "application/pdf",
        "commentaire": None,
        "uploaded_by": "user-1",
        "date_creation": "2024-01-01T00:00:00Z",
    }
    row.update(overrides)
    if content is None:
        # Variante "version dont le fichier GridFS est absent".
        row["size"] = int(row.get("size", 0))
        row["sha256"] = row.get("sha256", "")
    else:
        row["size"] = len(content)
        row["sha256"] = hashlib.sha256(content).hexdigest()
        if "data" not in row:
            env.fs.files[row["file_id"]] = {
                "filename": filename,
                "content_type": row["content_type"],
                "data": bytearray(content),
            }

    def find_one(query, *args, **kwargs):
        if query.get("version") == version:
            return row
        return None

    env.vers.find_one.side_effect = find_one
    return row


def seed_category(env, **overrides):
    data = {
        "_id": ObjectId(),
        "nom": "Facture",
        "nom_normalise": "facture",
        "description": None,
        "couleur": None,
        "icone": None,
        "champs": [
            {
                "nom": "numero",
                "libelle": "Numéro",
                "type": "texte",
                "requis": True,
                "options": [],
            },
            {
                "nom": "montant",
                "libelle": "Montant",
                "type": "nombre",
                "requis": False,
                "options": [],
            },
            {
                "nom": "statut",
                "libelle": "Statut",
                "type": "liste",
                "requis": False,
                "options": ["Payée", "Impayée"],
            },
            {
                "nom": "date_facture",
                "libelle": "Date",
                "type": "date",
                "requis": False,
                "options": [],
            },
            {
                "nom": "archivée",
                "libelle": "Archivée",
                "type": "booleen",
                "requis": False,
                "options": [],
            },
        ],
        "actif": True,
        "date_creation": "2024-01-01T00:00:00Z",
        "date_modification": "2024-01-01T00:00:00Z",
        "created_by": None,
        "updated_by": None,
    }
    data.update(overrides)
    env.cats.find_one.return_value = data
    return data


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------

class TestUpload:
    def test_upload_creates_document_version_and_gridfs_file(self, env):
        env.docs.insert_one.return_value = MagicMock(
            inserted_id=ObjectId(VALID_ID)
        )
        env.vers.insert_one.return_value = MagicMock(
            inserted_id=ObjectId()
        )
        service = DocumentService()
        file = FakeUploadFile(
            content=b"%PDF-1.4 facture test",
            filename="facture.pdf",
            content_type="application/pdf",
        )

        response = run(
            service.upload_document(file=file, uploaded_by="user-1")
        )

        assert response.id == VALID_ID
        assert response.statut == "actif"
        assert response.current_version == 1
        # Titre par défaut : nom du fichier sans extension
        assert response.titre == "facture"
        assert response.owner_id == "user-1"

        version = response.current_file
        assert version.version == 1
        assert version.filename == "facture.pdf"
        assert version.content_type == "application/pdf"
        raw = b"%PDF-1.4 facture test"
        assert version.size == len(raw)
        assert version.sha256 == hashlib.sha256(raw).hexdigest()
        # Le fichier est bien dans GridFS
        assert len(env.fs.files) == 1
        stored = next(iter(env.fs.files.values()))
        assert bytes(stored["data"]) == raw

    def test_upload_uses_explicit_titre_and_metadata(self, env):
        env.docs.insert_one.return_value = MagicMock(
            inserted_id=ObjectId(VALID_ID)
        )
        env.vers.insert_one.return_value = MagicMock(
            inserted_id=ObjectId()
        )
        service = DocumentService()

        response = run(
            service.upload_document(
                file=FakeUploadFile(filename="note.txt",
                                    content_type="text/plain",
                                    content=b"hello"),
                titre="  Note de frais  ",
                description="  Desc  ",
                metadata={"projet": "PFA", "montants": [1, 2]},
                commentaire="premier dépôt",
                uploaded_by="user-1",
            )
        )

        assert response.titre == "Note de frais"
        assert response.description == "Desc"
        assert response.metadata == {"projet": "PFA", "montants": [1, 2]}
        assert response.current_file.commentaire == "premier dépôt"

    def test_empty_file_is_refused(self, env):
        service = DocumentService()

        with pytest.raises(InvalidFileError):
            run(
                service.upload_document(
                    file=FakeUploadFile(content=b""), uploaded_by="u"
                )
            )

        assert env.fs.files == {}
        env.docs.insert_one.assert_not_called()

    def test_too_large_file_is_refused(self, env):
        env.fs.discard_writes = True
        service = DocumentService()
        file = FakeUploadFile(content=b"", infinite=True)

        with pytest.raises(FileTooLargeError):
            run(service.upload_document(file=file, uploaded_by="u"))

        assert env.fs.files == {}
        env.docs.insert_one.assert_not_called()

    def test_disallowed_extension_returns_415(self, env):
        service = DocumentService()

        with pytest.raises(UnsupportedFileTypeError):
            run(
                service.upload_document(
                    file=FakeUploadFile(
                        filename="virus.exe",
                        content_type="application/octet-stream",
                        content=b"MZ",
                    ),
                    uploaded_by="u",
                )
            )

        env.docs.insert_one.assert_not_called()

    def test_content_type_inconsistent_with_extension(self, env):
        service = DocumentService()

        with pytest.raises(UnsupportedFileTypeError):
            run(
                service.upload_document(
                    file=FakeUploadFile(
                        filename="photo.png",
                        content_type="application/pdf",
                        content=b"x",
                    ),
                    uploaded_by="u",
                )
            )

        env.docs.insert_one.assert_not_called()

    def test_path_in_filename_is_refused(self, env):
        service = DocumentService()

        with pytest.raises(InvalidFileError):
            run(
                service.upload_document(
                    file=FakeUploadFile(filename="../../etc/passwd.txt"),
                    uploaded_by="u",
                )
            )

        env.docs.insert_one.assert_not_called()

    def test_gridfs_failure_creates_no_phantom_document(self, env):
        env.fs.fail_new_file = True
        service = DocumentService()

        with pytest.raises(GridFSOperationError):
            run(
                service.upload_document(
                    file=FakeUploadFile(), uploaded_by="u"
                )
            )

        env.docs.insert_one.assert_not_called()

    def test_mongo_failure_deletes_orphan_gridfs_file(self, env):
        env.docs.insert_one.side_effect = RuntimeError("mongo down")
        service = DocumentService()

        with pytest.raises(RuntimeError):
            run(
                service.upload_document(
                    file=FakeUploadFile(), uploaded_by="u"
                )
            )

        # Le fichier GridFS orphelin est supprimé
        assert env.fs.files == {}
        env.vers.insert_one.assert_not_called()

    def test_duplicate_version_cleans_document_and_file(self, env):
        env.docs.insert_one.return_value = MagicMock(
            inserted_id=ObjectId(VALID_ID)
        )
        env.vers.insert_one.side_effect = DuplicateKeyError("E11000")
        service = DocumentService()

        with pytest.raises(VersionConflictError):
            run(
                service.upload_document(
                    file=FakeUploadFile(), uploaded_by="u"
                )
            )

        env.docs.delete_one.assert_called_once()
        assert env.fs.files == {}


# ---------------------------------------------------------------------------
# Validation metadata par catégorie
# ---------------------------------------------------------------------------

class TestMetadataValidation:
    def test_missing_required_field(self, env):
        cat = seed_category(env)
        category = Category.from_mongo(cat)

        from app.modules.documents.service import (
            validate_metadata_for_category,
        )

        with pytest.raises(MetadataValidationError):
            validate_metadata_for_category({}, category)

    def test_wrong_type_nombre(self, env):
        cat = seed_category(env)
        category = Category.from_mongo(cat)

        from app.modules.documents.service import (
            validate_metadata_for_category,
        )

        with pytest.raises(MetadataValidationError):
            validate_metadata_for_category(
                {"numero": "F-1", "montant": "beaucoup"},
                category,
            )

    def test_bool_is_not_a_nombre(self, env):
        cat = seed_category(env)
        category = Category.from_mongo(cat)

        from app.modules.documents.service import (
            validate_metadata_for_category,
        )

        with pytest.raises(MetadataValidationError):
            validate_metadata_for_category(
                {"numero": "F-1", "montant": True}, category
            )

    def test_invalid_list_option(self, env):
        cat = seed_category(env)
        category = Category.from_mongo(cat)

        from app.modules.documents.service import (
            validate_metadata_for_category,
        )

        with pytest.raises(MetadataValidationError):
            validate_metadata_for_category(
                {"numero": "F-1", "statut": "Annulée"}, category
            )

    def test_unknown_key_rejected(self, env):
        cat = seed_category(env)
        category = Category.from_mongo(cat)

        from app.modules.documents.service import (
            validate_metadata_for_category,
        )

        with pytest.raises(MetadataValidationError):
            validate_metadata_for_category(
                {"numero": "F-1", "inconnu": "x"}, category
            )

    def test_invalid_date_rejected(self, env):
        cat = seed_category(env)
        category = Category.from_mongo(cat)

        from app.modules.documents.service import (
            validate_metadata_for_category,
        )

        with pytest.raises(MetadataValidationError):
            validate_metadata_for_category(
                {"numero": "F-1", "date_facture": "hier"}, category
            )

    def test_valid_metadata_accepted(self, env):
        cat = seed_category(env)
        category = Category.from_mongo(cat)

        from app.modules.documents.service import (
            validate_metadata_for_category,
        )

        result = validate_metadata_for_category(
            {
                "numero": "F-1",
                "montant": 12.5,
                "statut": "Payée",
                "date_facture": "2024-06-01",
                "archivée": False,
            },
            category,
        )
        assert result["numero"] == "F-1"
        assert result["montant"] == 12.5
        assert result["statut"] == "Payée"

    def test_free_metadata_rejects_nested_object(self, env):
        service = DocumentService()

        with pytest.raises(MetadataValidationError):
            service._validate_metadata({"a": {"b": 1}}, None)

    def test_free_metadata_accepts_scalars_and_lists(self, env):
        service = DocumentService()

        result = service._validate_metadata(
            {"a": "x", "b": 1, "c": True, "d": [1, "deux"]}, None
        )
        assert result == {"a": "x", "b": 1, "c": True, "d": [1, "deux"]}

    def test_upload_with_unknown_category_returns_404(self, env):
        env.cats.find_one.return_value = None
        service = DocumentService()

        from app.modules.categories.exceptions import (
            CategoryNotFoundError,
        )

        with pytest.raises(CategoryNotFoundError):
            run(
                service.upload_document(
                    file=FakeUploadFile(),
                    category_id=OTHER_ID,
                    metadata={"numero": "F-1"},
                    uploaded_by="u",
                )
            )

        env.docs.insert_one.assert_not_called()

    def test_upload_with_inactive_category_refused(self, env):
        seed_category(env, actif=False)
        service = DocumentService()

        from app.modules.categories.exceptions import (
            CategoryNotFoundError,
        )

        with pytest.raises(CategoryNotFoundError):
            run(
                service.upload_document(
                    file=FakeUploadFile(),
                    category_id=str(ObjectId()),
                    metadata={"numero": "F-1"},
                    uploaded_by="u",
                )
            )

        env.docs.insert_one.assert_not_called()

    def test_malformed_category_id_returns_validation_error(self, env):
        service = DocumentService()

        with pytest.raises(DocumentValidationError):
            run(
                service.upload_document(
                    file=FakeUploadFile(),
                    category_id="pas-un-id",
                    uploaded_by="u",
                )
            )

        env.docs.insert_one.assert_not_called()

    def test_upload_with_category_and_metadata(self, env):
        seed_category(env)
        env.docs.insert_one.return_value = MagicMock(
            inserted_id=ObjectId(VALID_ID)
        )
        env.vers.insert_one.return_value = MagicMock(
            inserted_id=ObjectId()
        )
        service = DocumentService()
        category_id = str(env.cats.find_one.return_value["_id"])

        response = run(
            service.upload_document(
                file=FakeUploadFile(),
                category_id=category_id,
                metadata={"numero": "F-42", "statut": "Payée"},
                uploaded_by="user-1",
            )
        )

        assert response.category_id == category_id
        assert response.metadata == {"numero": "F-42", "statut": "Payée"}
        inserted = env.docs.insert_one.call_args.args[0]
        assert inserted["category_id"] == category_id


# ---------------------------------------------------------------------------
# Propriété : GED_USER vs ADMIN
# ---------------------------------------------------------------------------

class TestOwnership:
    def test_detail_lifecycle_uses_only_the_current_version(self, env):
        doc = seed_document(env, current_version=2)
        analyses = env.db["document_analyses"]
        analyses.find.return_value = [
            {"document_id": doc["_id"], "version": 1, "statut": "failed"},
            {"document_id": doc["_id"], "version": 2, "statut": "processing"},
        ]

        result = DocumentService().get_document(VALID_ID, "user-1", False)

        assert result.lifecycle_status == "EN_COURS_TRAITEMENT"
        assert result.statut == "actif"
        assert analyses.find.call_args.args[0] == {
            "$or": [{"document_id": doc["_id"], "version": 2}],
        }

    def test_ged_user_sees_only_own_documents(self, env):
        seed_document(env, owner_id="user-1")
        service = DocumentService()

        with pytest.raises(DocumentNotFoundError):
            service.get_document(
                VALID_ID, viewer_id="ged-002", is_admin=False
            )

    def test_ged_user_gets_404_on_deleted_document(self, env):
        seed_document(env, owner_id="user-1", statut="supprime")
        service = DocumentService()

        with pytest.raises(DocumentNotFoundError):
            service.get_document(
                VALID_ID, viewer_id="user-1", is_admin=False
            )

    def test_admin_sees_everything(self, env):
        seed_document(env, owner_id="user-1", statut="supprime")
        service = DocumentService()

        response = service.get_document(
            VALID_ID, viewer_id="admin-1", is_admin=True
        )

        assert response.statut == "supprime"
        assert response.owner_id == "user-1"

    @pytest.mark.parametrize(
        "method",
        [
            "get",
            "update",
            "add_version",
            "list_versions",
            "restore",
            "delete",
            "download_current",
            "download_version",
        ],
    )
    def test_other_user_document_is_404_everywhere(self, env, method):
        seed_document(env, owner_id="user-1")
        seed_version(env)
        service = DocumentService()

        def call():
            if method == "get":
                return service.get_document(
                    VALID_ID, viewer_id="ged-002", is_admin=False
                )
            if method == "update":
                return service.update_document(
                    VALID_ID,
                    DocumentUpdate(titre="X"),
                    updated_by="ged-002",
                    viewer_id="ged-002",
                    is_admin=False,
                )
            if method == "add_version":
                return service.add_version(
                    VALID_ID,
                    file=FakeUploadFile(),
                    viewer_id="ged-002",
                    is_admin=False,
                )
            if method == "list_versions":
                return service.list_versions(
                    VALID_ID, viewer_id="ged-002", is_admin=False
                )
            if method == "restore":
                return service.restore_version(
                    VALID_ID,
                    1,
                    restored_by="ged-002",
                    viewer_id="ged-002",
                    is_admin=False,
                )
            if method == "delete":
                return service.delete_document(
                    VALID_ID,
                    deleted_by="ged-002",
                    viewer_id="ged-002",
                    is_admin=False,
                )
            if method == "download_current":
                return service.download_current(
                    VALID_ID, viewer_id="ged-002", is_admin=False
                )
            return service.download_version(
                VALID_ID, 1, viewer_id="ged-002", is_admin=False
            )

        if method == "add_version":
            with pytest.raises(DocumentNotFoundError):
                run(call())
        else:
            with pytest.raises(DocumentNotFoundError):
                call()

        # Rien n'a été touché
        env.docs.update_one.assert_not_called()
        env.vers.insert_one.assert_not_called()

    def test_admin_can_download_ged_user_document(self, env):
        seed_document(env, owner_id="user-1")
        row = seed_version(env, content=b"contenu secret")

        service = DocumentService()
        download = service.download_current(
            VALID_ID, viewer_id="admin-1", is_admin=True
        )

        assert download.filename == "facture.pdf"
        assert download.size == row["size"]
        assert b"".join(download.iterator) == b"contenu secret"

    def test_ged_user_list_is_scoped_to_owner(self, env):
        env.docs.find.return_value = []
        env.docs.count_documents.return_value = 0
        service = DocumentService()

        service.list_documents(
            owner_id="ged-001", viewer_id="ged-001", is_admin=False
        )

        query = env.docs.find.call_args.args[0]
        assert query["owner_id"] == "ged-001"
        assert query["statut"] == "actif"


# ---------------------------------------------------------------------------
# Liste : recherche, filtre catégorie, pagination
# ---------------------------------------------------------------------------

class TestList:
    def _list(self, env, **kwargs):
        env.docs.find.return_value = []
        env.docs.count_documents.return_value = 0
        env.vers.find.return_value = []
        service = DocumentService()
        service.list_documents(**kwargs)
        return env.docs.find.call_args

    def test_search_matches_titre_and_filename(self, env):
        args, kwargs = self._list(env, search="fact")
        query = args[0]
        assert query["$or"][0]["titre"]["$regex"] == "fact"
        # Recherche du filename via document_versions
        env.vers.distinct.assert_called_once_with(
            "document_id",
            {"filename": {"$regex": "fact", "$options": "i"}},
        )

    def test_category_filter(self, env):
        args, _ = self._list(env, category_id=str(ObjectId()))
        assert "category_id" in args[0]

    def test_pagination(self, env):
        _, kwargs = self._list(env, page=3, page_size=10)
        assert kwargs["skip"] == 20
        assert kwargs["limit"] == 10

    def test_invalid_page_is_clamped(self, env):
        _, kwargs = self._list(env, page=0, page_size=0)
        assert kwargs["skip"] == 0
        assert kwargs["limit"] == 20

    def test_include_deleted_forwarded_for_admin(self, env):
        args, _ = self._list(env, include_deleted=True)
        assert "statut" not in args[0]


# ---------------------------------------------------------------------------
# Mise à jour des métadonnées
# ---------------------------------------------------------------------------

class TestUpdate:
    def test_update_titre_and_metadata(self, env):
        base = seed_document(env)
        simulate_mongo_update(env, base)
        service = DocumentService()

        response = service.update_document(
            VALID_ID,
            DocumentUpdate(titre="Nouveau titre",
                           metadata={"projet": "PFA"}),
            updated_by="admin-1",
            viewer_id="admin-1",
            is_admin=True,
        )

        sets = next(c.args[1]["$set"] for c in env.docs.update_one.call_args_list if "$set" in c.args[1])
        assert sets["titre"] == "Nouveau titre"
        assert sets["metadata"] == {"projet": "PFA"}
        assert sets["updated_by"] == "admin-1"
        assert "date_modification" in sets
        assert response.titre == "Nouveau titre"

    def test_category_change_revalidates_existing_metadata(self, env):
        # Document sans catégorie, metadata libre
        seed_document(env, metadata={"ancien": "valeur"})
        seed_category(env)  # la nouvelle catégorie exige 'numero'
        new_category_id = str(env.cats.find_one.return_value["_id"])
        service = DocumentService()

        with pytest.raises(MetadataValidationError):
            service.update_document(
                VALID_ID,
                DocumentUpdate(category_id=new_category_id),
                updated_by="admin-1",
                viewer_id="admin-1",
                is_admin=True,
            )

        env.docs.update_one.assert_not_called()

    def test_category_change_with_valid_metadata_succeeds(self, env):
        seed_document(env, metadata={"ancien": "valeur"})
        seed_category(env)
        new_category_id = str(env.cats.find_one.return_value["_id"])
        # L'état de départ intègre déjà la catégorie visée (chargement).
        base = seed_document(
            env,
            category_id=new_category_id,
            metadata={"numero": "F-1"},
        )
        simulate_mongo_update(env, base)
        service = DocumentService()

        response = service.update_document(
            VALID_ID,
            DocumentUpdate(
                category_id=new_category_id,
                metadata={"numero": "F-9", "statut": "Payée"},
            ),
            updated_by="admin-1",
            viewer_id="admin-1",
            is_admin=True,
        )

        sets = next(c.args[1]["$set"] for c in env.docs.update_one.call_args_list if "$set" in c.args[1])
        assert sets["metadata"]["numero"] == "F-9"
        assert response.metadata["numero"] == "F-9"

    def test_empty_titre_rejected(self, env):
        service = DocumentService()

        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            DocumentUpdate(titre="   ")

    def test_unknown_document_returns_404(self, env):
        env.docs.find_one.return_value = None
        service = DocumentService()

        with pytest.raises(DocumentNotFoundError):
            service.update_document(
                VALID_ID,
                DocumentUpdate(titre="X"),
                updated_by="a",
                viewer_id="a",
                is_admin=True,
            )


# ---------------------------------------------------------------------------
# Versions : nouvelle version, historique, restauration
# ---------------------------------------------------------------------------

class TestVersions:
    def test_add_version_increments_current_version(self, env):
        seed_document(env, current_version=1)
        env.vers.insert_one.return_value = MagicMock(
            inserted_id=ObjectId()
        )
        env.docs.update_one.return_value = None
        service = DocumentService()
        file = FakeUploadFile(
            content=b"v2 content",
            filename="facture-v2.pdf",
            content_type="application/pdf",
        )

        response = run(
            service.add_version(
                VALID_ID, file=file, commentaire="v2",
                uploaded_by="user-1", viewer_id="user-1",
                is_admin=False,
            )
        )

        assert response.version == 2
        inserted = env.vers.insert_one.call_args.args[0]
        assert inserted["version"] == 2
        assert inserted["sha256"] == hashlib.sha256(
            b"v2 content"
        ).hexdigest()
        sets = env.docs.update_one.call_args.args[1]["$set"]
        assert sets["current_version"] == 2

    def test_old_version_still_downloadable(self, env):
        seed_document(env, current_version=2)
        old_row = seed_version(env, version=1, content=b"v1 content")
        # La version 2 a un autre fichier
        v2_id = ObjectId()
        env.fs.files[v2_id] = {
            "filename": "v2.pdf",
            "content_type": "application/pdf",
            "data": bytearray(b"v2 content"),
        }
        env.vers.find_one.side_effect = lambda q, *a, **k: (
            old_row if q.get("version") == 1 else {
                **old_row, "_id": v2_id, "version": 2,
                "file_id": v2_id, "filename": "v2.pdf",
            }
            if q.get("version") == 2 else None
        )

        service = DocumentService()
        download_v1 = service.download_version(
            VALID_ID, 1, viewer_id="user-1", is_admin=False
        )

        assert b"".join(download_v1.iterator) == b"v1 content"

    def test_list_versions_newest_first(self, env):
        seed_document(env)
        base = {
            "_id": ObjectId(),
            "document_id": ObjectId(VALID_ID),
            "file_id": ObjectId(),
            "filename": "facture.pdf",
            "content_type": "application/pdf",
            "size": 10,
            "sha256": "abc",
            "commentaire": None,
            "uploaded_by": "user-1",
            "date_creation": "2024-01-01T00:00:00Z",
        }
        env.vers.find.return_value = [
            {**base, "version": 3},
            {**base, "version": 2},
            {**base, "version": 1},
        ]
        service = DocumentService()

        versions = service.list_versions(
            VALID_ID, viewer_id="user-1", is_admin=False
        )

        assert [v.version for v in versions] == [3, 2, 1]
        # Tri décroissant imposé par le DAO
        kwargs = env.vers.find.call_args.kwargs
        assert kwargs["sort"] == [("version", -1)]

    def test_restore_creates_new_version_with_old_content(self, env):
        seed_document(env, current_version=2)
        old_row = seed_version(env, version=1, content=b"ancien contenu")
        env.vers.insert_one.return_value = MagicMock(
            inserted_id=ObjectId()
        )
        env.docs.update_one.return_value = None
        old_file_id = old_row["file_id"]
        service = DocumentService()

        response = service.restore_version(
            VALID_ID, 1, restored_by="user-1",
            viewer_id="user-1", is_admin=False,
        )

        # Nouvelle version 3 référençant le CONTENU de la version 1
        assert response.version == 3
        assert response.file_id == str(old_file_id)
        assert response.commentaire == "Restauration de la version 1"
        inserted = env.vers.insert_one.call_args.args[0]
        assert inserted["file_id"] == old_file_id
        # L'historique n'est jamais réécrit
        env.vers.delete_one.assert_not_called()
        sets = env.docs.update_one.call_args.args[1]["$set"]
        assert sets["current_version"] == 3

    def test_restore_unknown_version_404(self, env):
        seed_document(env, current_version=1)
        env.vers.find_one.return_value = None
        service = DocumentService()

        with pytest.raises(DocumentVersionNotFoundError):
            service.restore_version(
                VALID_ID, 99, restored_by="u",
                viewer_id="user-1", is_admin=False,
            )

        env.vers.insert_one.assert_not_called()

    def test_duplicate_version_conflict(self, env):
        seed_document(env, current_version=1)
        env.vers.insert_one.side_effect = DuplicateKeyError("E11000")
        service = DocumentService()

        with pytest.raises(VersionConflictError):
            run(
                service.add_version(
                    VALID_ID, file=FakeUploadFile(),
                    viewer_id="user-1", is_admin=False,
                )
            )

        assert env.fs.files == {}


# ---------------------------------------------------------------------------
# Téléchargement
# ---------------------------------------------------------------------------

class TestDownload:
    def test_download_current_returns_exact_bytes(self, env):
        seed_document(env, current_version=1)
        raw = b"%PDF-1.4 octets exacts \x00\x01\x02"
        seed_version(env, content=raw)
        service = DocumentService()

        download = service.download_current(
            VALID_ID, viewer_id="user-1", is_admin=False
        )

        assert download.filename == "facture.pdf"
        assert download.content_type == "application/pdf"
        assert download.size == len(raw)
        assert b"".join(download.iterator) == raw

    def test_download_streams_in_chunks(self, env):
        seed_document(env, current_version=1)
        raw = b"A" * (3 * 1024 * 1024 + 17)  # > 3 chunks de 1 Mo
        seed_version(env, content=raw)
        service = DocumentService()

        download = service.download_current(
            VALID_ID, viewer_id="user-1", is_admin=False
        )
        chunks = list(download.iterator)

        assert len(chunks) >= 4
        assert b"".join(chunks) == raw

    def test_download_version_404_when_version_missing(self, env):
        seed_document(env, current_version=1)
        env.vers.find_one.return_value = None
        service = DocumentService()

        with pytest.raises(DocumentVersionNotFoundError):
            service.download_version(
                VALID_ID, 42, viewer_id="user-1", is_admin=False
            )

    def test_download_404_when_gridfs_file_missing(self, env):
        seed_document(env, current_version=1)
        seed_version(env, content=None)  # version sans fichier
        service = DocumentService()

        with pytest.raises(DocumentVersionNotFoundError):
            service.download_current(
                VALID_ID, viewer_id="user-1", is_admin=False
            )


# ---------------------------------------------------------------------------
# Suppression logique
# ---------------------------------------------------------------------------

class TestSoftDelete:
    def test_soft_delete_keeps_everything_physically(self, env):
        seed_document(env)
        seed_version(env)
        service = DocumentService()

        service.delete_document(
            VALID_ID, deleted_by="admin-1",
            viewer_id="admin-1", is_admin=True,
        )

        args, update = next(c.args for c in env.docs.update_one.call_args_list if "$set" in c.args[1])
        assert update["$set"]["statut"] == "supprime"
        assert update["$set"]["deleted_by"] == "admin-1"
        # Ni version ni fichier supprimés physiquement
        env.vers.delete_one.assert_not_called()
        env.vers.find.return_value = []
        env.vers.delete.assert_not_called()
        assert len(env.fs.files) == 1

    def test_deleted_document_hidden_from_owner(self, env):
        seed_document(env, owner_id="user-1", statut="supprime")
        service = DocumentService()

        with pytest.raises(DocumentNotFoundError):
            service.get_document(
                VALID_ID, viewer_id="user-1", is_admin=False
            )

    def test_double_delete_returns_404(self, env):
        seed_document(env, statut="supprime")
        service = DocumentService()

        with pytest.raises(DocumentNotFoundError):
            service.delete_document(
                VALID_ID, deleted_by="admin-1",
                viewer_id="admin-1", is_admin=True,
            )

    def test_unknown_document_returns_404(self, env):
        env.docs.find_one.return_value = None
        service = DocumentService()

        with pytest.raises(DocumentNotFoundError):
            service.delete_document(
                VALID_ID, deleted_by="a",
                viewer_id="a", is_admin=True,
            )


class TestVerificationCorrection:
    """Member 1 : vérification/correction metadata (statut_verification)."""

    def _cat_doc(self, env, metadata):
        cat = seed_category(env)
        cat_id = str(cat["_id"])
        base = seed_document(env, category_id=cat_id, metadata=metadata)
        simulate_mongo_update(env, base)
        return cat_id

    def test_demarrer_verification_basic(self, env):
        seed_document(env, category_id=None)
        r = DocumentService().demarrer_verification(VALID_ID, initiated_by="user-1")
        assert r["statut_verification"] == "en_cours" and r["categorie"] == "libre"

    def test_demarrer_verification_with_category(self, env):
        self._cat_doc(env, {})
        r = DocumentService().demarrer_verification(VALID_ID, initiated_by="user-1")
        assert r["champs_obligatoires"] == ["numero"]

    def test_verify_no_category_complet_and_global_statut_unchanged(self, env):
        base = seed_document(env, category_id=None, metadata={"numero": "F-1"})
        simulate_mongo_update(env, base)
        r = DocumentService().verify_document_metadata(VALID_ID, viewer_id="user-1", is_admin=False)
        assert r.verifie is True and r.statut_verification == "complet" and r.statut == "actif"
        sets = next(c.args[1]["$set"] for c in env.docs.update_one.call_args_list if "$set" in c.args[1])
        assert "statut" not in sets and sets["statut_verification"] == "complet"

    def test_verify_missing_obligatory_is_incomplet(self, env):
        self._cat_doc(env, {})
        r = DocumentService().verify_document_metadata(VALID_ID, viewer_id="user-1", is_admin=False)
        assert r.verifie is False and r.statut_verification == "incomplet"
        assert any("numero" in m for m in r.champs_manquants) and r.completeness_percent == 0.0

    def test_verify_invalid_type_only_is_corrige(self, env):
        self._cat_doc(env, {"numero": "F-1", "montant": "beaucoup"})
        r = DocumentService().verify_document_metadata(VALID_ID, viewer_id="user-1", is_admin=False)
        assert r.statut_verification == "corrige" and r.champs_manquants == []
        assert any("montant" in m for m in r.champs_invalides)

    def test_zero_and_false_are_valid_values(self, env):
        self._cat_doc(env, {"numero": "F-1", "montant": 0, "archivée": False})
        r = DocumentService().verify_document_metadata(VALID_ID, viewer_id="user-1", is_admin=False)
        assert r.statut_verification == "complet" and "montant" in r.champs_ok and "archivée" in r.champs_ok

    def test_corriger_success_records_history_with_auth_user(self, env):
        self._cat_doc(env, {})
        r = DocumentService().corriger_champ_obligatoire(VALID_ID, "numero", "F-42", corrected_by="user-1")
        assert r.success and r.changed and r.previous_value is None and r.statut_verification == "complet"
        track = env.db["document_verification_tracks"].insert_one.call_args.args[0]
        assert track["changed_by"] == "user-1" and track["new_value"] == "F-42" and track["field_name"] == "numero"
        sets = next(c.args[1]["$set"] for c in env.docs.update_one.call_args_list if "$set" in c.args[1])
        assert sets["metadata"]["numero"] == "F-42"

    def test_corriger_unknown_field_no_modification(self, env):
        self._cat_doc(env, {})
        with pytest.raises(DocumentFieldInvalidError):
            DocumentService().corriger_champ_obligatoire(VALID_ID, "inconnu", "x", corrected_by="user-1")
        env.docs.update_one.assert_not_called()

    def test_corriger_bool_as_nombre_rejected_no_modification(self, env):
        self._cat_doc(env, {"numero": "F-1"})
        with pytest.raises(DocumentFieldInvalidError):
            DocumentService().corriger_champ_obligatoire(VALID_ID, "montant", True, corrected_by="user-1")
        env.docs.update_one.assert_not_called()

    def test_corriger_zero_and_false_accepted(self, env):
        self._cat_doc(env, {"numero": "F-1"})
        s = DocumentService()
        assert s.corriger_champ_obligatoire(VALID_ID, "montant", 0, corrected_by="user-1").value == 0
        assert s.corriger_champ_obligatoire(VALID_ID, "archivée", False, corrected_by="user-1").value is False

    def test_corriger_no_change_no_history(self, env):
        self._cat_doc(env, {"numero": "F-1"})
        r = DocumentService().corriger_champ_obligatoire(VALID_ID, "numero", "F-1", corrected_by="user-1")
        assert r.changed is False
        env.docs.update_one.assert_not_called()
        env.db["document_verification_tracks"].insert_one.assert_not_called()

    def test_corriger_deleted_document_rejected(self, env):
        base = seed_document(env, statut="supprime", metadata={})
        with pytest.raises(DocumentNotFoundError):
            DocumentService().corriger_champ_obligatoire(VALID_ID, "numero", "F-1", corrected_by="admin-1", viewer_id="admin-1", is_admin=True)

    def test_corriger_other_user_document_is_404(self, env):
        self._cat_doc(env, {})
        with pytest.raises(DocumentNotFoundError):
            DocumentService().corriger_champ_obligatoire(VALID_ID, "numero", "F-1", corrected_by="ged-002", viewer_id="ged-002")

    def test_verify_unknown_document_404(self, env):
        env.docs.find_one.return_value = None
        with pytest.raises(DocumentNotFoundError):
            DocumentService().verify_document_metadata(VALID_ID, viewer_id="user-1", is_admin=False)

    def test_track_verification_change_structure(self, env):
        seed_document(env)
        DocumentService()._track_verification_change(VALID_ID, "numero", None, "F-42", "user-1")
        track = env.db["document_verification_tracks"].insert_one.call_args.args[0]
        assert track["field_name"] == "numero" and track["old_value"] is None and "date_creation" in track

    def test_correction_resets_then_reverification_complet(self, env):
        self._cat_doc(env, {"numero": "F-1"})
        s = DocumentService()
        assert s.verify_document_metadata(VALID_ID, viewer_id="user-1", is_admin=False).statut_verification == "complet"
        s.corriger_champ_obligatoire(VALID_ID, "numero", "F-99", corrected_by="user-1")
        assert s.get_verification_status(VALID_ID, viewer_id="user-1").statut_verification == "complet"
        assert s.verify_document_metadata(VALID_ID, viewer_id="user-1", is_admin=False).statut_verification == "complet"


# ---------------------------------------------------------------------------
# Aperçu sécurisé (Phase 2) : signatures réelles + accès + suppression
# ---------------------------------------------------------------------------

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"contenu-image-png"
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"contenu-image-jpeg"


class TestPreviewVersion:
    def _preview(self, env, **kwargs):
        return DocumentService().preview_version(
            VALID_ID, 1, viewer_id="user-1", is_admin=False, **kwargs
        )

    def test_pdf_accepted_and_bytes_preserved(self, env):
        seed_document(env)
        content = b"%PDF-1.4 corps exact \x00\x01"
        seed_version(env, content=content)
        preview = self._preview(env)
        assert preview.content_type == "application/pdf"
        assert preview.size == len(content)
        assert b"".join(preview.iterator) == content

    def test_png_with_generic_declared_type_detected(self, env):
        seed_document(env)
        seed_version(
            env, content=PNG_BYTES, filename="scan.png",
            content_type="application/octet-stream",
        )
        preview = self._preview(env)
        assert preview.content_type == "image/png"
        assert b"".join(preview.iterator) == PNG_BYTES

    def test_jpeg_accepted(self, env):
        seed_document(env)
        seed_version(
            env, content=JPEG_BYTES, filename="photo.jpg",
            content_type="image/jpeg",
        )
        preview = self._preview(env)
        assert preview.content_type == "image/jpeg"
        assert b"".join(preview.iterator) == JPEG_BYTES

    def test_unsupported_signature_rejected(self, env):
        seed_document(env)
        seed_version(
            env, content=b"texte brut", filename="note.txt",
            content_type="text/plain",
        )
        with pytest.raises(UnsupportedFileTypeError):
            self._preview(env)

    def test_declared_type_mismatch_rejected(self, env):
        seed_document(env)
        # MIME déclaré PDF mais octets PNG : incohérence → refus.
        seed_version(env, content=PNG_BYTES, filename="piege.pdf")
        with pytest.raises(UnsupportedFileTypeError):
            self._preview(env)

    def test_deleted_document_rejected_even_for_admin(self, env):
        seed_document(env, statut="supprime")
        seed_version(env)
        with pytest.raises(DocumentNotFoundError):
            DocumentService().preview_version(
                VALID_ID, 1, viewer_id="admin-1", is_admin=True
            )

    def test_other_user_preview_is_404(self, env):
        seed_document(env, owner_id="user-1")
        seed_version(env)
        with pytest.raises(DocumentNotFoundError):
            DocumentService().preview_version(
                VALID_ID, 1, viewer_id="ged-002", is_admin=False
            )

    def test_version_of_another_document_is_404(self, env):
        seed_document(env)
        seed_version(env, doc_id=OTHER_ID)
        with pytest.raises(DocumentVersionNotFoundError):
            self._preview(env)
