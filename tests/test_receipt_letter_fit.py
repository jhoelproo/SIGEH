"""The receipt prints on Letter paper, whole, and on as few sheets as possible."""

import re
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from pypdf import PdfReader

import CALCULOS_QT as app
from pdf_engine import renderer as engine
from pdf_engine.renderer import ReceiptPDFRenderer

CATEGORIES = (
    "Medicamentos",
    "Materiales",
    "Laboratorios",
    "Imágenes",
    "Procedimientos",
    "Honorarios",
)


def receipt(per_category, categories=CATEGORIES, price=100.0, **changes):
    items = [
        {
            "descripcion": f"ARTÍCULO DE PRUEBA {index:03}",
            "cantidad": 1,
            "precio": price,
            "total": price,
        }
        for index in range(per_category)
    ]
    return {
        "numero": "49001",
        "fecha": "2026-12-23",
        "paciente": "PACIENTE SINTÉTICO",
        "nss": "001234567",
        "diagnostico": "CEFALEA TENSIONAL",
        "ars": "SENASA",
        "sala": 1400,
        "usuario": "Usuario de prueba",
        "categorias": [{"nombre": name, "items": items} for name in categories],
        "total_general": 1400 + price * per_category * len(categories),
        **changes,
    }


@pytest.fixture(scope="module")
def renderer():
    receipt_renderer = ReceiptPDFRenderer(persistent=True)
    receipt_renderer.start()
    yield receipt_renderer
    receipt_renderer.close()


@pytest.fixture
def sheets(renderer, tmp_path):
    def draw(data):
        path = renderer.render_pdf(
            data, tmp_path / "recibo.pdf", save_html_preview=False
        )
        pages = PdfReader(path).pages
        for page in pages:
            assert [round(float(side)) for side in page.mediabox[2:]] == [612, 792]
        return [re.sub(r"\s+", " ", page.extract_text()) for page in pages]

    return draw


@pytest.mark.parametrize("per_category", [0, 1, 2, 3])
def test_a_usual_receipt_takes_one_unnumbered_sheet(sheets, per_category):
    pages = sheets(receipt(per_category))
    assert len(pages) == 1
    assert "Página" not in pages[0]
    assert "TOTAL GENERAL" in pages[0] and "Firma" in pages[0]


@pytest.mark.parametrize(
    "per_category,categories,expected",
    [(8, CATEGORIES, 2), (13, CATEGORIES, 2), (70, ("Medicamentos",), 2)],
)
def test_a_long_receipt_is_numbered_and_repeats_the_category(
    sheets, per_category, categories, expected
):
    pages = sheets(receipt(per_category, categories))
    assert len(pages) == expected
    for number, text in enumerate(pages, 1):
        assert f"Página {number} de {expected}" in text
        assert "Recibo #49001 · PACIENTE SINTÉTICO" in text
        assert "Descripción" in text
    if len(categories) == 1:
        assert all(re.search("(?<!Subtotal )Medicamentos(?! RD)", p, re.I) for p in pages)
    # The total and the signature never travel alone.
    assert "ARTÍCULO DE PRUEBA" in pages[-1]
    assert "TOTAL GENERAL" in pages[-1] and "Firma" in pages[-1]
    whole = " ".join(pages)
    assert whole.count("ARTÍCULO DE PRUEBA") == per_category * len(categories)


def test_the_footer_keeps_an_unusual_patient_name(sheets):
    name = 'ANA "PRUEBA" D\'OLEO \\ </style> NÚÑEZ'
    pages = sheets(receipt(10, paciente=name))
    assert len(pages) == 2
    assert all(f"Recibo #49001 · {name}" in text for text in pages)


CUT_TEXT = """() => {
    const paper = (215.9 - 12) * 96 / 25.4;
    document.body.style.width = `${paper / document.body.style.zoom - 2}px`;
    const text = document.createRange();
    const cut = [];
    for (const element of document.querySelectorAll('.page *')) {
        const written = [...element.childNodes].some(
            node => node.nodeType === 3 && node.textContent.trim());
        if (!written || element.matches('.preliminary-watermark, svg *')) continue;
        text.selectNodeContents(element);
        const box = text.getBoundingClientRect();
        const frame = element.closest(
            '.receipt-copy, .room-cost-value, .subtotal-amount, .grand-total-card,'
            + ' .summary-card, td, th, .page').getBoundingClientRect();
        if (box.right > Math.min(frame.right, paper) + 1 || box.left < frame.left - 1)
            cut.push(element.textContent.trim());
    }
    for (const card of document.querySelectorAll('.page > *, .billing-summary > *'))
        if (card.getBoundingClientRect().right > paper)
            cut.push(card.className);
    return cut;
}"""


@pytest.mark.parametrize(
    "data",
    [
        receipt(3),
        receipt(
            3,
            price=41234567.89,
            numero="1049002",
            numero_autorizacion="SEN-2026-00000918473625",
        ),
        receipt(12, price=1234567.89, numero="1049002"),
        receipt(
            2,
            numero="LOCAL-0F3A9C21",
            local_request_id="0f3a9c21-1111-2222-3333-444455556666",
            document_title="RECIBO LOCAL · PENDIENTE DE SINCRONIZACIÓN",
        ),
        receipt(2, payment_status="PENDIENTE_PAGO", ars="NO ASEGURADO"),
    ],
    ids=["usual", "millions", "millions-two-sheets", "offline", "pending-payment"],
)
def test_nothing_is_cut(renderer, sheets, data):
    text = "".join(sheets(data)).replace(" ", "")
    assert renderer._page.evaluate(CUT_TEXT) == []
    assert f"RECIBO#{data['numero']}" in text
    assert f"TOTALGENERALRD${data['total_general']:,.2f}" in text


def pdf_with(sheets):
    from pypdf import PdfWriter

    writer, output = PdfWriter(), BytesIO()
    for _ in range(sheets):
        writer.add_blank_page(612, 792)
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize(
    "fits,printed,layouts,expected",
    [
        (True, [1], [None], 1),
        # It measured one sheet but Chromium printed two: numbered instead.
        (True, [2, 2], [None, 0], 2),
        (False, [2], [None, 0], 2),
        (False, [4, 4, 3], [None, 0, 1, 2], 3),
        (False, [3, 2], [None, 0, 1], 2),
    ],
)
def test_the_most_readable_layout_with_the_fewest_sheets_wins(
    fits, printed, layouts, expected
):
    page = Mock()
    page.evaluate.return_value = fits
    page.pdf.side_effect = [pdf_with(count) for count in printed]

    pdf = engine._letter_pdf(page, "script")

    assert engine._sheet_count(pdf) == expected
    assert [call.args[1]["layout"] for call in page.evaluate.call_args_list] == [
        None if index is None else engine.SHEET_LAYOUTS[index] for index in layouts
    ]


def test_stations_do_not_reuse_receipts_drawn_with_the_previous_look(monkeypatch):
    document = {
        "receipt_number": 1,
        "version": 1,
        "snapshot_hash": "a" * 64,
        "template_version": app.RECEIPT_TEMPLATE_VERSION,
    }
    current = app._receipt_snapshot_cache_path(document)
    monkeypatch.setattr(app, "RECEIPT_LAYOUT_REVISION", 1)
    assert app._receipt_snapshot_cache_path(document) != current
    # Older stations reject a receipt saved with a template they do not know.
    assert app.RECEIPT_TEMPLATE_VERSION == "receipt_html_v1"


def test_every_receipt_resource_is_packaged():
    root = Path(__file__).parents[1]
    spec = (root / "build_app.spec").read_text(encoding="utf-8")
    for resource in (root / "pdf_engine").iterdir():
        if resource.is_file() and resource.suffix != ".py":
            assert f'(str(PDF_ENGINE / "{resource.name}"), "pdf_engine")' in spec
