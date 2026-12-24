"""Read the items and prices of a Word price list.

The document is read from top to bottom, so a heading applies to the lines and
the tables below it. Nothing unclear is decided in silence: an item with a
doubtful price says why, and a line with figures that cannot be imported is
returned with the reason.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from billing_money import money

# The word that names each category in a heading. "CINTA MEDICA" is not one.
_CATEGORY_WORDS = {
    "Medicamentos": re.compile(r"\bmedic(?![oa]s?\b)"),
    "Materiales": re.compile(r"\bmaterial"),
    "Laboratorios": re.compile(r"\blaborat"),
    "Imágenes": re.compile(r"\bimagen"),
    "Procedimientos": re.compile(r"\bproced"),
    "Honorarios": re.compile(r"\bhonorario"),
}
_UNIVERSAL = ("Medicamentos", "Materiales")
_LONGEST_HEADING = 12  # Words. A longer text is a note that mentions a category.

_SPELLING = {
    "ACIDO": "ÁCIDO",
    "ACETILISTEINA": "ACETILCISTEÍNA",
    "ACETLCISTEINA": "ACETILCISTEÍNA",
    "AMITROTILINA": "AMITRIPTILINA",
    "AMOXICIINA": "AMOXICILINA",
    "CALVULAMICO": "CLAVULÁNICO",
    "CANULA": "CÁNULA",
    "CATETER": "CATÉTER",
    "CARVELIDOL": "CARVEDILOL",
    "CEFEPINE": "CEFEPIMA",
    "CEFTRIAZONA": "CEFTRIAXONA",
    "CIPROFLAXACINA": "CIPROFLOXACINA",
    "DEXAMETOZONA": "DEXAMETASONA",
    "DIAZEPAN": "DIAZEPAM",
    "DICLOXOCILINA": "DICLOXACILINA",
    "EPINEFINA": "EPINEFRINA",
    "ESTERIL": "ESTÉRIL",
    "ERITROPROYECTINA": "ERITROPOYETINA",
    "FENTANYLO": "FENTANILO",
    "GANMAGLOBULINA": "GAMMAGLOBULINA",
    "IBERSARTAN": "IRBESARTÁN",
    "IBUPREFENO": "IBUPROFENO",
    "IMIPENEN": "IMIPENEM",
    "KETEROLACO": "KETOROLACO",
    "LEVETITACETAM": "LEVETIRACETAM",
    "MEROPENEN": "MEROPENEM",
    "MIDAZOLAN": "MIDAZOLAM",
    "OMEPREZOL": "OMEPRAZOL",
    "OXIGENO": "OXÍGENO",
    "PEDIATRICO": "PEDIÁTRICO",
    "QUIROFANO": "QUIRÓFANO",
    "RISPERIDENA": "RISPERIDONA",
    "SOLUCION DESTROSA": "SOLUCIÓN DEXTROSA",
    "SOLUCION": "SOLUCIÓN",
    "SULFATO DE MAGENSIO": "SULFATO DE MAGNESIO",
    "SURFARCTANTE": "SURFACTANTE",
    "SEVOFLUXANO": "SEVOFLURANO",
    "TRIMETROPIN": "TRIMETOPRIM",
    "VIAS": "VÍAS",
}

_ACCENTS = str.maketrans("áéíóúü", "aeiouu")
_BULLET = re.compile(r"^[\s•·●▪◦*\-–—]+")
_LETTER = re.compile(r"[^\W\d_]")
_PRICE = re.compile(r"\$\s*(\d[\d.,]*)")
_NAMED_PRICE = re.compile(r"[^\W\d_].*?\$\s*\d", re.S)
# A cell with nothing but an amount.
_AMOUNT = re.compile(
    r"(?:rd|dop)?\s*\$?\s*(\d[\d.,]*)\s*(?:c/u\.?|cada un[oa]|pesos|dop|rd)?", re.I
)
_NUMBER = re.compile(r"\d[\d.,]*")
_FINAL_NUMBER = re.compile(
    r"(.*?\S)(\t+|\s*[.…_]{3,}\s*|\s*[-–—:|]\s*|\s+)(\d[\d.,]*)"
)
_YEAR = re.compile(r"(?:19|20)\d\d")
_WITH_CATEGORY = re.compile(
    r"\s*(\w+)\s*[:|\\–-]\s*(.+?)\s*[:|\\–-]\s*\$?\s*(\d[\d.,]*)\s*"
)
_MONTH = (
    "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|"
    "noviembre|diciembre"
)
# Months and page numbers are neither items nor lines to warn about.
_ORNAMENT = re.compile(
    rf"\(?\s*(?:{_MONTH})\s*\)?(?:\s*(?:del?)?\s*\d{{4}})?"
    r"|pag(?:ina|\.)?\s*\d+(?:\s*(?:de|/)\s*\d+)?"
)
_PESOS = re.compile(r"\bRD\s*\$", re.I)
_PRICE_TITLE = re.compile(r"\b(?:precio|tarifa|valor|costo|monto|importe)s?\b")
_NAME_TITLE = re.compile(
    r"\b(?:nombre|item|descripcion|articulo|servicio|producto|detalle|concepto|estudio|"
    r"examen|prueba|analisis|medicamento|material|laboratorio|imagen|procedimiento|"
    r"honorario)(?:e?s)?\b"
)
_CODE = re.compile(r"[\d.\-/]+")
_CENTS = re.compile(r"\$|[.,]\d\d\s*$")
# Quotes that repeat the name above: \"\" #22 $85. Word turns them into “”.
_DITTO = re.compile(r"""\s*(?:(?:["“”]|''){2,}|[″〃]+|(?:["“”]|'')\s)\s*""")
_FINAL_SIZE = re.compile(r"(?:\s*\(#\s*\d+(?:[.,]\d+)?\)|\s+(?:#\s*)?\d+(?:[.,]\d+)?)\s*$")
_WAYS = re.compile(r"(.*?\b[23]\s*V[IÍ]AS?)\b", re.I)
_SIZE = re.compile(r"#?\s*(\d+(?:[.,]\d+)?)")


@dataclass(frozen=True)
class WordItem:
    category: str
    name: str
    price: float
    source: str  # The line of the document, to check the item against it.
    doubt: str = ""


@dataclass(frozen=True)
class WordCatalog:
    target: str  # "universal" or "ars".
    items: list[WordItem]
    left_out: list[tuple[str, str]]  # Line and reason.


def _plain(text):
    return text.lower().translate(_ACCENTS)


def _clean_name(text):
    text = re.sub(r"[\s\-–—|:]+$", "", text.rsplit("$", 1)[0])
    return re.sub(r"\s+", " ", text).strip()


def normalize_catalog_name(raw_name: str) -> str:
    """Normaliza nombres importados sin alterar dosis, tamaños ni marcas."""
    name = _BULLET.sub("", str(raw_name or "").strip().upper())
    name = name.replace("“", '"').replace("”", '"').replace("''", '""')
    name = re.sub(r"\s+", " ", name)
    name = re.sub(r"\(\s+", "(", name)
    name = re.sub(r"\s+\)", ")", name)
    name = re.sub(r"\s*/\s*", "/", name)
    for incorrect, correct in _SPELLING.items():
        name = re.sub(rf"\b{re.escape(incorrect)}\b", correct, name)
    return name.strip(" -–—,.;")


def catalog_identity_key(raw_name: str) -> str:
    """Compara ítems ignorando viñetas, acentos y espacios de formato."""
    return re.sub(r"[^a-z0-9]+", "", _plain(normalize_catalog_name(raw_name)))


def service_identity_key(name: str) -> str:
    """Match services saved with the bullet or the "RD" of the price in their name."""
    return re.sub(r"\s+rd$", "", _BULLET.sub("", name.strip()).casefold())


def _number(text):
    """Read "3.400" as three thousand four hundred and "1.250,50" with its cents."""
    text = text.rstrip(".,")
    if re.fullmatch(r"[1-9]\d{0,2}(?:\.\d{3})+", text):
        text = text.replace(".", "")
    elif re.fullmatch(r"[\d.]*,\d{1,2}|\d[\d.]*\.[\d.]*,\d+", text):
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(",", "")
    try:
        return float(money(text))
    except ValueError:
        return None


def _exact_category(text):
    """The category when the text is only its name, as in "Precios de medicamentos:"."""
    name = re.sub(
        r"^(?:precios?|listado|lista|catalogo)\s+(?:de\s+)?",
        "",
        _plain(text).strip().rstrip(":").strip(),
    )
    for category in _CATEGORY_WORDS:
        plural = _plain(category)
        if name in (plural, plural.removesuffix("s"), plural.removesuffix("es")):
            return category
    return None


def _lines(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


def _has_sizes(text):
    """One tube with a price per size: SONDA FOLEY 2 VIAS #14 $100 #16 $120."""
    plain = _plain(text)
    return "sonda" in plain and "via" in plain and len(_PRICE.findall(text)) > 1


def _table_rows(table):
    yield None  # Column titles only apply to their own table.
    for row in table.rows:
        cells = {}  # A merged cell comes once per column that it covers.
        for column, cell in enumerate(row.cells, row.grid_cols_before):
            cells.setdefault(cell._tc, (column, cell))
        yield [(column, cell.text.strip()) for column, cell in cells.values()]
        for _column, cell in cells.values():
            for nested in cell.tables:
                yield from _table_rows(nested)
    yield None


def _blocks(document):
    """Texts and table rows in the order in which they are read."""
    for block in document.iter_inner_content():
        if hasattr(block, "rows"):
            yield from _table_rows(block)
        else:
            yield block.text


class _Reader:
    def __init__(self, universal):
        self.universal = universal
        self.categories = [name for name in _CATEGORY_WORDS if (name in _UNIVERSAL) == universal]
        self.open = None  # Category of the last heading.
        self.name_column, self.price_columns = None, []
        self.previous = {}  # Last name of each category, for the ditto marks.
        self.items, self.left_out, self.letterhead = {}, [], []

    def leave(self, text, reason):
        self.left_out.append((" ".join(text.split()), reason))

    def unclear(self, text, reason):
        """Leave out figures that may be a price. Those above the list belong to the letterhead."""
        if self.open or self.price_columns:
            self.leave(text, reason)
        else:
            self.letterhead.append((" ".join(text.split()), reason))

    def named(self, text):
        """The category that a text mentions; of the other catalog, only its exact name."""
        plain = _plain(text)
        for category in self.categories:
            if _CATEGORY_WORDS[category].search(plain):
                return category
        return _exact_category(text)

    def text(self, text):
        lines = _lines(_PESOS.sub("$", text))
        while lines and _exact_category(lines[0]):
            self.open = _exact_category(lines.pop(0))
        whole = " ".join(lines)
        priced = [line for line in lines if _PRICE.search(line)]
        priced = priced or [line for line in lines if _FINAL_NUMBER.fullmatch(line)]
        if len(priced) > 1 and not _has_sizes(whole):
            for line in lines:
                self.line(line)
        elif whole:
            self.line(whole)

    def line(self, text):
        if _ORNAMENT.fullmatch(_plain(text)):
            return
        full = _WITH_CATEGORY.fullmatch(text)
        if full and _exact_category(full[1]) and _number(full[3]) is not None:
            self.add(_exact_category(full[1]), full[2], _number(full[3]), text)
        elif _PRICE.search(text):
            self.priced(self.open or self.named(text), text)
        else:
            self.unpriced(text)

    def unpriced(self, text):
        """A heading, or a line whose last number may be the price."""
        final = _FINAL_NUMBER.fullmatch(text)
        if final and (_YEAR.fullmatch(final[3]) or not _number(final[3])):
            final = None
        category = self.named(text)
        if (
            category
            and len(text.split()) <= _LONGEST_HEADING
            and not (final and category == self.open)
        ):
            if final and self.open:
                self.leave(text, f"se tomó como el título de {category}")
            self.open = category
        elif final and self.open:
            leaders = re.search(r"[\t.…_]", final[2])
            self.add(
                self.open,
                final[1],
                _number(final[3]),
                text,
                "" if leaders else "el precio no tiene «$»",
            )
        elif re.search(r"\d|\$\s*$", text) and not _PRICE_TITLE.search(_plain(text)):
            self.unclear(text, "no se ve su precio")

    def priced(self, category, text):
        source, text = text, self.repeated(category, text)
        if text is None:
            return self.leave(source, "repite el nombre de arriba y no hay ninguno")
        prices = list(_PRICE.finditer(text))
        if _has_sizes(text):
            return self.sizes(category, text, prices, source)
        # "$260 equivale a $2.60": the last price of the line is the one of the item.
        last = prices[-1]
        name = text[: last.start()].strip()
        after = text[last.end() :].strip(" ,;.-")
        if after and self.universal:
            name = f"{name} {after}"
        several = len(prices) > 1 and "equival" not in _plain(text)
        self.add(
            category,
            name,
            _number(last[1]),
            source,
            "la línea tiene varios precios" if several else "",
        )

    def sizes(self, category, text, prices, source):
        ways = _WAYS.match(text[: prices[0].start()])
        name = ways[1] if ways else text[: prices[0].start()]
        start = len(ways[1]) if ways else 0
        for price in prices:
            size = _SIZE.findall(text[start : price.start()])
            start = price.end()
            if size:
                self.add(category, f"{name} (#{size[-1]})", _number(price[1]), source)
            else:
                self.leave(source, "una de sus medidas no se entiende")

    def repeated(self, category, text):
        """\"\" #22 below CATÉTER #20 is CATÉTER #22."""
        ditto = _DITTO.match(text)
        if not ditto:
            return text
        name = self.previous.get(category)
        return name and f"{_FINAL_SIZE.sub('', name)} {text[ditto.end():]}"

    def add(self, category, name, price, source, doubt=""):
        if category is None:
            return self.leave(source, "no dice de qué categoría es")
        if category not in self.categories:
            return self.leave(source, f"es de {category}, que va en otro documento")
        if price is None:
            return self.leave(source, "el precio no se entiende")
        name = _clean_name(name)
        name = normalize_catalog_name(name) if self.universal else _BULLET.sub("", name)
        if not _LETTER.search(name):
            return self.leave(source, "no tiene nombre")
        identity = catalog_identity_key if self.universal else service_identity_key
        key = category, identity(name)
        earlier = self.items.get(key)  # The last one in the document wins.
        if earlier and earlier.price != price:
            self.leave(earlier.source, "se repite más abajo con otro precio")
        self.previous[category] = name
        self.items[key] = WordItem(category, name, price, source, doubt)

    def row(self, cells):
        cells = [(column, _PESOS.sub("$", text)) for column, text in cells if text]
        texts = [text for _column, text in cells]
        if len(cells) < 2:
            for text in texts:
                self.text(text)
            return
        category = next(filter(None, map(_exact_category, texts)), None)
        if category and len(cells) == 2 and any(map(_YEAR.fullmatch, texts)):
            self.open = category
            return
        # Cells with a name and a price of their own are separate items.
        words = [text for text in texts if _LETTER.search(text) and not _exact_category(text)]
        if words and _NAMED_PRICE.search(words[0]):
            self.open = category or self.open
            for text in filter(_NAMED_PRICE.search, words):
                self.text(text)
            return
        amounts = [all(map(_AMOUNT.fullmatch, _lines(text))) for text in texts]
        if not any(amounts) and self.titles(cells):
            return
        # Name, price, name, price. Without titles or cents, one may be a quantity.
        doubt = ""
        if len(texts) % 2 == 0 and amounts == [False, True] * (len(texts) // 2) and texts[2:]:
            prices = texts[1::2]
            if len(self.price_columns) > 1 or all(map(_CENTS.search, prices)):
                for name, price in zip(texts[::2], prices):
                    self.cell(name, price)
                return
            if not self.price_columns:
                doubt = "la fila tiene varios números"
        # One column may give the category of each row, and the first one a code.
        free = list(range(len(cells)))
        if len(cells) > 2 and category:
            self.open = category
            free = [index for index in free if _exact_category(texts[index]) != category]
        columns = {cells[index][0]: index for index in free}
        name = columns.get(self.name_column)
        if name is None:
            name = free[1] if len(free) > 2 and _CODE.fullmatch(texts[free[0]]) else free[0]
        titled = [columns[column] for column in self.price_columns if column in columns]
        others = [index for index in free if index > name]
        price = next(
            (index for index in [*reversed(titled), *reversed(others)] if amounts[index]),
            next(iter([*reversed(titled), *reversed(others)]), None),
        )
        self.cell(texts[name], "" if price is None else texts[price], doubt)

    def titles(self, cells):
        """Column titles, or the name of a category beside other text."""
        plain = [(column, _plain(text)) for column, text in cells]
        prices = [
            column
            for column, text in plain
            if _PRICE_TITLE.search(text) and not re.search(r"\d", _YEAR.sub("", text))
        ]
        if not prices:
            category = _exact_category(cells[0][1])
            self.open = category or self.open
            return bool(category)
        names = [index for index, (_c, text) in enumerate(plain) if _NAME_TITLE.search(text)]
        name = names[0] if names else 0
        self.name_column, self.price_columns = cells[name][0], prices
        category = self.named(cells[name][1])
        # "Procedimiento | Precio" is also how the services of any list are titled.
        generic = re.search(r"\bprocedimiento\b", plain[name][1])
        if category and not (generic and self.open):
            self.open = category
        return True

    def cell(self, name, amount, doubt=""):
        names, amounts = _lines(name), _lines(amount)
        if len(names) > 1 and len(names) == len(amounts):  # One item per line of the cell.
            for one_name, one_amount in zip(names, amounts):
                self.cell(one_name, one_amount, doubt)
            return
        name, amount = " ".join(names), " ".join(amounts)
        source = f"{name} | {amount}"
        # Without any heading, a table of the universal catalog is of medications.
        category = self.open or self.named(name) or (_UNIVERSAL[0] if self.universal else None)
        only, prices = _AMOUNT.fullmatch(amount), _PRICE.findall(amount)
        numbers = [only[1]] if only else prices or _NUMBER.findall(amount)
        if not numbers:
            if re.search(r"\d", name) or "$" in amount:
                self.unclear(source, "no se ve su precio")
            return
        if len(numbers) > 1:
            return self.unclear(source, "tiene varios números y no se sabe cuál es el precio")
        if not only and not prices:
            if not (self.open or self.price_columns):
                return self.unclear(source, "no se ve su precio")
            doubt = "el precio no está solo en su celda"
        name = self.repeated(category, name)
        if name is None:
            return self.leave(source, "repite el nombre de arriba y no hay ninguno")
        self.add(category, name, _number(numbers[0]), source, doubt)


def read_word_catalog(document, preferred_category: str) -> WordCatalog:
    """Interpret a python-docx document; without headings, it is of the selected catalog."""
    blocks = list(_blocks(document))
    texts = (
        text
        for block in blocks
        if block is not None
        for text in ([block] if isinstance(block, str) else [text for _column, text in block])
    )
    first = next(filter(None, map(_exact_category, texts)), preferred_category)
    reader = _Reader(first in _UNIVERSAL)
    for block in blocks:
        if block is None:
            reader.name_column, reader.price_columns = None, []
        elif isinstance(block, str):
            reader.text(block)
        else:
            reader.row(block)
    left_out = reader.left_out if reader.open else reader.letterhead + reader.left_out
    target = "universal" if reader.universal else "ars"
    return WordCatalog(target, list(reader.items.values()), left_out)
