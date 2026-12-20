"""Username derivation: firstname.lastname, ASCII only, max. 20 characters (sAMAccountName)."""
import pytest

import ad_api


@pytest.mark.parametrize(
    ("given", "surname", "expected"),
    [
        # German umlauts and sharp s follow the DIN 5007-2 convention (ä -> ae)
        ("Jürgen", "Müller", "juergen.mueller"),
        ("Änne", "Öztürk", "aenne.oeztuerk"),
        ("Gregor", "Weiß", "gregor.weiss"),
        ("GRETA", "STRAUSS", "greta.strauss"),
        # other diacritics are stripped
        ("Zoë", "Lefèvre", "zoe.lefevre"),
        ("José", "Peña", "jose.pena"),
        ("Łukasz", "Wójcik", "lukasz.wojcik"),
        ("Søren", "Kierkegård", "soeren.kierkegard"),
        # double names
        ("Anna Maria", "Schmidt", "anna-maria.schmidt"),
        ("Hans-Peter", "Meyer", "hans-peter.meyer"),
        ("Lisa", "van der Berg", "lisa.van-der-berg"),
        # apostrophes and stray whitespace
        ("Sean", "O'Brien", "sean.obrien"),
        ("  Tom ", " Ford  ", "tom.ford"),
    ],
)
def test_username_base(given, surname, expected):
    assert ad_api.username_base(given, surname) == expected


def test_decomposed_umlaut_is_treated_like_composed():
    # "u" + COMBINING DIAERESIS (macOS, some HR exports) must also become "ue"
    assert ad_api.username_base("Ju\u0308rgen", "Mu\u0308ller") == "juergen.mueller"


def test_truncated_to_20_characters_without_trailing_separator():
    base = ad_api.username_base("Jürgen", "Müller-Lüdenscheidt")
    assert base == "juergen.mueller-lued"
    assert len(base) == 20
    # cut right after the separator -> separator is dropped
    assert ad_api.username_base("Maximilian", "Kowalski-Schmidt") == "maximilian.kowalski"


@pytest.mark.parametrize("given,surname", [("Jürgen", "Müller-Lüdenscheidt"), ("A", "B"), ("Bartholomäus", "Xu")])
def test_base_always_valid_sam_account_name(given, surname):
    base = ad_api.username_base(given, surname)
    assert len(base) <= 20
    assert ad_api.RE_USERNAME.match(base)


@pytest.mark.parametrize("given,surname", [("李", "王"), ("", "Müller"), ("Jürgen", "'"), ("---", "Meyer")])
def test_unconvertible_names_are_rejected(given, surname):
    with pytest.raises(ad_api.ApiError) as e:
        ad_api.username_base(given, surname)
    assert e.value.status == 400


def test_collision_appends_counter():
    taken = {"anna.schmidt", "anna.schmidt2"}
    assert ad_api.first_free_username("anna.schmidt", taken.__contains__) == "anna.schmidt3"


def test_collision_suffix_stays_within_20_characters():
    base = "juergen.mueller-lued"  # already 20 characters
    taken = {base} | {f"juergen.mueller-lue{i}" for i in range(2, 10)}
    free = ad_api.first_free_username(base, taken.__contains__)
    assert free == "juergen.mueller-lu10"
    assert len(free) == 20


def test_collision_never_ends_in_separator_before_counter():
    # 19 characters, the 19th is a dot after shortening -> no "anna.2" style dot+digit artefacts
    candidates = list(ad_api.username_candidates("abcdefghijklmnopqr.s"))
    assert candidates[1] == "abcdefghijklmnopqr2"
    assert all(len(c) <= 20 for c in candidates)


def test_no_free_username_gives_409():
    with pytest.raises(ad_api.ApiError) as e:
        ad_api.first_free_username("a.b", lambda _: True)
    assert e.value.status == 409
