# SmartGED — Docker

Stack complète : **MongoDB** + **backend FastAPI** (OCR Tesseract inclus) +
**frontend React/Vite servi par Nginx** (proxy `/api/` vers le backend,
donc pas de CORS à gérer en Docker).

## Prérequis

- Docker Desktop (moteur Linux) démarré ;
- aucun secret réel dans le dépôt : la configuration locale vit dans un
  fichier `.env` à la racine, ignoré par Git.

## Configuration

```bash
cp .env.example .env
```

Puis remplacez `JWT_SECRET_KEY` dans `.env` par un secret aléatoire
d’au moins 32 caractères, par exemple :

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

(`docker-compose.yml` refuse de démarrer avec un message explicite si
`JWT_SECRET_KEY` est absente.)

Ports hôte modifiables dans `.env` : `FRONTEND_PORT` (3000),
`BACKEND_PORT` (8000), `MONGO_PORT` (27017) — utile si une instance
locale occupe déjà l’un d’eux.

## Démarrage

```bash
docker compose config --quiet   # valide la configuration
docker compose up --build       # construit puis démarre la stack
docker compose ps               # mongo healthy, backend healthy, frontend up
```

Accès :

- Frontend : http://localhost:3000
- Backend : http://localhost:8000
- Santé du backend : http://localhost:8000/api/v1/health

## Commandes utiles

```bash
docker compose logs -f backend     # suivre les logs d'un service
docker compose down                # arrêter la stack (données conservées)
docker compose down -v             # arrêter ET supprimer le volume MongoDB
```

> ⚠️ `docker compose down -v` supprime définitivement les données
> MongoDB du volume `mongo_data` du projet. À n’utiliser que pour
> repartir d’une base vide.

## Architecture

- `mongo` : image officielle `mongo:7`, volume nommé persistant,
  healthcheck `mongosh ping`.
- `backend` : `backend/Dockerfile` (Python 3.12 slim + Tesseract OCR,
  langues `fra` et `eng` — voir ci-dessous). Le contexte de build est
  la **racine du dépôt**, car `pyproject.toml` y vit et le package
  Python `app` est dans `backend/`. Il attend MongoDB « healthy » et
  expose un healthcheck sur `/api/v1/health`.
- `frontend` : `frontend/Dockerfile`, build multi-stage Node → Nginx.
  `VITE_API_URL=/api/v1` est figée au build et `frontend/nginx.conf`
  proxifie `/api/` vers `backend:8000` (fallback SPA inclus).
- Réseau interne propre au projet (`smartged-net`) ; les services se
  joignent par leur nom (`mongo`, `backend`), jamais via `localhost`.

## OCR

L’image backend installe Tesseract OCR avec les modèles français et
anglais (`fra` + `eng`). Vérification :

```bash
docker compose exec backend tesseract --list-langs
```

## Premier administrateur

Le script interactif existant `backend/scripts/create_admin.py`
(saisie nom, prénom, email et mot de passe masqué) est utilisable dans
le conteneur backend, dans un vrai terminal :

```bash
docker compose exec -it backend python -m scripts.create_admin
```

## Hors Docker

La configuration `.env.example` racine décrit l’URL Docker
(`mongodb://mongo:27017`). Pour lancer le backend directement sur
l’hôte (uvicorn/pytest), utilisez `mongodb://localhost:27017` à la place.
