from pymongo.database import Database
from functools import lru_cache


@lru_cache
def get_database() -> Database:
    """
    Retourne l'instance de la base de données MongoDB.

    Cette fonction sera implémentée complètement par ton binôme
    (connexion MongoDB, GridFS, collections).

    Pour l'instant, elle lève NotImplementedError pour indiquer
    que la configuration MongoDB est en attente.
    """
    raise NotImplementedError(
        "MongoDB n'est pas encore configuré. "
        "Veuillez implémenter get_database() dans app/core/database.py"
    )