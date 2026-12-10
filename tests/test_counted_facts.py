"""Counted facts reach the site (D-342): "2 branches" makes two branch cards, and plural names read as one item."""
from agents.planning.content_schema import MAX_SIZED_LIST, list_sizes, sample_content
from agents.planning.data_patterns import one
from agents.state import BusinessFact, ContentField, Need, PlannedComponent


def _branches(n: str, sure: bool = True) -> BusinessFact:
    return BusinessFact(key="count", value=n, owner_words="we have two branches", sure=sure,
                        unit="branches", sizes="location-map")


def _sections():
    return [PlannedComponent(section_id="contact.map", page="contact", component_id="location-map",
                             feature_id="location-map"),
            PlannedComponent(section_id="home.team", page="home", component_id="team", feature_id="team")]


def _fields():
    item = [Need(name="name", kind="fact", type="text")]
    return [ContentField(key="branches", label="Branches", kind="list", item_fields=item, needed_by=["contact.map"]),
            ContentField(key="members", label="Team", kind="list", item_fields=item, needed_by=["home.team"])]


def test_a_counted_fact_sizes_only_its_own_list():
    sample = sample_content(_fields(), "restaurant", list_sizes(_sections(), [_branches("2")]))
    assert len(sample["branches"]) == 2 and len(sample["members"]) == 3


def test_a_huge_count_is_capped_and_an_unsure_one_is_ignored():
    assert list_sizes(_sections(), [_branches("200")]) == {"contact.map": MAX_SIZED_LIST}
    assert list_sizes(_sections(), [_branches("2", sure=False)]) == {}
    assert list_sizes(_sections(), [_branches("two")]) == {}


def test_plural_names_read_as_one_item():
    assert [one(w) for w in ("branches", "boxes", "classes", "dishes", "stylists", "categories", "class")] == \
        ["branch", "box", "class", "dish", "stylist", "category", "class"]


def test_a_typed_fact_that_brings_its_feature_in_sizes_that_features_list():
    branches = BusinessFact(key="branches", value="2", owner_words="two branches", sure=True)
    assert list_sizes(_sections(), [branches], {"location-map": "branches"}) == {"contact.map": 2}
