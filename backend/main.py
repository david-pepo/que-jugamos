import os
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, text
from starlette.middleware.sessions import SessionMiddleware

from backend import models  # noqa: F401
from backend.auth import router as auth_router
from backend.database import Base, engine
from backend.groups import router as groups_router

load_dotenv()

Base.metadata.create_all(bind=engine)


def run_migrations():
    with engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE group_members "
                "ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'accepted'"
            )
        )


run_migrations()

app = FastAPI(title="¿Qué jugamos?")

app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv("SESSION_SECRET", "dev-secret-cambia-esto"),
    same_site="lax",
    https_only=os.getenv("HTTPS_ONLY", "false").lower() == "true",
)

app.include_router(auth_router)
app.include_router(groups_router)

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"


@app.get("/api/health")
def health_check():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        tablas = inspect(engine).get_table_names()
        db_status = "conectada a Neon OK"
    except Exception as e:
        tablas = []
        db_status = f"error: {e}"

    return {
        "status": "ok",
        "database": db_status,
        "tablas": tablas,
        "steam_key_cargada": bool(os.getenv("STEAM_API_KEY")),
        "discord_configurado": bool(
            os.getenv("DISCORD_CLIENT_ID") and os.getenv("DISCORD_CLIENT_SECRET")
        ),
    }


@app.get("/")
def serve_home():
    return FileResponse(FRONTEND_DIR / "index.html")


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")