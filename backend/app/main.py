from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.modules.auth.router import router as auth_router
from app.modules.users.router import router as users_router
from app.modules.comptes.router import router as comptes_router
from app.modules.permissions.router import router as permissions_router
from app.modules.categories.router import router as categories_router
from app.modules.documents.router import router as documents_router
from app.modules.analysis.router import router as analysis_router

app = FastAPI(
    title="SmartGED AI API",
    description="Système intelligent de gestion électronique des documents",
    version="0.1.0"
)

# CORS Configuration
origins = [
    "http://localhost:5173",  # Vite dev server default
    "http://127.0.0.1:5173",
    "http://localhost:5174",  # Alternative Vite port
    "http://127.0.0.1:5174",
    "http://localhost:3000",  # Common React dev port
    "http://127.0.0.1:3000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(users_router)
app.include_router(comptes_router)
app.include_router(permissions_router)
app.include_router(categories_router)
app.include_router(documents_router)
app.include_router(analysis_router)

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