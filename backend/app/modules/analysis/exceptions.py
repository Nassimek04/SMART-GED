"""Exceptions métier du module analysis (Sprint 4).

Chaque exception porte un message générique en français, sans stack
trace, secret ni chemin local.
"""


class AnalysisError(Exception):
    """Base des exceptions métier du module analysis."""


class AnalysisNotFoundError(AnalysisError):
    """Analyse introuvable pour le document/la version (404)."""


class AnalysisInProgressError(AnalysisError):
    """Une analyse est déjà en cours pour la même version (409)."""


class AnalysisValidationError(AnalysisError):
    """Corps de requête invalide : version, options (422)."""


class AnalysisNoSuggestionError(AnalysisError):
    """Aucune suggestion applicable sur ce document (422)."""


class AnalysisStaleSuggestionError(AnalysisError):
    """Suggestion périmée (run différent de l'analyse courante) (409)."""


class UnsupportedAnalysisFormatError(AnalysisError):
    """Format ne permettant aucune extraction (415)."""


class OCRUnavailableError(AnalysisError):
    """OCR indisponible et aucun texte natif (503).

    L'analyse est persistée en échec avec ``error_code`` clair avant la
    levée de cette exception.
    """
