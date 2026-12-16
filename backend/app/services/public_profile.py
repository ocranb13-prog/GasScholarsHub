from app.core.firebase import SERVER_TIMESTAMP, db

# The ONLY station fields customers may ever see. Owner contact details, licence numbers,
# payout codes and review metadata stay in the private `stations` document.
PUBLIC_FIELDS = ("businessName", "region", "district", "address", "ghanaPostGps", "location")


def sync_public_profile(station_id: str, station: dict) -> None:
    """Keep stationPublic/{id} in step with the station's status: present only while approved."""
    ref = db().collection("stationPublic").document(station_id)
    if station.get("status") == "approved":
        data = {k: station[k] for k in PUBLIC_FIELDS if k in station}
        ref.set({**data, "updatedAt": SERVER_TIMESTAMP})
    else:
        ref.delete()
