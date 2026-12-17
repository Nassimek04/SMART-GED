import pytest
from pydantic import ValidationError
from app.modules.users.model import (
    User,
    Admin,
    GedUser,
    UserRole
)
from app.modules.comptes.model import Compte
from app.modules.comptes.schema import (
    CompteCreate,
    CompteResponse
)
from app.core.security import hash_password


def test_user_is_abstract():
    with pytest.raises(TypeError):
        User(
            nom="Test",
            prenom="User",
            email="test@example.com"
        )


def test_create_admin():
    admin = Admin(
        nom="Test",
        prenom="Admin",
        email="admin@example.com"
    )
    assert admin.get_role() == UserRole.ADMIN
    assert isinstance(admin, User)


def test_create_ged_user():
    ged_user = GedUser(
        nom="Test",
        prenom="GedUser",
        email="geduser@example.com"
    )
    assert ged_user.get_role() == UserRole.GED_USER
    assert isinstance(ged_user, User)


def test_invalid_email():
    with pytest.raises(ValidationError):
        Admin(
            nom="Test",
            prenom="Admin",
            email="invalid-email"
        )


def test_create_compte():
    password = "SecurePassword123!"
    hashed = hash_password(password)
    compte = Compte(
        user_id="user-123",
        password_hash=hashed
    )
    assert compte.user_id == "user-123"
    assert compte.password_hash == hashed
    assert compte.actif is True
    assert compte.derniere_connexion is None


def test_short_password():
    with pytest.raises(ValidationError):
        CompteCreate(password="short")


def test_compte_response_excludes_password():
    password = "SecurePassword123!"
    hashed = hash_password(password)
    compte = Compte(
        id="compte-123",
        user_id="user-123",
        password_hash=hashed
    )
    response = CompteResponse(
        id=compte.id,
        user_id=compte.user_id,
        actif=compte.actif,
        date_creation=compte.date_creation,
        derniere_connexion=compte.derniere_connexion
    )
    assert not hasattr(response, 'password_hash')
    assert not hasattr(response, 'password')


def test_invalid_admin_role():
    # Test that Admin role is fixed to ADMIN
    admin = Admin(
        nom="Test",
        prenom="Admin",
        email="admin@example.com"
    )
    assert admin.role == UserRole.ADMIN
    assert admin.get_role() == UserRole.ADMIN