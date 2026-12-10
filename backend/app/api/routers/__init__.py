"""Agregasi semua router API v1."""

from fastapi import APIRouter

from app.api.routers import (
    admin,
    access_requests,
    alerts,
    assistant,
    assistant_library,
    auth,
    classrooms,
    devbox,
    feedback,
    google_auth,
    interactive,
    jobs,
    lint,
    monitoring,
    notifications,
    ollama_keys,
    sso,
    system,
    tensorboard,
    users,
    vram_borrow,
    web_apps,
)

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(sso.router, prefix="/auth/sso", tags=["sso"])
api_router.include_router(google_auth.router, prefix="/auth/google", tags=["google"])
api_router.include_router(access_requests.router, prefix="/access-requests", tags=["access-requests"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(jobs.router, prefix="/jobs", tags=["jobs"])
api_router.include_router(lint.router, prefix="/lint", tags=["lint"])
api_router.include_router(interactive.router, prefix="/interactive", tags=["interactive"])
api_router.include_router(devbox.router, prefix="/devbox", tags=["devbox"])
api_router.include_router(assistant.router, prefix="/assistant", tags=["assistant"])
api_router.include_router(
    assistant_library.router, prefix="/assistant/library", tags=["assistant-library"]
)
api_router.include_router(monitoring.router, prefix="/monitoring", tags=["monitoring"])
api_router.include_router(notifications.router, prefix="/notifications", tags=["notifications"])
api_router.include_router(classrooms.router, prefix="/classrooms", tags=["classrooms"])
api_router.include_router(feedback.router, prefix="/feedback", tags=["feedback"])
api_router.include_router(system.router, prefix="/system", tags=["system"])
api_router.include_router(admin.router, prefix="/admin", tags=["admin"])
api_router.include_router(alerts.router, prefix="/admin/alerts", tags=["alerts"])
api_router.include_router(ollama_keys.router, prefix="/admin/ollama-keys", tags=["ollama-keys"])
api_router.include_router(vram_borrow.router, prefix="/vram-pocket", tags=["vram-pocket"])
api_router.include_router(tensorboard.router, prefix="/tensorboard", tags=["tensorboard"])
api_router.include_router(web_apps.router, prefix="/web-apps", tags=["web-apps"])
api_router.include_router(web_apps.admin_router, prefix="/admin/web-apps", tags=["web-apps"])
