"""Adapt mounted secrets to the existing settings without application changes."""
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote

def configure(environ, directory=Path("/run/secrets")):
    database = environ.get("DATABASE_NAME", "")
    if not re.fullmatch(r"smartged_(dev|demo|test_[a-z0-9]{8,24})", database):
        raise ValueError("Refusing an unapproved database")
    def secret(name):
        return (directory / name).read_text(encoding="utf-8").strip()
    password = secret("app_password")
    jwt = secret("jwt_secret")
    if not password or len(jwt) < 32:
        raise ValueError("Missing or invalid runtime secrets")
    environ["MONGODB_URL"] = (
        "mongodb://application:" + quote(password, safe="") +
        "@mongo:27017/?authSource=" + database + "&replicaSet=rs0"
    )
    environ["JWT_SECRET_KEY"] = jwt
    key = secret("groq_key")
    if environ.get("GROQ_ENABLED", "false").lower() == "true" and not key:
        raise ValueError("Groq enabled without a configured key")
    if key:
        environ["GROQ_API_KEY"] = key

if __name__ == "__main__":
    try:
        configure(os.environ)
    except Exception:
        sys.exit("Runtime secret configuration failed; inspect private configuration")
    os.execvp(sys.argv[1], sys.argv[1:])
