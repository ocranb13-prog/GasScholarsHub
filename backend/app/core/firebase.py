import json
import os

import firebase_admin
from firebase_admin import credentials, firestore

from app.core.config import get_settings


def init_firebase() -> None:
    if firebase_admin._apps:
        return

    settings = get_settings()
    credentials_json = os.getenv("FIREBASE_CREDENTIALS_JSON")

    if credentials_json:
        service_account_info = json.loads(credentials_json)
        cred = credentials.Certificate(service_account_info)

        firebase_admin.initialize_app(
            cred,
            options={"projectId": settings.firebase_project_id},
        )
    else:
        firebase_admin.initialize_app(
            options={"projectId": settings.firebase_project_id}
        )


def db():
    return firestore.client()


SERVER_TIMESTAMP = firestore.SERVER_TIMESTAMP