"""Tests for the create_admin interactive script."""

import sys
import os

# Add backend to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unittest.mock import MagicMock, patch
import pytest


def test_validate_email():
    """Test email validation via EmailStr."""
    from scripts.create_admin import validate_email

    # Email valide
    error = validate_email("user@example.com")
    assert error is None

    # Email invalide
    error = validate_email("invalid-email")
    assert error is not None

    # Email court
    error = validate_email("a")
    assert error is not None


@patch("scripts.create_admin.get_database")
@patch("scripts.create_admin.close_database")
@patch("scripts.create_admin.getpass", return_value="password123")
@patch("builtins.input", side_effect=["Admin", "Ged", "bad-email", "user@example.com"])
def test_create_admin_invalid_email(mock_input, mock_getpass, mock_close, mock_get_db):
    """Test that invalid email is rejected."""
    from scripts.create_admin import create_admin_interactive

    mock_get_db.return_value = MagicMock()
    mock_close.return_value = None

    with pytest.raises(SystemExit) as exc:
        create_admin_interactive()

    assert exc.value.code == 1


@patch("scripts.create_admin.get_database")
@patch("scripts.create_admin.close_database")
@patch("scripts.create_admin.getpass", side_effect=["pass", "pass", "AdminPassword1!", "AdminPassword1!"])
@patch("builtins.input", side_effect=["Admin", "Ged", "user@example.com"])
def test_create_admin_password_too_short(mock_input, mock_getpass, mock_close, mock_get_db):
    """Test that password < 8 chars is rejected."""
    from scripts.create_admin import create_admin_interactive

    mock_get_db.return_value = MagicMock()
    mock_close.return_value = None

    with pytest.raises(SystemExit) as exc:
        create_admin_interactive()

    assert exc.value.code == 1


@patch("scripts.create_admin.get_database")
@patch("scripts.create_admin.close_database")
@patch("scripts.create_admin.getpass", side_effect=["short", "short", "AdminPassword1!", "AdminPassword1!"])
@patch("builtins.input", side_effect=["Admin", "Ged", "user@example.com"])
def test_create_admin_password_match(mock_input, mock_getpass, mock_close, mock_get_db):
    """Test that matching passwords proceed to DB check."""
    from scripts.create_admin import create_admin_interactive

    mock_get_db.return_value = MagicMock()
    mock_close.return_value = None

    with pytest.raises(SystemExit) as exc:
        create_admin_interactive()

    assert exc.value.code == 1


@patch("scripts.create_admin.UserDAO")
@patch("scripts.create_admin.get_database")
@patch("scripts.create_admin.close_database")
@patch("scripts.create_admin.getpass", return_value="AdminPassword1!")
@patch("builtins.input", side_effect=["Admin", "Ged", "existing@example.com", "AdminPassword1!", "AdminPassword1!"])
def test_create_admin_duplicate_email(mock_input, mock_getpass, mock_close, mock_get_db, mock_user_dao_class):
    """Test duplicate email handling."""
    from scripts.create_admin import create_admin_interactive

    mock_db = MagicMock()
    mock_get_db.return_value = mock_db
    mock_close.return_value = None

    # Mock UserDAO to return existing user
    mock_user_dao_instance = MagicMock()
    mock_user_dao_instance.find_by_email.return_value = MagicMock()
    mock_user_dao_class.return_value = mock_user_dao_instance

    with pytest.raises(SystemExit) as exc:
        create_admin_interactive()

    assert exc.value.code == 1


@patch("scripts.create_admin.get_database")
@patch("scripts.create_admin.close_database")
@patch("scripts.create_admin.getpass", return_value="AdminPassword1!")
@patch("builtins.input", side_effect=["Admin", "Ged", "newuser@example.com", "AdminPassword1!", "AdminPassword1!"])
def test_create_admin_mongodb_down(mock_input, mock_getpass, mock_close, mock_get_db):
    """Test MongoDB unavailable handling."""
    from scripts.create_admin import create_admin_interactive

    mock_get_db.side_effect = Exception("MongoDB connection failed")
    mock_close.return_value = None

    with pytest.raises(SystemExit) as exc:
        create_admin_interactive()

    assert exc.value.code != 0


@patch("scripts.create_admin.UserDAO")
@patch("scripts.create_admin.CompteDAO")
@patch("scripts.create_admin.get_database")
@patch("scripts.create_admin.close_database")
@patch("scripts.create_admin.getpass", return_value="AdminPassword1!")
@patch("builtins.input", side_effect=["Admin", "Ged", "newuser@example.com", "AdminPassword1!", "AdminPassword1!"])
@patch("scripts.create_admin.hash_password", return_value="hashed_password")
def test_create_admin_success_path(mock_hash, mock_input, mock_getpass, mock_close, mock_get_db, mock_compte_dao_class, mock_user_dao_class):
    """Test successful admin creation path."""
    from scripts.create_admin import create_admin_interactive

    mock_db = MagicMock()
    mock_get_db.return_value = mock_db
    mock_close.return_value = None

    # Mock UserDAO
    mock_user_dao_instance = MagicMock()
    mock_admin = MagicMock()
    mock_admin.id = "admin-123"
    mock_admin.email = "newuser@example.com"
    mock_admin.get_role.return_value = MagicMock(value="ADMIN")
    mock_user_dao_instance.create.return_value = mock_admin
    mock_user_dao_instance.find_by_email.return_value = None
    mock_user_dao_class.return_value = mock_user_dao_instance

    # Mock CompteDAO
    mock_compte_dao_instance = MagicMock()
    mock_compte = MagicMock()
    mock_compte.id = "compte-123"
    mock_compte_dao_instance.create.return_value = mock_compte
    mock_compte_dao_class.return_value = mock_compte_dao_instance

    create_admin_interactive()

    # Verify calls
    mock_user_dao_instance.create.assert_called_once()
    mock_compte_dao_instance.create.assert_called_once()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])