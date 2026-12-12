"""Display-only split of a medication name into its name and its presentation.

The catalog stores one free text per item ("DICLOFENAC 75 MG AMPOLLA"). The
billing list shows the dose and the dosage form on a quieter second line; the
stored name, the search, the favorites and the receipt keep the full text.
"""

import re

_UNITS = "MCG|MG|GR|GM|G|ML|L|UI|UND|UDS|KCAL|OZ|ONZ|KG|MEQ|CC"
_FORMS = (
    "AMPOLLAS?|AMP|VIAL(?:ES)?|INYECTABLE|INY|TABLETAS?|TAB|JARABE|"
    "SUPOSITORIOS?|SUPOS|CREMA|POMADA|LOCI[OÓ]N|CHAMP[UÚ]|GOTAS|FRASCO|FCO|"
    "FRAC|BOLSA|SOBRES?|[OÓ]VULOS?|SUSPENSI[OÓ]N|POLVO|C[AÁ]PSULAS?|"
    "BLISTER|LATA|TUBO|TARRO|DOSIS|SOLUCI[OÓ]N"
)
# Only medications carry a dose and a dosage form inside their name.
PRESENTATION_CATEGORIES = frozenset({"Medicamentos"})
_LETTER = "A-Za-zÁÉÍÓÚÜÑáéíóúüñ"
_NUMBER = r"\d[\d.,/–-]*"
_WORD_END = rf"(?![{_LETTER}])"
_FORM_WORD = re.compile(rf"(?:{_FORMS}){_WORD_END}", re.IGNORECASE)
_UNIT_WORD = re.compile(rf"(?:{_UNITS}){_WORD_END}", re.IGNORECASE)
_DOSE = re.compile(rf"{_NUMBER}(?:(?:{_UNITS}){_WORD_END}|{_FORMS})", re.IGNORECASE)
_BARE_NUMBER = re.compile(rf"{_NUMBER}$")
# A name may not end on these: "AGUA PARA" / "INYECTABLE" would read broken.
_CONNECTORS = {"DE", "DEL", "PARA", "CON", "AL", "SIN", "Y", "+", "/", "X"}
_EDGES = " ,;/"


def _starts_presentation(word, following):
    if "%" in word or following.startswith("%"):
        # A concentration ("SALINA 0.9%") names the product; it stays above.
        return False
    if _FORM_WORD.match(word) or _DOSE.match(word):
        return True
    return bool(
        _BARE_NUMBER.match(word)
        and (_UNIT_WORD.match(following) or _FORM_WORD.match(following))
    )


def split_item_presentation(name):
    """Return ``(name, presentation)``; the presentation is "" when none is told."""
    text = " ".join(str(name or "").split())
    words = text.split(" ")
    depth = 0
    for index, word in enumerate(words):
        inside = depth > 0 or word.startswith("(")
        depth = max(0, depth + word.count("(") - word.count(")"))
        if index == 0 or inside:
            continue
        following = words[index + 1] if index + 1 < len(words) else ""
        if not _starts_presentation(word.lstrip("/"), following.lstrip("/")):
            continue
        head = words[:index]
        if head[-1].upper() == "EN" and len(head) > 1:
            # "MISOPROSTOL EN TABLETA": the preposition belongs to the form.
            head, index = head[:-1], index - 1
        while len(head) > 1 and head[-1][0].isdigit() and "%" not in head[-1]:
            # "1Y5 000,000 UDS": the figure started one word earlier.
            head, index = head[:-1], index - 1
        if head[-1].upper() in _CONNECTORS:
            continue
        title = " ".join(head).rstrip(_EDGES)
        detail = " ".join(words[index:]).strip(_EDGES)
        if not title or not detail:
            continue
        return title, re.sub(r"\s*,\s+", " · ", detail)
    return text, ""


def item_presentation(category, name):
    """The two lines the billing list shows for an item of ``category``."""
    if category not in PRESENTATION_CATEGORIES:
        return str(name), ""
    return split_item_presentation(name)
