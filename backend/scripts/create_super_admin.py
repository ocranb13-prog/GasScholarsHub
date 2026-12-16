"""Create the FIRST Super Admin. Run once, from the backend folder:

    python -m scripts.create_super_admin --email admin@scholarshub.example --name "Scholars Hub Admin"

The password is prompted for (never passed on the command line or stored).
Further super admins are created from the Super Admin dashboard.
"""
import argparse
import getpass
import sys

from firebase_admin import auth

from app.core.firebase import SERVER_TIMESTAMP, db, init_firebase


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()

    init_firebase()

    existing = list(db().collection("users").where("role", "==", "super_admin").limit(1).stream())
    if existing:
        print("A super admin already exists. Create more from the dashboard.")
        return 1

    password = getpass.getpass("Password (min 12 characters): ")
    if len(password) < 12 or password != getpass.getpass("Repeat password: "):
        print("Passwords must match and be at least 12 characters.")
        return 1

    user = auth.create_user(email=args.email, password=password, display_name=args.name)
    auth.set_custom_user_claims(user.uid, {"role": "super_admin"})
    db().collection("users").document(user.uid).set(
        {
            "uid": user.uid,
            "role": "super_admin",
            "status": "active",
            "name": args.name,
            "email": args.email,
            "phone": None,
            "createdAt": SERVER_TIMESTAMP,
        }
    )
    db().collection("auditLogs").add(
        {
            "actorUid": None,
            "actorRole": "system",
            "action": "user.first_super_admin_created",
            "targetType": "user",
            "targetId": user.uid,
            "before": None,
            "after": {"email": args.email},
            "ip": None,
            "at": SERVER_TIMESTAMP,
        }
    )
    print(f"Super admin created: {args.email} (uid {user.uid})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
