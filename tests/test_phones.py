import pytest

from youpii.phones import PhoneError, normalize


@pytest.mark.parametrize(
    "number, pays, expected",
    [
        ("0197000000", "Bénin", "+229 01 97 00 00 00"),
        ("01 97 00 00 00", "Benin", "+229 01 97 00 00 00"),
        ("+229 01 97 00 00 00", "Togo", "+229 01 97 00 00 00"),
        ("00229 0197000000", "", "+229 01 97 00 00 00"),
        ("+55 41 99752 7702", "Bénin", "+5541997527702"),
        ("+225 07 07 07 07 07", "Côte d'Ivoire", "+2250707070707"),
        ("", "Bénin", ""),
    ],
)
def test_valid_numbers(number, pays, expected):
    assert normalize(number, pays) == expected


def test_old_eight_digit_benin_number_explains_new_prefix():
    with pytest.raises(PhoneError, match="ajouter 01"):
        normalize("97 00 00 00", "Bénin")


def test_foreign_looking_number_in_benin_asks_for_country_code():
    with pytest.raises(PhoneError, match="indicatif"):
        normalize("41997527702", "Bénin")


def test_local_number_outside_benin_needs_country_code():
    with pytest.raises(PhoneError, match="indicatif"):
        normalize("0707070707", "Côte d'Ivoire")


def test_letters_rejected():
    with pytest.raises(PhoneError):
        normalize("01 97 AB 00 00", "Bénin")
