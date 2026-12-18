from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Depends

from app.core.config import settings
from app.core.database import check_database, close_database
from app.api.auth import router as auth_router
from app.api.quota import router as quota_router
from app.api.server import router as server_router
from app.api.drive import router as drive_router
from app.api.files import router as files_router
from app.api.monitoring import router as monitoring_router
from app.api.download import router as download_router
from app.api.streaming import router as streaming_router
from app.api.upload import router as upload_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.STORAGE_ROOT.mkdir(parents=True, exist_ok=True)
    settings.TEMP_ROOT.mkdir(parents=True, exist_ok=True)

    await check_database()

    yield

    await close_database()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Self-hosted private family cloud platform",
    lifespan=lifespan,
)


@app.get("/", tags=["System"])
async def root():
    return {
        "message": "Welcome to HOMEXA API",
        "docs": "/docs",
        "version": settings.APP_VERSION,
    }


@app.get("/health", tags=["System"])
async def health():
    return {"status": "healthy", "application": settings.APP_NAME}


@app.get("/health/database", tags=["System"])
async def database_health():
    try:
        await check_database()
        return {"status": "healthy", "database": "connected"}
    except Exception:
        raise HTTPException(
            status_code=503,
            detail={"status": "unhealthy", "database": "unavailable"},
        )
        

app.include_router(
    auth_router,
    prefix="",
)


app.include_router(
    quota_router,
    prefix="",
)

app.include_router(
    server_router,
    prefix="",
)

app.include_router(
    drive_router,
    prefix="",
)

app.include_router(
    files_router,
    prefix="",
)

app.include_router(
    monitoring_router,
    prefix="",
)   

app.include_router(
    download_router,
    prefix="",
)

app.include_router(
    streaming_router,
    prefix="",
)

app.include_router(
    upload_router,
    prefix="",
)

    
    
    
    
    
    
    
    
    
    
    
    