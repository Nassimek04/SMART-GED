from fastapi import FastAPI
from app.modules.auth.router import router as auth_router
from app.modules.users.router import router as users_router
from app.modules.comptes.router import router as comptes_router

app = FastAPI(
    title="SmartGED AI API",
    description="Système intelligent de gestion électronique des documents",
    version="0.1.0"
)

app.include_router(auth_router)
app.include_router(users_router)
app.include_router(comptes_router)

@app.get("/", tags=["System"])
def root():
    return {
        "application": "SmartGED AI",
        "version": "0.1.0",
        "status": "running"
    }

@app.get("/api/v1/health", tags=["System"])
def health_check():
    return {
        "status": "healthy"
    }