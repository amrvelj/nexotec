"""KAN-1028 — the label the server builds for a configuration says each part
once, by the same rule as the SPA's `vehicleLabels.ts` (KAN-919). The cases
are `vehicleLabels.test.ts`'s, one for one, plus the stored label itself."""

from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.services.configuration_host import configuration_label
from app.vehicle.services.vehicle_label import (
    ends_with_words,
    vehicle_label,
    vehicle_label_parts,
    without_leading_words,
)


def test_says_the_brand_once_when_the_model_description_repeats_it():
    assert vehicle_label(["Test Marke", "Test Marke Prüfling Evo 2.0"]) == "Test Marke Prüfling Evo 2.0"
    assert vehicle_label(["Testmarke", "TESTMARKE Prüfling"]) == "Testmarke Prüfling"


def test_says_the_model_once_when_the_variant_name_repeats_it():
    assert vehicle_label(["Testmarke", "Prüfling", "Prüfling GT 2.0"]) == "Testmarke Prüfling GT 2.0"
    assert vehicle_label(["Testmarke", "Prüfling", "Testmarke Prüfling GT"]) == "Testmarke Prüfling GT"


def test_leaves_out_a_trim_the_variant_name_already_ends_with():
    assert vehicle_label(["Testmarke", "Prüfling", "2.0 T 300 S", "S"]) == "Testmarke Prüfling 2.0 T 300 S"
    assert vehicle_label(["Testmarke", "Prüfling", "2.0 T 300", "S"]) == "Testmarke Prüfling 2.0 T 300 S"


def test_never_drops_a_word_from_the_middle_and_skips_empty_parts():
    assert vehicle_label(["Testmarke", None, "Sport Prüfling", ""]) == "Testmarke Sport Prüfling"
    assert vehicle_label(["Testmarke", "Prüfling", "Prüflingsport"]) == "Testmarke Prüfling Prüflingsport"


def test_parts_stay_apart_minus_what_an_earlier_part_said():
    assert vehicle_label_parts(["Testmarke", "Prüfling", "Prüfling 2.0 T 300 S", "S"]) == [
        "Testmarke",
        "Prüfling",
        "2.0 T 300 S",
    ]


def test_the_word_helpers_match_whole_words_only():
    assert without_leading_words("Test", "Testmarke Prüfling") == "Testmarke Prüfling"
    assert without_leading_words(None, "Prüfling") == "Prüfling"
    assert ends_with_words("2.0 T 300 S", "s") is True
    assert ends_with_words("2.0 T 300S", "S") is False


def test_a_configuration_whose_variant_repeats_its_model_is_named_once():
    config = VehicleConfiguration(
        brand_display_name="Testmarke", model_group_name="Prüfling", variant_name="Prüfling GTI"
    )
    assert configuration_label(config) == "Testmarke Prüfling GTI"


def test_a_configuration_without_parts_keeps_its_fallbacks():
    assert configuration_label(VehicleConfiguration(catalogue_variant_label="Katalogname")) == "Katalogname"
    assert configuration_label(VehicleConfiguration()) == "—"
