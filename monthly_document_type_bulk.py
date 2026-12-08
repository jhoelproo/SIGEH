"""Corrections saved from the ARS list, one receipt at a time, off the UI thread.

The bulk identification-type change reuses the exact values the correction
dialog would save if the user only changed "Tipo de documento", so every
validation, audit event and list synchronisation stays the one already used
by single corrections.
"""

from datetime import datetime

from monthly_receipt_fields import document_type_key, receipt_service_date_snapshot


def document_type_correction_values(receipt, kind):
    """What MonthlyReceiptEditorDialog.values() returns when only the type changes."""
    from billing_specialties import normalized_specialty

    name = str(receipt.get("patient_snapshot") or receipt.get("nombre") or "")
    values = {
        "document_type": kind,
        "document_number": str(receipt.get("document_number_snapshot") or "").strip(),
        "authorization": str(receipt.get("authorization_snapshot") or "").strip(),
        "specialty": normalized_specialty(
            receipt.get("specialty_snapshot") or "EMERGENCIOLOGÍA"
        ),
        "patient_name": name.strip(),
        "expected_patient_name": name,
    }
    service_date = receipt_service_date_snapshot(receipt)
    try:
        day = datetime.strptime(service_date[:10], "%Y-%m-%d").date().isoformat()
    except ValueError:
        # Leave an unreadable date untouched instead of replacing it.
        return values
    values["service_date"] = day
    values["expected_service_date"] = service_date or None
    return values


def receipts_needing_document_type(receipts, kind):
    """Saved receipts in the selection whose list type is not already ``kind``."""
    target = document_type_key(kind)
    return [
        receipt
        for receipt in receipts
        if receipt.get("recibo_id")
        and document_type_key(receipt.get("document_type_snapshot") or "NSS") != target
    ]


def receipt_label(receipt):
    number = receipt.get("numero") or receipt.get("recibo_id") or "?"
    name = str(receipt.get("patient_snapshot") or receipt.get("nombre") or "").strip()
    return f"Recibo {number} · {name}" if name else f"Recibo {number}"


def save_corrections(receipts, values_for, update, progress=None):
    """Save each receipt in its own transaction.

    A validation problem (ValueError) in one receipt is reported and the rest
    continue; anything else (connection lost, permission) stops the run.
    Returns ``(saved_receipts, [(label, message), ...])``.
    """
    saved, failures = [], []
    total = len(receipts)
    for position, receipt in enumerate(receipts, 1):
        if progress is not None:
            progress(position, total)
        try:
            update(int(receipt["recibo_id"]), **values_for(receipt))
        except ValueError as exc:
            failures.append((receipt_label(receipt), str(exc)))
        else:
            saved.append(receipt)
    return saved, failures


def failure_report(failures, limit=12):
    lines = [f"• {label}: {message}" for label, message in failures[:limit]]
    if len(failures) > limit:
        lines.append(f"… y {len(failures) - limit} más.")
    return "\n".join(lines)
