"""Name and presentation of a medication are split for display only."""

import itertools

import pytest

from catalog_item_presentation import (
    display_case,
    item_presentation,
    split_item_presentation,
)

SPLIT = [
    ("DICLOFENAC 75 MG", "DICLOFENAC", "75 MG"),
    ("Diclofenac 75 mg Ampolla", "Diclofenac", "75 mg Ampolla"),
    ("FENDRAMIN 1 AMP", "FENDRAMIN", "1 AMP"),
    ("OMEPRAZOL 40 MG", "OMEPRAZOL", "40 MG"),
    ("KETOCONAZOL CREMA", "KETOCONAZOL", "CREMA"),
    ("AMPICILINA AMPOLLA 1 G", "AMPICILINA", "AMPOLLA 1 G"),
    ("ACETAMINOFÉN JARABE 120 ML", "ACETAMINOFÉN", "JARABE 120 ML"),
    ("BICARBONATO DE CALCIO 1GR", "BICARBONATO DE CALCIO", "1GR"),
    ("P. BENZATINICA 1.200UI", "P. BENZATINICA", "1.200UI"),
    ("TRIMETOPRIM-SULFA 800/160 MG", "TRIMETOPRIM-SULFA", "800/160 MG"),
    ("ACIDO TRANEXANICO 1AMP (PAUCET 500MG)", "ACIDO TRANEXANICO", "1AMP (PAUCET 500MG)"),
    ("HIAMINOL FCO/16 ONZ", "HIAMINOL", "FCO/16 ONZ"),
    ("NEBULIZAR CON BUDESONIDE 1 Vial", "NEBULIZAR CON BUDESONIDE", "1 Vial"),
    ("VITAMINA B12 10 ML", "VITAMINA B12", "10 ML"),
    ("VITAMINA E 400 MG", "VITAMINA E", "400 MG"),
    (
        "HIDROCORTISONA INYECTABLE IV/IM 100 MG, VIAL",
        "HIDROCORTISONA",
        "INYECTABLE IV/IM 100 MG · VIAL",
    ),
    (
        "DIMENHIDRINATO 50 MG/ML, AMPOLLA 1 ML (DRAMIDON)",
        "DIMENHIDRINATO",
        "50 MG/ML · AMPOLLA 1 ML (DRAMIDON)",
    ),
    (
        "METRONIDAZOL SOLUCIÓN INYECTABLE IV 5 MG/ML, FRASCO 100 ML",
        "METRONIDAZOL",
        "SOLUCIÓN INYECTABLE IV 5 MG/ML · FRASCO 100 ML",
    ),
    (
        "HEPARINA SÓDICA INYECTABLE IV/SC 5,000 UI/ML, VIAL 5 ML",
        "HEPARINA SÓDICA",
        "INYECTABLE IV/SC 5,000 UI/ML · VIAL 5 ML",
    ),
    ("CATAPRESAN (KARPATIL) 0.100 MG", "CATAPRESAN (KARPATIL)", "0.100 MG"),
    ("EPINEFINA ( ADRENALINA ) 1 MG/ ML / AMP", "EPINEFINA ( ADRENALINA )", "1 MG/ ML / AMP"),
    (
        "COMPLEJO B (B1+B2+B6+NICOTINAMIDA), INYECTABLE IV/IM",
        "COMPLEJO B (B1+B2+B6+NICOTINAMIDA)",
        "INYECTABLE IV/IM",
    ),
    ("SEVOFLURANO, FRASCO 250 ML", "SEVOFLURANO", "FRASCO 250 ML"),
    ("MISOPROSTOL EN TABLETA", "MISOPROSTOL", "EN TABLETA"),
    ("PENICILINA CRISTALINA 1Y5 000,000 UDS", "PENICILINA CRISTALINA", "1Y5 000,000 UDS"),
]

# A concentration names the product, so it stays on the first line.
CONCENTRATION = [
    ("SOLUCION SALINA 0.9% 1000 ML", "SOLUCION SALINA 0.9%", "1000 ML"),
    ("SOL. MIXTA 0.33% 1000 ML", "SOL. MIXTA 0.33%", "1000 ML"),
    ("SOLUCIÓN DEXTROSA 5%, 1000 ML", "SOLUCIÓN DEXTROSA 5%", "1000 ML"),
    ("SOLUCION AL SALINA 0.45 % 1000ML", "SOLUCION AL SALINA 0.45 %", "1000ML"),
    ("CLORURO SÓDICO 0.9% , 100 ML INYECTABLE IV", "CLORURO SÓDICO 0.9%", "100 ML INYECTABLE IV"),
    ("DEXTROSA AL 50% AMPOLLA", "DEXTROSA AL 50%", "AMPOLLA"),
    (
        "SOLUCIÓN DEXTROSA AL 5% EN SALINA 0.33%, 1000 ML",
        "SOLUCIÓN DEXTROSA AL 5% EN SALINA 0.33%",
        "1000 ML",
    ),
    ("PERMETRINA CREMA 5%, TUBO 30 G", "PERMETRINA", "CREMA 5% · TUBO 30 G"),
]

# Nothing to separate, or a cut that would leave a broken name.
WHOLE = [
    "AMBROXOL",
    "METAMIZOL DIPIRONA",
    "INSULINA NPH",
    "VITAMINA K",
    "ÓXIDO DE ZINC",
    "SULFA F + A",
    "no medicado",
    "SOLUCION DESTROSA 5 %",
    "SOLUCION AL SALINA 0.45 %",
    "PREGABALINA 300M",
    "PENICILINA CRISTALINA (1Y 5 000,000)",
    "PENICILINA CRISTALINA 1 Y 5,000,000 UI",
    "TUBO ENDOTRAQUEAL",
    "AMPOLLA",
    "500 MG",
    "",
]


@pytest.mark.parametrize("name,title,detail", SPLIT + CONCENTRATION)
def test_presentation_moves_to_the_second_line(name, title, detail):
    assert split_item_presentation(name) == (title, detail)


@pytest.mark.parametrize("name", WHOLE)
def test_names_without_a_presentation_stay_whole(name):
    assert split_item_presentation(name) == (name, "")


def test_a_name_never_ends_on_a_dangling_connector():
    assert split_item_presentation("AGUA PARA INYECTABLE 5 ML, AMPOLLA PLÁSTICA") == (
        "AGUA PARA INYECTABLE",
        "5 ML · AMPOLLA PLÁSTICA",
    )
    assert split_item_presentation("JERINGA DE 10 ML") == ("JERINGA DE 10 ML", "")
    assert split_item_presentation("SULFATO DE MAGNESIO 1 G/AMPOLLA") == (
        "SULFATO DE MAGNESIO",
        "1 G/AMPOLLA",
    )


@pytest.mark.parametrize(
    "name", [case[0] for case in SPLIT + CONCENTRATION] + WHOLE
)
def test_the_two_lines_keep_every_word_of_the_stored_name_in_order(name):
    def letters(text):
        return "".join(ch for ch in text if ch not in " ,;/·")

    title, detail = split_item_presentation(name)
    assert letters(title + detail) == letters(name)
    assert title == title.strip() and detail == detail.strip()
    assert title or not name


def test_only_medications_are_split():
    assert item_presentation("Medicamentos", "JERINGA 5 ML") == ("Jeringa", "5 ML")
    for category in ("Materiales", "Laboratorios", "Imágenes", "Procedimientos",
                     "Honorarios", None):
        assert item_presentation(category, "JERINGA 5 ML") == ("Jeringa 5 ML", "")
        assert item_presentation(category, "SUTURA 3CM") == ("Sutura 3CM", "")


@pytest.mark.parametrize(
    "stored, shown",
    [
        ("DICLOFENAC", "Diclofenac"),
        ("HIDROCORTISONA INYECTABLE IV/IM 100 MG", "Hidrocortisona inyectable IV/IM 100 MG"),
        ("50 MG/ML AMPOLLA 1 ML (DRAMIDON)", "50 MG/ML ampolla 1 ML (Dramidon)"),
        ("TAC DE CRANEO SIMPLE", "TAC de craneo simple"),
        ("RX DE TORAX PA", "RX de torax PA"),
        ("GLUCOSA/UREA", "Glucosa/urea"),
        ("AMOXICILINA+CLAVULANICO 1 G", "Amoxicilina+clavulanico 1 G"),
        ("SULFATO + GENTAMICINA", "Sulfato + gentamicina"),
        ("SANGRE O+", "Sangre O+"),
        ("(HIERRO+ACIDO/FOLICO)", "(Hierro+acido/folico)"),
        ("+", "+"),
        ("/", "/"),
        ("Sonda Foley", "Sonda Foley"),
        ("", ""),
    ],
)
def test_display_case_keeps_units_and_abbreviations(stored, shown):
    assert display_case(stored) == shown


def test_irregular_input_is_returned_without_failing():
    assert split_item_presentation(None) == ("", "")
    assert split_item_presentation("  DICLOFENAC   75   MG  ") == ("DICLOFENAC", "75 MG")
    assert split_item_presentation("((( 5 MG") == ("((( 5 MG", "")


def test_any_stored_text_can_be_displayed():
    """1.3.27 did not start when a catalog item contained a plus sign."""
    pieces = ("", "A", "ACIDO", "5", "+", "/", "(", ")", "%", "-", ",", ".", " ")
    for parts in itertools.product(pieces, repeat=4):
        text = "".join(parts)
        assert display_case(text).upper() == text
