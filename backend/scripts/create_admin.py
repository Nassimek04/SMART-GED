"""Script sécurisé de création d'un administrateur.

Utilisation : python -m scripts.create_admin
ou : python backend/scripts/create_admin.py

Ce script :
* Saisie interactive nom, prénom, email
* Mot de passe masqué avec getpass
* Confirmation du mot de passe
* Validation via schémas Pydantic existants
* Hachage Argon2 avec hash_password()
* Création Admin + Compte associés
* Prévention doublons email
* Gestion erreurs MongoDB indisponible
* Aucun mot de passe en clair stocké
* Aucun endpoint public pour créer un admin
"""

import sys
from getpass import getpass
from typing import Optional

from pymongo.errors import DuplicateKeyError
from pydantic import EmailStr

from app.core.database import get_database, close_database
from app.core.security import hash_password
from app.core.auth_config import get_auth_settings
from app.modules.users.dao import UserDAO
from app.modules.users.model import Admin, UserRole
from app.modules.comptes.dao import CompteDAO
from app.modules.comptes.model import Compte


def validate_email(email: str) -> Optional[str]:
    """Valide l'email via le schéma EmailStr de Pydantic."""
    try:
        # Use model_validate to validate email string
        from pydantic import BaseModel
        from typing import Annotated

        class EmailModel(BaseModel):
            email: EmailStr

        EmailModel(email=email)
        return None
    except Exception as e:
        return str(e)


def create_admin_interactive() -> None:
    """Point d'entrée principal avec saisie interactive."""
    print("=== Création d'un administrateur SmartGED ===\n")

    # Saisie nom/prénom
    nom = input("Nom: ").strip()
    if not nom:
        print("❌ Le nom est requis.")
        sys.exit(1)

    prenom = input("Prénom: ").strip()
    if not prenom:
        print("❌ Le prénom est requis.")
        sys.exit(1)

    # Saisie email avec validation
    while True:
        email = input("Email: ").strip()
        error = validate_email(email)
        if error:
            print(f"❌ Email invalide : {error}")
            continue
        # Vérification doublons
        try:
            db = get_database()
            user_dao = UserDAO(db)
            if user_dao.find_by_email(email.strip().lower()):
                print("❌ Cet email est déjà utilisé. Veuillez en choisir un autre.")
                close_database()
                sys.exit(1)
        except Exception as e:
            print(f"⚠️  Erreur MongoDB (connexion ignorée) : {e}")
            close_database()
            sys.exit(1)
        break

    # Saisie mot de passe avec confirmation
    while True:
        password = getpass("Mot de passe: ")
        if not password or len(password) < 8:
            print("❌ Le mot de passe doit contenir au moins 8 caractères.")
            continue
        confirm = getpass("Confirmation mot de passe: ")
        if password != confirm:
            print("❌ Les mots de passe ne correspondent pas.")
            continue
        break

    # Création des objets
    try:
        # 1. Hacher le mot de passe
        password_hash = hash_password(password)

        # 2. Créer l'administrateur
        admin = Admin(
            nom=nom,
            prenom=prenom,
            email=email.strip().lower(),
        )

        # 3. Persistence via DAO - d'abord l'utilisateur pour obtenir l'ID
        db = get_database()
        user_dao = UserDAO(db)
        admin_created = user_dao.create(admin)

        # 4. Compte associé avec l'ID réel
        compte = Compte(
            user_id=admin_created.id,
            password_hash=password_hash,
            actif=True,
        )
        compte_dao = CompteDAO(db)
        compte_created = compte_dao.create(compte)

        close_database()

        print("\n✅ Administrateur créé avec succès !")
        print(f"   ID utilisateur : {admin_created.id}")
        print(f"   Email           : {admin_created.email}")
        print(f"   Rôle            : {admin_created.get_role().value}")
        print(f"   Compte créé     : {compte_created.id}")
        print("⚠️  Pensez à conserver le mot de passe dans un gestionnaire sécurisé.")

    except DuplicateKeyError:
        close_database()
        print("\n❌ Erreur : cet email est déjà utilisé dans le système.")
        sys.exit(1)
    except ValueError as e:
        close_database()
        print(f"\n❌ Erreur de validation : {e}")
        sys.exit(1)
    except Exception as e:
        try:
            close_database()
        except Exception:
            pass
        print(f"\n❌ Erreur inattendue lors de la création : {e}")
        sys.exit(1)


if __name__ == "__main__":
    create_admin_interactive()