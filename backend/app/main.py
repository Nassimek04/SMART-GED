from fastapi import FastAPI
from app.modules.auth.router import router as auth_router

app = FastAPI(
    title="SmartGED AI API",
    description="Système intelligent de gestion électronique des documents",
    version="0.1.0"
)

app.include_router(auth_router)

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