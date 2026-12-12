"""Portable VPM rules. Never serialize an AppSettings object here."""
import json

from .capture_areas import valid_areas, valid_signatures
from .search_options import valid_preferences


def encode_profile(preferences, areas, signatures):
    data = {"version": 1, "preferences": preferences, "areas": areas, "signatures": signatures}
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2)
    decode_profile(encoded)
    return encoded


def decode_profile(encoded):
    if len(encoded) > 32768:
        raise ValueError("Filen er for stor for et VPM-oppsett.")
    data = json.loads(encoded)
    if (not isinstance(data, dict) or set(data) != {"version", "preferences", "areas", "signatures"}
            or type(data["version"]) is not int or data["version"] != 1
            or not valid_preferences(data["preferences"]) or not valid_areas(data["areas"])
            or not valid_signatures(data["signatures"], data["areas"])):
        raise ValueError("Ukjent eller ugyldig VPM-oppsett.")
    return data["preferences"], data["areas"], data["signatures"]
