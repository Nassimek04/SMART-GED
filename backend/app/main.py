from fastapi import FastAPI

app = FastAPI(
    title="SmartGED AI API",
    description="Système intelligent de gestion électronique des documents",
    version="0.1.0"
)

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