"""Portable VPM rules. Never serialize an AppSettings object here."""
import json

from .capture_areas import valid_areas, valid_signatures
from .edge_actions import valid_actions
from .search_options import valid_preferences


def encode_profile(preferences, areas, signatures, actions=None):
    data = {"version": 1, "preferences": preferences, "areas": areas, "signatures": signatures}
    if actions is not None:
        data.update(version=2, actions=actions)
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2)
    decode_profile(encoded)
    return encoded


def decode_profile(encoded):
    if len(encoded) > 65536:
        raise ValueError("Filen er for stor for et VPM-oppsett.")
    data = json.loads(encoded)
    version = data.get("version") if isinstance(data, dict) else None
    keys = {"version", "preferences", "areas", "signatures"}
    if version == 2:
        keys.add("actions")
    if (type(version) is not int or version not in (1, 2) or set(data) != keys
            or not valid_preferences(data["preferences"]) or not valid_areas(data["areas"])
            or not valid_actions(data.get("actions", {}), data["areas"])
            or not valid_signatures(data["signatures"], data["areas"])):
        raise ValueError("Ukjent eller ugyldig VPM-oppsett.")
    rules = data["preferences"], data["areas"], data["signatures"]
    return (*rules, data["actions"]) if version == 2 else rules
