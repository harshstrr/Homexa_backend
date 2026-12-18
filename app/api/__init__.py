from fastapi import APIRouter

import app.api.upload as uploads 

api_router = APIRouter()

api_router.include_router(uploads.router)