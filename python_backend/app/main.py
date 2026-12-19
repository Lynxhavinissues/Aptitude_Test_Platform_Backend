from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.db import init_db
from app.routers import auth, host, test


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Aptitude Test Platform Backend",
    version="1.0.0",
    description="FastAPI backend for student onboarding, host MCQ uploads, and automated test scoring.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "ok", "service": "aptitude-test-backend-python"}


app.include_router(auth.router)
app.include_router(host.router)
app.include_router(test.router)
