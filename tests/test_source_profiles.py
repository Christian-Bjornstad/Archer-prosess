import json
import pytest
from archer_processor.services.source_profiles import encode_profile, decode_profile
from archer_processor.services.capture_areas import check_record_url, structure_signature


def test_profile_contains_only_rules_and_no_local_state():
    rules = ({"ClinVar:dup": "transcript"}, {"Franklin": ["#info"], "COSMIC": ["#table"]}, {})
    encoded = encode_profile(*rules)
    assert decode_profile(encoded) == rules
    for unexpected in (dict(username="x"), dict(version=999), dict(areas={"MTBP": ["#sample"]}),
                       dict(areas={"Franklin": ["body > div"]}), dict(signatures={"Franklin": "bad"})):
        with pytest.raises(ValueError):
            decode_profile(json.dumps({**json.loads(encoded), **unexpected}))


def test_structure_ignores_position_but_detects_repurposed_section():
    box = dict(key="#info", x=5, y=2, width=600, height=122, kind="section:table")
    layout = {"boxes": {"#info": box}}
    sig = structure_signature(layout, ["#info"])
    box["y"] = 999
    assert structure_signature(layout, ["#info"]) == sig
    box["kind"] = "section:article"
    assert structure_signature(layout, ["#info"]) != sig


@pytest.mark.parametrize("db,url", [
    ("COSMIC","https://cancer.sanger.ac.uk/cosmic/mutation/overview?genome=37&id=99"),
    ("Franklin","https://franklin.genoox.com/clinical-db/variant/snpTumor/chr17-1-C-G"),
])
def test_record_gate(db, url):
    check_record_url(db, url)
    with pytest.raises(ValueError):
        check_record_url(db, url.split("/")[0]+"//"+url.split("/")[2]+"/login")
