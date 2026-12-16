from app.core.firebase import db

DEFAULTS = {
    "commissionPercentBps": 0,    # 250 = 2.5%
    "commissionFlatPesewas": 0,   # per cylinder, 100 = GHS 1.00
}


def get_platform_settings() -> dict:
    snap = db().collection("settings").document("platform").get()
    data = snap.to_dict() if snap.exists else {}
    return {**DEFAULTS, **{k: data[k] for k in DEFAULTS if k in data}}
