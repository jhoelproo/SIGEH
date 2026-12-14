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


# Short words that are ordinary Spanish; any other short word is treated as
# an abbreviation or a unit ("IV", "MG", "TAC", "RX") and keeps its capitals.
_SMALL_WORDS = {
    "A", "AL", "CON", "DE", "DEL", "EL", "EN", "LA", "LAS", "LOS", "O", "POR",
    "SIN", "UN", "UNA", "Y", "PARA", "QUE", "SU", "NO", "DOS", "OJO", "PIE",
    "MES", "DIA", "DÍA", "GEL", "KIT", "RED", "SAL", "USO", "VIA", "VÍA",
    "TOS", "PIEL", "MANO",
}


def _display_word(word):
    core = word.strip("()[],;.:")
    if not core or any(char.isdigit() for char in core):
        return word
    if "+" in core:
        # "AMOXICILINA+CLAVULANICO"; short parts are codes ("O+", "A+D").
        return "".join(
            part if len(part) <= 3 else _display_word(part)
            for part in re.split(r"([+/])", word)
        )
    if "/" in core:
        return "/".join(_display_word(part) for part in word.split("/"))
    if len(core) <= 3 and core.upper() not in _SMALL_WORDS:
        return word
    return word.lower()


def display_case(text, *, capitalize=True):
    """Sentence case for a catalog text stored in capitals; display only.

    "HIDROCORTISONA INYECTABLE IV/IM 100 MG" reads "Hidrocortisona inyectable
    IV/IM 100 MG": figures, units and abbreviations keep their capitals, and a
    text that already mixes cases is left exactly as stored.
    """
    text = str(text or "")
    if not text or text != text.upper():
        return text
    words = [_display_word(word) for word in text.split(" ")]
    result = " ".join(words)
    # The first letter of the text and of a parenthesis ("(Dramidon)") is capital.
    result = re.sub(
        r"\((\w)", lambda found: "(" + found.group(1).upper(), result
    )
    if capitalize:
        for index, char in enumerate(result):
            if char.isalpha():
                result = result[:index] + char.upper() + result[index + 1 :]
                break
    return result


def item_presentation(category, name):
    """The two lines the billing list shows for an item of ``category``."""
    if category not in PRESENTATION_CATEGORIES:
        return display_case(name), ""
    title, detail = split_item_presentation(name)
    return display_case(title), display_case(detail)
