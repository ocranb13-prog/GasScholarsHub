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