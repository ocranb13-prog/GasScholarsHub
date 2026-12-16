import firebase_admin
from firebase_admin import firestore

from app.core.config import get_settings


def init_firebase() -> None:
    """Initialise the Admin SDK once. Uses Application Default Credentials
    (GOOGLE_APPLICATION_CREDENTIALS locally, the attached service account on Cloud Run)."""
    if firebase_admin._apps:
        return
    settings = get_settings()
    firebase_admin.initialize_app(options={"projectId": settings.firebase_project_id})


def db():
    return firestore.client()


SERVER_TIMESTAMP = firestore.SERVER_TIMESTAMP
