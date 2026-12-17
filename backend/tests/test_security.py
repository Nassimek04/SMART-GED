from app.core.security import (
    hash_password,
    verify_password
)


def test_hash_password():
    password = "SmartGED-Test123!"
    hashed = hash_password(password)
    assert hashed != password


def test_verify_correct_password():
    password = "SmartGED-Test123!"
    hashed = hash_password(password)
    assert verify_password(password, hashed) is True


def test_verify_incorrect_password():
    hashed = hash_password("SmartGED-Test123!")
    assert verify_password("wrong-password", hashed) is False


def test_unique_password_hash():
    password = "SmartGED-Test123!"
    assert hash_password(password) != hash_password(password)