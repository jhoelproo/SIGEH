"""What the reader of Word price lists understands, line by line."""

from docx import Document
import pytest

from word_catalog import read_word_catalog

UNIVERSAL, SERVICES = "Medicamentos", "Laboratorios"


def document(*parts):
    """Each part is a paragraph or a table; a row with one cell is merged across it."""
    result = Document()
    for part in parts:
        if isinstance(part, str):
            result.add_paragraph(part)
            continue
        table = result.add_table(rows=0, cols=max(map(len, part)))
        for values in part:
            cells = table.add_row().cells
            if len(values) == 1:
                cells[0].merge(cells[-1])
            for cell, value in zip(cells, values):
                cell.text = value
    return result


def read(selected, *parts):
    catalog = read_word_catalog(document(*parts), selected)
    found = {}
    for item in catalog.items:
        assert not item.doubt, item
        found.setdefault(item.category, {})[item.name] = item.price
    return found, catalog.left_out


LISTS = {
    # An item that mentions a category is not a heading.
    "a fee with its price": (
        SERVICES,
        ["Honorarios", "HONORARIO DIA $1,500.00", "INTERCONSULTA $800"],
        {"Honorarios": {"HONORARIO DIA": 1500, "INTERCONSULTA": 800}},
    ),
    "materials with their price": (
        UNIVERSAL,
        ["MATERIALES", "KIT DE MATERIAL GASTABLE $200", "CINTA MEDICA $35", "GASA $20"],
        {"Materiales": {"KIT DE MATERIAL GASTABLE": 200, "CINTA MEDICA": 35, "GASA": 20}},
    ),
    "an item that names another category": (
        SERVICES,
        ["Laboratorios", "KIT DE PROCEDIMIENTO $90", "UREA $200"],
        {"Laboratorios": {"KIT DE PROCEDIMIENTO": 90, "UREA": 200}},
    ),
    # Headings.
    "headings in merged rows": (
        UNIVERSAL,
        [[["Medicamentos"], ["Nombre", "Precio"], ["DIPIRONA", "30"], ["Materiales"], ["GUANTES", "50"]]],
        {"Medicamentos": {"DIPIRONA": 30}, "Materiales": {"GUANTES": 50}},
    ),
    "a heading above its table": (
        UNIVERSAL,
        ["Materiales", [["GUANTES", "50"]], "Medicamentos", [["DIPIRONA", "30"]], "SUERO $50"],
        {"Materiales": {"GUANTES": 50}, "Medicamentos": {"DIPIRONA": 30, "SUERO": 50}},
    ),
    "column titles that name the category": (
        UNIVERSAL,
        [
            "PRECIOS DE MEDICAMENTOS Y MATERIALES",
            [["MATERIALES", "PRECIO"], ["GUANTES", "50"]],
            [["Medicamento", "Precio"], ["DIPIRONA", "30"]],
        ],
        {"Materiales": {"GUANTES": 50}, "Medicamentos": {"DIPIRONA": 30}},
    ),
    "procedure as a generic column title": (
        SERVICES,
        ["Imágenes", [["Procedimiento", "Precio"], ["RX TORAX", "900"]]],
        {"Imágenes": {"RX TORAX": 900}},
    ),
    "a heading with its year": (
        UNIVERSAL,
        ["MATERIALES 2026", "GASA $20", [["MEDICAMENTOS", "2026"], ["DIPIRONA", "30"]]],
        {"Materiales": {"GASA": 20}, "Medicamentos": {"DIPIRONA": 30}},
    ),
    "a heading and its items in one cell": (
        UNIVERSAL,
        [[["MATERIALES\nGASA $20", "MEDICAMENTOS\nDIPIRONA $30"]]],
        {"Materiales": {"GASA": 20}, "Medicamentos": {"DIPIRONA": 30}},
    ),
    "words that only look like a category": (
        UNIVERSAL,
        ["Medicamentos", "MATERNIDAD", "INSUMOS MEDICOS", "SUERO $50"],
        {"Medicamentos": {"SUERO": 50}},
    ),
    # Prices.
    "thousands and cents in both styles": (
        SERVICES,
        [
            "Procedimientos",
            "SUTURA $3.400",
            "CURA $1.250,50",
            "YESO $ 2,000.00",
            "VENDAJE $0.435",
            "FERULA RD$350.",
            "BOTA RD$ 1.250.000,00",
            "GUARDIA $2.500,",
        ],
        {
            "Procedimientos": {
                "SUTURA": 3400,
                "CURA": 1250.5,
                "YESO": 2000,
                "VENDAJE": 0.44,
                "FERULA": 350,
                "BOTA": 1250000,
                "GUARDIA": 2500,
            }
        },
    ),
    "text after the price of a service": (
        SERVICES,
        ["Laboratorios", "GLICEMIA $ 350 x 2", "UREA RD$200 POR PRUEBA"],
        {"Laboratorios": {"GLICEMIA": 350, "UREA": 200}},
    ),
    "a table of fees without currency": (
        SERVICES,
        ["Honorarios", [["HONORARIO DIA", "100"], ["CIRUGIA MENOR", "2,500"], ["GUARDIA", "RD$ 900 c/u"]]],
        {"Honorarios": {"HONORARIO DIA": 100, "CIRUGIA MENOR": 2500, "GUARDIA": 900}},
    ),
    "prices aligned with dots or tabs": (
        SERVICES,
        ["Laboratorios", "UREA ........ 180", "HEMOGRAMA\t350"],
        {"Laboratorios": {"UREA": 180, "HEMOGRAMA": 350}},
    ),
    "a price explained beside it": (
        UNIVERSAL,
        ["Materiales", "AGUJA CAJA DE 100 $260 equivale a $2.60"],
        {"Materiales": {"AGUJA CAJA DE 100": 2.6}},
    ),
    # Names.
    "bullets before a service": (
        SERVICES,
        ["Laboratorios", "• HEMOGRAMA $350", "- UREA - $200"],
        {"Laboratorios": {"HEMOGRAMA": 350, "UREA": 200}},
    ),
    "quotes that repeat the name above": (
        UNIVERSAL,
        [
            "Materiales",
            "SONDA FOLEY 2 VIAS #14 $100 #16 $120",
            "CATETER #20 $80",
            '"" #22 $85',
            "“” #24 $90",
            "〃 26 $95",
        ],
        {
            "Materiales": {
                "SONDA FOLEY 2 VÍAS (#14)": 100,
                "SONDA FOLEY 2 VÍAS (#16)": 120,
                "CATÉTER #20": 80,
                "CATÉTER #22": 85,
                "CATÉTER #24": 90,
                "CATÉTER 26": 95,
            }
        },
    ),
    "the category in the same line": (
        UNIVERSAL,
        ["Medicamentos: DIPIRONA: 30", "Materiales - GUANTES - 50"],
        {"Medicamentos": {"DIPIRONA": 30}, "Materiales": {"GUANTES": 50}},
    ),
    # Rows.
    "a column with the category": (
        SERVICES,
        [
            [
                ["Categoria", "Item", "Precio"],
                ["Laboratorios", "UREA", "350.00"],
                ["Imagenes", "RX TORAX", "900"],
                ["", "SONOGRAFIA", "1,200"],
            ]
        ],
        {"Laboratorios": {"UREA": 350}, "Imágenes": {"RX TORAX": 900, "SONOGRAFIA": 1200}},
    ),
    "a column with the code": (
        SERVICES,
        ["Procedimientos", [["Código", "Procedimiento", "Tarifa"], ["001", "SUTURA", "500"]], [["002", "YESO", "900"]]],
        {"Procedimientos": {"SUTURA": 500, "YESO": 900}},
    ),
    "columns in another order": (
        UNIVERSAL,
        ["Materiales", [["Precio", "Descripción", "Nota"], ["20", "GASA", "caja de 100"]]],
        {"Materiales": {"GASA": 20}},
    ),
    "two items per row": (
        UNIVERSAL,
        [
            "Medicamentos",
            [["Nombre", "Precio", "Nombre", "Precio"], ["DIPIRONA", "30", "SUERO", "50"], ["OMEPRAZOL", "$12.50", "", ""]],
            [["HEPARINA $80", "CEFAZOLINA $90"]],
        ],
        {"Medicamentos": {"DIPIRONA": 30, "SUERO": 50, "OMEPRAZOL": 12.5, "HEPARINA": 80, "CEFAZOLINA": 90}},
    ),
    "several items in a paragraph or a cell": (
        SERVICES,
        ["Laboratorios", "HEMOGRAMA $350\nGLICEMIA $100", [["UREA\nCREATININA", "200\n180"]]],
        {"Laboratorios": {"HEMOGRAMA": 350, "GLICEMIA": 100, "UREA": 200, "CREATININA": 180}},
    ),
}


@pytest.mark.parametrize("case", LISTS)
def test_every_item_goes_to_its_category_with_its_price(case):
    selected, parts, expected = LISTS[case]
    assert read(selected, *parts) == (expected, [])


def test_cells_merged_downwards_and_tables_inside_a_cell():
    result = document([["MATERIALES", "GASA", "20"], ["", "VENDA", "15"], ["", "", ""]])
    table = result.tables[0]
    table.cell(0, 0).merge(table.cell(1, 0)).text = "MATERIALES"
    inner = table.cell(2, 1).add_table(rows=1, cols=2)
    inner.cell(0, 0).text, inner.cell(0, 1).text = "JERINGA", "10"
    catalog = read_word_catalog(result, UNIVERSAL)
    assert [(item.category, item.name, item.price) for item in catalog.items] == [
        ("Materiales", "GASA", 20),
        ("Materiales", "VENDA", 15),
        ("Materiales", "JERINGA", 10),
    ]


@pytest.mark.parametrize(
    "selected,parts,name,price,doubt",
    [
        (SERVICES, ["UREA 200"], "UREA", 200, "el precio no tiene «$»"),
        (SERVICES, ["UREA - 200"], "UREA", 200, "el precio no tiene «$»"),
        (UNIVERSAL, ["DIPIRONA 30"], "DIPIRONA", 30, "el precio no tiene «$»"),
        (SERVICES, ["SUTURA $500 - $800"], "SUTURA", 800, "la línea tiene varios precios"),
        (UNIVERSAL, [[["GASA", "10", "CAJA", "30"]]], "GASA", 30, "la fila tiene varios números"),
        (
            SERVICES,
            [[["UREA", "30 (por muestra)"]]],
            "UREA",
            30,
            "el precio no está solo en su celda",
        ),
    ],
)
def test_a_price_that_is_not_clear_says_why(selected, parts, name, price, doubt):
    (item,) = read_word_catalog(document(selected, *parts), selected).items
    assert (item.name, item.price, item.doubt) == (name, price, doubt)


@pytest.mark.parametrize(
    "selected,parts,line,reason",
    [
        (SERVICES, ["GLICEMIA 2 HORAS"], "GLICEMIA 2 HORAS", "no se ve su precio"),
        (UNIVERSAL, ["DIPIRONA RD$"], "DIPIRONA $", "no se ve su precio"),
        (UNIVERSAL, [[["CATETER #20", ""]]], "CATETER #20", "no se ve su precio"),
        (UNIVERSAL, [[["CATETER #20", "N/D"]]], "CATETER #20 | N/D", "no se ve su precio"),
        (SERVICES, ["UREA $1.234.56"], "UREA $1.234.56", "el precio no se entiende"),
        (
            SERVICES,
            [[["UREA", "350 x 2"]]],
            "UREA | 350 x 2",
            "tiene varios números y no se sabe cuál es el precio",
        ),
        (UNIVERSAL, ["“” #22 $85"], "“” #22 $85", "repite el nombre de arriba y no hay ninguno"),
        (UNIVERSAL, [[["001", "50"]]], "001 | 50", "no tiene nombre"),
        (
            UNIVERSAL,
            ["Laboratorios", "UREA $200"],
            "UREA $200",
            "es de Laboratorios, que va en otro documento",
        ),
        (
            SERVICES,
            ["PROCEDIMIENTO MENOR 150"],
            "PROCEDIMIENTO MENOR 150",
            "se tomó como el título de Procedimientos",
        ),
    ],
)
def test_a_line_with_figures_is_never_lost_in_silence(selected, parts, line, reason):
    catalog = read_word_catalog(document(selected, *parts), selected)
    assert (catalog.items, catalog.left_out) == ([], [(line, reason)])


def test_a_repeated_item_keeps_the_last_price_and_says_it():
    found, left_out = read(UNIVERSAL, "Materiales", "GASA $20", "VENDA $5", "• Gasa $25", "VENDA $5")
    assert found == {"Materiales": {"GASA": 25, "VENDA": 5}}
    assert left_out == [("GASA $20", "se repite más abajo con otro precio")]


def test_letterheads_dates_and_page_numbers_are_not_items():
    parts = [
        "HOSPITAL QA, TEL. 809-555-0000",
        [["RNC 4-01-00000-1", "Tarifa 2026"]],
        "LISTADO DE PRECIOS EN RD$",
        "Laboratorios",
        "( Marzo )",
        "Precios en RD$",
        "PRUEBAS ESPECIALES",
        "UREA $200",
        "Página 3 de 9",
    ]
    assert read(SERVICES, *parts) == ({"Laboratorios": {"UREA": 200}}, [])


def test_without_headings_nothing_is_guessed():
    line = "no dice de qué categoría es"
    assert read(SERVICES, "UREA $200") == ({}, [("UREA $200", line)])
    assert read(UNIVERSAL, "GASA $20") == ({}, [("GASA $20", line)])
    # As before, a table alone in the universal catalog is of medications.
    assert read(UNIVERSAL, [["DIPIRONA", "30"]]) == ({"Medicamentos": {"DIPIRONA": 30}}, [])
