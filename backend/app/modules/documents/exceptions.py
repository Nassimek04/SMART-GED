"""Exceptions métier du module documents."""


class DocumentError(Exception):
    """Base des exceptions métier du module documents."""


class DocumentNotFoundError(DocumentError):
    """Document introuvable, supprimé ou non autorisé (404)."""


class DocumentVersionNotFoundError(DocumentError):
    """Version de document introuvable (404)."""


class FileTooLargeError(DocumentError):
    """Fichier dépassant la taille maximale (413)."""


class UnsupportedFileTypeError(DocumentError):
    """Extension ou type MIME non autorisé (415)."""


class InvalidFileError(DocumentError):
    """Fichier vide ou nom de fichier dangereux (422)."""


class MetadataValidationError(DocumentError):
    """Metadata invalide pour la catégorie associée (422)."""


class DocumentValidationError(DocumentError):
    """Champ de document invalide : titre, description... (422)."""


class VersionConflictError(DocumentError):
    """Conflit de version (409) malgré l'index unique."""


class GridFSOperationError(DocumentError):
    """Échec d'écriture/lecture GridFS (503)."""


class DocumentVerificationError(DocumentError):
    """Erreur de vérification de document (422)."""


class DocumentValidationConflictError(DocumentError):
    """Validation impossible dans l'état courant (409) : document
    supprimé ou vérification Member 1 non terminée."""


class MandatoryFieldMissingError(DocumentVerificationError):
    """Champ obligatoire manquant dans les metadata (422)."""


class DocumentFieldInvalidError(DocumentVerificationError):
    """Valeur de champ invalide selon la définition de la catégorie (422)."""
