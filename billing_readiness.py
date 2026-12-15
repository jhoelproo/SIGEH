"""Document and review status for billing, independent of the GUI and database."""

import os

DOCUMENT_PRELIMINARY = "PRELIMINAR"
# Estado documental completo: el recibo puede entrar a auditoría y producir
# sus salidas oficiales. FINAL se reserva para la validación posterior de la
# auditoría; no representa una completitud distinta del contenido del recibo.
DOCUMENT_READY = "LISTO_AUDITORIA"
DOCUMENT_FINAL = "FINAL"
DOCUMENT_STATES = (DOCUMENT_PRELIMINARY, DOCUMENT_READY, DOCUMENT_FINAL)
AUTH_REVIEW_NOT_APPLICABLE = "NOT_APPLICABLE"
AUTH_REVIEW_CLEAR = "CLEAR"
AUTH_REVIEW_PENDING = "PENDING_REVIEW"
AUTH_REVIEW_STATES = (
    AUTH_REVIEW_NOT_APPLICABLE,
    AUTH_REVIEW_CLEAR,
    AUTH_REVIEW_PENDING,
)


def authorization_min_digits() -> int:
    """Audit settings may require more digits than billing's shared minimum."""
    from authorization_validation import MIN_BILLING_AUTHORIZATION_LENGTH

    minimum = MIN_BILLING_AUTHORIZATION_LENGTH
    try:
        configured = int(os.environ.get("SIGEH_AUTHORIZATION_MIN_DIGITS", minimum))
    except (TypeError, ValueError):
        return minimum
    return min(20, max(minimum, configured))


def classify_privileged_bypass_authorization(
    authorization: str,
) -> tuple[str, str, str]:
    """Separate document completeness from authorization quality review."""
    normalized = str(authorization or "").strip()
    if not normalized:
        return (
            DOCUMENT_PRELIMINARY,
            AUTH_REVIEW_NOT_APPLICABLE,
            "AUTHORIZATION_MISSING",
        )
    if not normalized.isascii() or not normalized.isdigit():
        return DOCUMENT_READY, AUTH_REVIEW_PENDING, "INVALID_AUTHORIZATION_FORMAT"
    if len(normalized) < authorization_min_digits():
        return DOCUMENT_READY, AUTH_REVIEW_PENDING, "AUTHORIZATION_TOO_SHORT"
    return DOCUMENT_READY, AUTH_REVIEW_CLEAR, ""


def billing_is_ready_for_audit(*, patient_validated: bool, authorization: str) -> bool:
    """Una autorización no sustituye la validación de la atención."""
    return bool(patient_validated and str(authorization or "").strip())


def _privileged_state(authorization: str, low_height: bool) -> tuple[str, bool, str]:
    document_state, review_status, review_reason = (
        classify_privileged_bypass_authorization(authorization)
    )
    if document_state == DOCUMENT_READY:
        if review_status == AUTH_REVIEW_PENDING:
            text = (
                "COMPLETO · REVISIÓN PENDIENTE."
                if low_height
                else "DOCUMENTO COMPLETO · REVISIÓN PENDIENTE: la autorización "
                "requiere revisión "
                f"({review_reason})."
            )
        else:
            text = (
                "LISTO · Bypass autorizado."
                if low_height
                else "LISTO PARA AUDITORÍA · Bypass autorizado y autorización válida."
            )
        return "ready", True, text
    text = (
        "ROL AUTORIZADO · Validación previa opcional."
        if low_height
        else "ROL AUTORIZADO · Puede crear el recibo sin validar previamente al paciente."
    )
    return "validated", False, text


def _editing_state(authorization: str) -> tuple[str, bool, str]:
    has_authorization = bool(str(authorization or "").strip())
    return (
        "ready" if has_authorization else "validated",
        has_authorization,
        "EDICIÓN · Autorización registrada; sujeta a auditoría."
        if has_authorization
        else "EDICIÓN · Sin autorización registrada.",
    )


def billing_readiness_presentation(
    *,
    patient_validated: bool,
    authorization: str,
    privileged_unlinked: bool,
    low_height: bool = False,
    editing: bool = False,
) -> tuple[str, bool, str]:
    """Estado visual de validación y auditoría."""
    if editing:
        return _editing_state(authorization)
    ready_for_audit = billing_is_ready_for_audit(
        patient_validated=patient_validated,
        authorization=authorization,
    )
    if privileged_unlinked:
        return _privileged_state(authorization, low_height)
    if ready_for_audit:
        text = (
            "LISTO PARA AUDITORÍA · Documento completo."
            if low_height
            else "LISTO PARA AUDITORÍA · Se generará el documento completo."
        )
        return "ready", True, text
    if patient_validated:
        text = (
            "PACIENTE VALIDADO · Falta autorización."
            if low_height
            else "PACIENTE VALIDADO · Falta ingresar el número de autorización."
        )
        return "validated", False, text
    text = (
        "PRELIMINAR · Editable; requiere autorización."
        if low_height
        else "VERSIÓN PRELIMINAR · Se puede imprimir y corregir. "
        "No cuenta como facturado y requiere número de autorización."
    )
    return "preliminary", False, text
