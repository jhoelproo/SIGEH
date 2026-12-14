"""Saving a receipt: ``save_receipt_with_items``, the one transaction that
writes a receipt with its items.

Moved out of CALCULOS_QT.py unchanged in behaviour. It still uses the
connection, permission checks, admission locks, price lookups and audit
helpers that live in CALCULOS_QT and reaches them as ``app.<name>``:
CALCULOS_QT binds its own module object with ``bind_application`` before it
imports this name. This module cannot simply ``import CALCULOS_QT``: the
executable runs that file as ``__main__``, so the import would load a second
copy with its own connection pool and state. Going through the module object
also keeps tests that patch ``CALCULOS_QT.<name>`` effective here.
"""

import json
import os
import psycopg2
from types import ModuleType

app: ModuleType | None = None


def bind_application(module: ModuleType) -> None:
    """Give this module the CALCULOS_QT module whose helpers it calls."""
    global app
    app = module


def save_receipt_with_items(
    recibo_id,
    numero,
    nombre,
    fecha,
    dx,
    ars,
    sala,
    total,
    pdf_filename,
    username,
    is_backdated,
    created_at,
    grouped,
    coverage="ASEGURADO",
    authorization_number="",
    admission_attention=None,
    admission_session_id="",
    document_context=None,
    verification_bypass=None,
    payment_status="",
    exemption_reason="",
    local_request_id="",
    local_request_hash="",
    committed_document=None,
    medication_markup_version=None,
):
    """Guarda cabecera, ítems, historial y snapshot con un solo commit.

    ``medication_markup_version`` is the markup version the station priced the
    medications with; a save after an administrator changed it is rejected.
    Replays of queued offline receipts pass None and keep their printed prices.
    """
    from receipt_edit_integrity import receipt_service_date, require_same_insurance
    fecha = receipt_service_date(fecha)
    # Already queued offline receipts keep their original authorization on replay.
    validate_authorization = app.numeric_authorization if local_request_id else app.billing_authorization
    authorization_number = validate_authorization(authorization_number)
    self_pay = app.is_self_pay(coverage)
    tariff_name = app.tariff_ars(coverage, ars)
    if self_pay:
        from self_pay_billing import validate_payment
        exemption_reason = validate_payment(coverage, payment_status, exemption_reason)
        ars = ""
        authorization_number = ""
        verification_bypass = None
    if str(ars or "").strip() and not app.medication_ars_is_selectable(ars):
        raise ValueError("SENASA SUBSIDIADO no se factura en este módulo.")
    from billing_field_policy import room_price
    room_price(sala)
    admission_values = list(app._admission_values(admission_attention))
    bypass_data = dict(verification_bypass or {})
    actor_user = {
        "username": str(username or ""),
        "role": str(bypass_data.get("role") or ""),
    }
    actor_user = app.get_user(str(username or "")) or {"username": str(username or ""), "role": ""}
    app._require_receipt_editor(actor_user, recibo_id)
    app.require_preliminary_authorization_for_user(actor_user, authorization_number, coverage)
    is_backdated = max(int(is_backdated), app.validate_receipt_date_for_user(fecha, actor_user))
    if self_pay and app.normalize_role(actor_user.get("role")) not in app.ROLE_PERMISSIONS:
        raise PermissionError("El usuario no está autorizado para registrar cobros.")
    if bypass_data and not admission_attention:
        bypass_reason = str(bypass_data.get("reason") or "").strip()
        if not app.can_bypass_patient_verification(actor_user):
            raise PermissionError(
                "Tu rol no puede crear recibos sin verificar una atención."
            )
        if len(bypass_reason) < 8:
            raise ValueError("El motivo para omitir la verificación es obligatorio.")
        bypass_data["reason"] = bypass_reason
        bypass_data["role"] = app.normalize_role(actor_user.get("role"))
        bypass_data["username"] = str(username or "Sistema")
        bypass_data["device"] = str(
            bypass_data.get("device")
            or os.environ.get("COMPUTERNAME")
            or "ESTACION"
        )
    elif not admission_attention and recibo_id is None and not self_pay:
        raise ValueError("Debes verificar una atención antes de crear el recibo.")
    if admission_attention:
        attention_data = (
            admission_attention.snapshot()
            if isinstance(admission_attention, app.AdmissionAttention)
            else dict(admission_attention)
        )
        attention_ars = str(
            attention_data.get("canonical_ars")
            or attention_data.get("ars")
            or ""
        )
        if not app.admission_ars_is_visible(attention_ars):
            raise ValueError(
                "La ARS de esta atención está excluida del flujo de validación."
            )
        if (
            bool(attention_data.get("uninsured"))
            or str(attention_data.get("coverage_status") or "")
            == app.COVERAGE_UNINSURED_DECLARED
        ):
            if not app.can_view_uninsured_patients(actor_user):
                raise PermissionError(
                    "Tu rol no puede facturar pacientes sin seguro."
                )
        app._require_initial_attention_readiness(attention_data, recibo_id)
    item_rows = []
    for categoria, items in grouped:
        item_ars = tariff_name if categoria in app.ARS_CATEGORIES else ""
        for item_name, precio, cantidad, item_total, _ in items:
            item_rows.append(
                (
                    categoria,
                    item_name,
                    float(precio),
                    int(cantidad),
                    float(item_total),
                    item_ars,
                )
            )

    from senasa_plan import (
        plan_change_details, plan_total, stored_plan_amounts, validate_plan_lines, without_plan,
    )
    validate_plan_lines(ars, coverage, sala, item_rows)
    previous_plan = {}

    editing = recibo_id is not None
    authorization_number = str(authorization_number or "").strip()
    if self_pay:
        document_state = app.DOCUMENT_READY
        review_status, review_reason = app.AUTH_REVIEW_NOT_APPLICABLE, ""
    elif bypass_data and not admission_attention:
        document_state, review_status, review_reason = (
            app.classify_privileged_bypass_authorization(authorization_number)
        )
    else:
        document_state = (
            app.DOCUMENT_READY
            if app.billing_is_ready_for_audit(
                patient_validated=bool(admission_attention),
                authorization=authorization_number,
            )
            else app.DOCUMENT_PRELIMINARY
        )
        review_status, review_reason = app.AUTH_REVIEW_NOT_APPLICABLE, ""
    authorization_changed_at = app.now_str() if authorization_number else None
    authorization_actor = (username or "Sistema") if authorization_number else None
    service_type = app._receipt_service_type(admission_attention)
    if admission_attention:
        admission_values[6] = str(username or "Sistema")
    with app.receipt_persistence_diagnostics(
        app.write_runtime_log, bypass=bypass_data,
        global_id=admission_values[15], source_id=admission_values[8],
    ), app.db_connect() as con:
        if local_request_id:
            from receipt_command_sync import lock_receipt_request
            confirmed = lock_receipt_request(con, local_request_id, local_request_hash, str(username))
            if confirmed is not None:
                return confirmed[0]
        from billing_item_rule_store import validate_honorarium_charge

        validate_honorarium_charge(con, ars, admission_values[13], without_plan(item_rows), recibo_id)
        from receipt_patient_correction import (
            correct_linked_name,
            correct_edited_receipt_metadata,
            lock_metadata_attention,
            normalized_patient_name,
        )
        name_attention = None
        if editing:
            nombre = normalized_patient_name(nombre)
            name_attention = lock_metadata_attention(con, recibo_id)
        from self_pay_billing import validate_amounts
        # Every receipt, not only self-pay: the ARS listing inherits these totals (audit F2).
        validate_amounts(sala, item_rows, total)
        app._require_current_medication_markup(con, item_rows, medication_markup_version)
        if self_pay:
            from self_pay_billing import validate_tariffs
            validate_tariffs(con, room=sala, items=item_rows, service_type=service_type, receipt_id=recibo_id)
        admission_processing = app._lock_and_validate_admission_processing(
            con,
            admission_attention,
            session_id=str(admission_session_id or ""),
            receipt_id=recibo_id,
            user_context=actor_user,
        )
        app._apply_shared_admission_identifiers(admission_values, admission_processing)
        if admission_attention and not (editing and app.is_administrator(actor_user)):
            from billing_admission_edit import validate_admission_snapshot
            validate_admission_snapshot(
                {"service_date": fecha}, {"service_date": attention_data.get("service_date") or attention_data.get("fecha")},
            )
        if not app.is_administrator(actor_user):
            from billing_field_policy import require_room_price
            old_price = None
            if editing:
                existing_price = con.execute(
                    "SELECT sala FROM recibos WHERE id=%s FOR UPDATE", (int(recibo_id),),
                ).fetchone()
                old_price = existing_price["sala"] if existing_price else None
                old_price = app._room_price_after_insurer_change(con, recibo_id, ars, actor_user, old_price)
            tariff = con.execute(
                "SELECT sala_emergencia,consulta_price FROM ars WHERE nombre=%s AND is_active=1 FOR SHARE",
                (tariff_name,),
            ).fetchone()
            if tariff_name and tariff is None and old_price is None:
                raise ValueError("No se pudo resolver la tarifa vigente de la ARS. Solicite revisión a ADMIN.")
            catalog_price = (
                tariff["consulta_price" if service_type == "CONSULTA" else "sala_emergencia"]
                if tariff else 0
            )
            require_room_price(admin=False, supplied=sala, catalog=catalog_price or 0, existing=old_price)
        if editing:
            current = con.execute(
                """SELECT estado_facturacion, revision_version, total, sala, ars, nombre, fecha, dx,
                          tipo_cobertura, numero_autorizacion, estado_documento, service_type,
                          admission_atencion_id, admission_global_attention_id, admission_nss_snapshot,
                          admission_cedula_snapshot, admission_source_instance_id,
                          specialty_snapshot,
                          verification_bypassed, verification_bypass_role,
                          verification_bypass_device, receipt_origin,
                          EXISTS(
                              SELECT 1 FROM recibo_facturacion_history h
                              WHERE h.recibo_id=recibos.id AND h.estado_nuevo='FACTURADO'
                          ) AS was_invoiced
                   FROM recibos WHERE id=%s FOR UPDATE""",
                (int(recibo_id),),
            ).fetchone()
            if not current:
                raise ValueError("El recibo que intentas editar ya no existe.")
            require_same_insurance(ars, coverage, dict(current), admin=app.user_has_permission(actor_user, app.PERMISSION_CHANGE_RECEIPT_ARS))
            from billing_field_policy import require_validated_header_edit
            require_validated_header_edit(
                auxiliary=app.normalize_role(actor_user.get("role")) in app.AUXILIARY_BILLING_ROLES and not self_pay,
                validated=bool(admission_attention),
                supplied={"nombre": nombre, "dx": dx, "fecha": fecha, "ars": ars, "sala": sala},
                previous=dict(current),
            )
            if bool(current.get("verification_bypassed")) and not admission_attention:
                document_state, review_status, review_reason = (
                    app.classify_privileged_bypass_authorization(authorization_number)
                )
            current_status = str(current["estado_facturacion"] or app.BILLING_UNCLASSIFIED)
            editable_statuses = (app.BILLING_PENDING, app.BILLING_UNCLASSIFIED, app.BILLING_NOT_INVOICED) if self_pay else (app.BILLING_PENDING, app.BILLING_UNCLASSIFIED)
            if current_status not in editable_statuses:
                raise ValueError(
                    f"El recibo está {app.BILLING_STATUS_LABELS.get(current_status, current_status).lower()} y no puede editarse. "
                    "Debe reabrirse como pendiente antes de modificarlo."
                )
            corrected_name = correct_linked_name(
                con,
                {**current, "id": int(recibo_id)},
                name_attention,
                nombre,
                actor_user,
            )
            app._apply_corrected_admission_metadata(admission_values, corrected_name)
            if str(current["ars"] or "").strip().casefold() != str(ars or "").strip().casefold():
                from billing_money import money
                from receipt_ars_correction import require_current_tariff, correct_linked_insurer
                service_type = str(current["service_type"] or service_type)
                require_current_tariff(
                    con, ars, sala, without_plan(item_rows), money(total) - plan_total(item_rows),
                    service_type, app.get_effective_price,
                )
                if current["admission_atencion_id"] or current["admission_global_attention_id"]:
                    corrected = correct_linked_insurer(con, dict(current), attention_data if admission_attention else None, ars, actor_user)
                    admission_values[4] = corrected["canonical_ars"]
                    admission_values[7] = corrected["source_updated_at"]
                    admission_values[9] = corrected["snapshot_hash"]
                    admission_values[10] = corrected["coverage_status"]
                    admission_values[11] = corrected["readiness"]
            has_new_attention = admission_values[0] is not None
            from receipt_list_consistency import restore_legacy_list_identity
            current = restore_legacy_list_identity(con, recibo_id, dict(current))
            corrected_metadata = correct_edited_receipt_metadata(
                con,
                {**current, "id": int(recibo_id)},
                name_attention,
                fecha,
                authorization_number,
                actor_user,
                app.now_str(),
            )
            app._apply_corrected_admission_metadata(admission_values, corrected_metadata)
            if current.get("admission_atencion_id") and current.get("specialty_snapshot"):
                admission_values[13] = current["specialty_snapshot"]
            effective_attention_id = (
                current["admission_atencion_id"] or admission_values[0]
            )
            effective_nss = (
                admission_values[2] if has_new_attention
                else current["admission_nss_snapshot"]
            )
            effective_cedula = (
                admission_values[3] if has_new_attention
                else current["admission_cedula_snapshot"]
            )
            effective_source = (
                admission_values[8]
                if str(admission_values[8] or "").strip()
                else current["admission_source_instance_id"]
            )
            corrected_key = app._guard_active_receipt_duplicate(
                con, nombre=nombre, fecha=fecha, username=username,
                attention_id=effective_attention_id, nss=effective_nss,
                cedula=effective_cedula, source_instance_id=effective_source,
                exclude_id=recibo_id,
            )
            updated = con.execute(
                """UPDATE recibos
                   SET nombre=%s, fecha=%s, dx=%s, ars=%s, tipo_cobertura=%s, sala=%s, total=%s,
                       is_backdated=%s, revision_version=revision_version+1,
                       dedup_key=CASE WHEN nombre IS DISTINCT FROM %s
                           THEN %s ELSE dedup_key END,
                       numero_autorizacion=%s,
                       autorizacion_at=CASE
                           WHEN COALESCE(numero_autorizacion,'')<>%s THEN %s
                           ELSE autorizacion_at END,
                       autorizacion_por=CASE
                           WHEN COALESCE(numero_autorizacion,'')<>%s THEN %s
                           ELSE autorizacion_por END,
                       estado_documento=%s,
                       review_status=%s,review_reason=%s,
                       auditoria_asignada_a=NULL, auditoria_asignada_at=NULL,
                       auditoria_checklist_json=NULL, auditoria_preflight_json=NULL,
                       auditoria_riesgo=0,
                       admission_atencion_id=COALESCE(admission_atencion_id,%s),
                       admission_paciente_id=COALESCE(admission_paciente_id,%s),
                       admission_nss_snapshot=CASE WHEN %s IS NULL
                           THEN admission_nss_snapshot ELSE %s END,
                       admission_cedula_snapshot=CASE WHEN %s IS NULL
                           THEN admission_cedula_snapshot ELSE %s END,
                       admission_ars_snapshot=CASE WHEN %s IS NULL
                           THEN admission_ars_snapshot ELSE %s END,
                       admission_linked_at=COALESCE(admission_linked_at,%s),
                       admission_linked_by=COALESCE(admission_linked_by,%s),
                       admission_source_updated_at=CASE WHEN %s IS NULL
                           THEN admission_source_updated_at ELSE %s END,
                       admission_source_instance_id=COALESCE(
                           NULLIF(%s,''), admission_source_instance_id),
                       admission_global_attention_id=COALESCE(
                           %s::UUID, admission_global_attention_id),
                       admission_snapshot_hash=COALESCE(
                           NULLIF(%s,''), admission_snapshot_hash),
                       admission_coverage_status=COALESCE(
                           NULLIF(%s,''), admission_coverage_status),
                       admission_readiness=COALESCE(
                           NULLIF(%s,''), admission_readiness),
                       turno_origen_id=COALESCE(turno_origen_id,%s),
                       turno_procesamiento_id=COALESCE(turno_procesamiento_id,%s),
                       herencia_estado=COALESCE(herencia_estado,%s),
                       herencia_procesada_at=COALESCE(herencia_procesada_at,%s),
                       herencia_procesada_por=COALESCE(herencia_procesada_por,%s),
                       service_type=COALESCE(NULLIF(%s,''), service_type),
                       specialty_snapshot=COALESCE(NULLIF(%s,''), specialty_snapshot),
                       admission_username_snapshot=COALESCE(NULLIF(%s,''), admission_username_snapshot)
                   WHERE id=%s AND (estado_facturacion IN ('PENDIENTE','SIN_CLASIFICAR')
                     OR (%s AND estado_facturacion='NO_FACTURADO'))""",
                (
                    nombre or "", fecha or "", dx or "", ars or "", coverage,
                    float(sala), float(total), int(is_backdated), nombre,
                    corrected_key or None, authorization_number,
                    authorization_number, authorization_changed_at,
                    authorization_number, authorization_actor,
                    document_state, review_status, review_reason or None,
                    admission_values[0], admission_values[1],
                    admission_values[0], admission_values[2],
                    admission_values[0], admission_values[3],
                    admission_values[0], admission_values[4],
                    admission_values[5], admission_values[6],
                    admission_values[0], admission_values[7],
                    admission_values[8], admission_values[15], admission_values[9],
                    admission_values[10], admission_values[11],
                    (
                        admission_processing.get("turno_origen_id")
                        if admission_processing else None
                    ),
                    (
                        admission_processing.get("turno_procesamiento_id")
                        if admission_processing else None
                    ),
                    (
                        admission_processing.get("herencia_estado")
                        if admission_processing else None
                    ),
                    app.now_str() if admission_processing else None,
                    str(username or "Sistema") if admission_processing else None,
                    service_type, admission_values[13], admission_values[14],
                    int(recibo_id), self_pay,
                ),
            )
            if updated.rowcount != 1:
                raise ValueError("El estado del recibo cambió mientras se editaba. Actualiza el historial.")
            previous_plan = stored_plan_amounts(con, recibo_id)
            con.execute("DELETE FROM recibo_items WHERE recibo_id=%s", (int(recibo_id),))
            saved_id = int(recibo_id)
            action = "Editar recibo pendiente"
            previous_total = float(current["total"] or 0)
            next_revision = int(current["revision_version"] or 0) + 1
            was_invoiced = bool(current["was_invoiced"])
            details = (
                f"Recibo {numero} - Total RD$ {previous_total:,.2f} -> "
                f"RD$ {float(total):,.2f} - Versión {next_revision}"
            )
        else:
            app._guard_active_receipt_duplicate(
                con, nombre=nombre, fecha=fecha, username=username,
                attention_id=admission_values[0], nss=admission_values[2],
                cedula=admission_values[3],
                source_instance_id=admission_values[8],
            )
            cur = con.execute(
                """INSERT INTO recibos(
                       numero, nombre, fecha, dx, ars, tipo_cobertura, sala, total, pdf_filename,
                       username, created_at, is_backdated, pdf_synced,
                       estado_facturacion, estado_facturacion_at, numero_autorizacion,
                       autorizacion_at, autorizacion_por, estado_documento,
                       review_status,review_reason
                       ,document_storage_mode
                       ,admission_atencion_id, admission_paciente_id,
                       admission_nss_snapshot, admission_cedula_snapshot,
                       admission_ars_snapshot, admission_linked_at,
                       admission_linked_by, admission_source_updated_at,
                       admission_source_instance_id, admission_snapshot_hash,
                       admission_global_attention_id,
                       admission_coverage_status, admission_readiness,
                       turno_origen_id, turno_procesamiento_id,
                       herencia_estado, herencia_procesada_at,
                       herencia_procesada_por,
                       service_type, specialty_snapshot, admission_username_snapshot
                   ) VALUES(
                       %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0,%s,%s,%s,%s,%s,%s,%s,%s,
                       %s,
                       %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                       %s,%s,%s,%s,%s,%s,%s,%s
                   )
                   RETURNING id""",
                (
                    int(numero), nombre or "", fecha or "", dx or "", ars or "", coverage,
                    float(sala), float(total), "", username or "",
                    created_at or app.now_str(), int(is_backdated),
                    app.BILLING_NOT_INVOICED if self_pay else app.BILLING_PENDING, created_at or app.now_str(),
                    authorization_number, authorization_changed_at,
                    authorization_actor,
                    document_state,
                    review_status,
                    review_reason or None,
                    app.new_receipt_storage_mode(),
                    *admission_values[:10], admission_values[15],
                    admission_values[10], admission_values[11],
                    (
                        admission_processing.get("turno_origen_id")
                        if admission_processing else None
                    ),
                    (
                        admission_processing.get("turno_procesamiento_id")
                        if admission_processing else None
                    ),
                    (
                        admission_processing.get("herencia_estado")
                        if admission_processing else None
                    ),
                    app.now_str() if admission_processing else None,
                    str(username or "Sistema") if admission_processing else None,
                    service_type, admission_values[13], admission_values[14],
                ),
            )
            saved_id = int(cur.fetchone()[0])
            if bypass_data:
                con.execute(
                    """UPDATE recibos
                       SET verification_bypassed=TRUE,
                           verification_bypass_reason=%s,
                           verification_bypass_by=%s,
                           verification_bypass_role=%s,
                           verification_bypass_device=%s,
                           verification_bypass_at=NOW(),
                           receipt_origin='MANUAL_PRIVILEGED'
                       WHERE id=%s""",
                    (
                        bypass_data["reason"], str(username or "Sistema"),
                        bypass_data["role"], bypass_data["device"], saved_id,
                    ),
                )
            else:
                con.execute(
                    "UPDATE recibos SET receipt_origin='ADMISSION_LINKED' WHERE id=%s",
                    (saved_id,),
                )
            con.execute(
                """INSERT INTO recibo_facturacion_history(
                       recibo_id, estado_anterior, estado_nuevo, realizado_por, realizado_at,
                       motivo, observacion, referencia, total_al_momento, ars_al_momento, recibo_version
                   ) VALUES(%s,NULL,%s,%s,%s,%s,%s,%s,%s,%s,0)""",
                (
                    saved_id, app.BILLING_NOT_INVOICED if self_pay else app.BILLING_PENDING, str(username or "Sistema"), app.now_str(),
                    "Creación del recibo",
                    f"Cobro directo: {payment_status}" if self_pay else "Documento completo; listo para auditoría"
                    if document_state == app.DOCUMENT_READY
                    else "Documento preliminar pendiente de autorización",
                    "",
                    float(total), ars or "",
                ),
            )
            action = "Generar recibo pendiente"
            details = (
                f"Recibo {numero} - Total ${float(total):,.2f} "
                f"(Pasado: {bool(is_backdated)})"
            )

        if bypass_data and not editing:
            event_at = app.now_str()
            con.execute(
                """INSERT INTO recibo_facturacion_history(
                       recibo_id,estado_anterior,estado_nuevo,realizado_por,
                       realizado_at,motivo,observacion,evento_tipo,
                       total_al_momento,ars_al_momento,recibo_version
                   ) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0)""",
                (
                    saved_id, app.BILLING_PENDING, app.BILLING_PENDING,
                    str(username or "Sistema"), event_at,
                    bypass_data["reason"],
                    "Recibo creado sin vínculo a una atención por rol autorizado",
                    "PATIENT_VERIFICATION_BYPASSED",
                    float(total), str(ars or ""),
                ),
            )
            app._insert_action_history(
                con,
                str(username or "Sistema"),
                "BYPASS_RECEIPT_CREATED",
                (
                    f"Recibo {numero}; motivo={bypass_data['reason']}; "
                    f"dispositivo={bypass_data['device']}"
                ),
                module="Facturación",
                entity_type="recibo",
                entity_id=str(saved_id),
                role=bypass_data["role"],
                created_at=event_at,
            )
            if review_status == app.AUTH_REVIEW_PENDING:
                app._insert_action_history(
                    con,
                    str(username or "Sistema"),
                    "BYPASS_RECEIPT_REVIEW_FLAGGED",
                    (
                        f"Recibo {numero}; motivo_revision={review_reason}; "
                        f"dispositivo={bypass_data['device']}"
                    ),
                    module="Facturación",
                    entity_type="recibo",
                    entity_id=str(saved_id),
                    role=bypass_data["role"],
                    created_at=event_at,
                )

        if (
            editing
            and bool(current.get("verification_bypassed"))
            and not admission_attention
            and review_status == app.AUTH_REVIEW_PENDING
        ):
            app._insert_action_history(
                con,
                str(username or "Sistema"),
                "BYPASS_RECEIPT_REVIEW_FLAGGED",
                (
                    f"Recibo {numero}; motivo_revision={review_reason}; "
                    "origen=EDICION_RECIBO_BYPASS"
                ),
                module="Facturación",
                entity_type="recibo",
                entity_id=str(saved_id),
                role=str(current.get("verification_bypass_role") or ""),
                created_at=app.now_str(),
            )

        if (
            editing
            and admission_values[0] is not None
            and bool(current.get("verification_bypassed"))
            and current.get("admission_atencion_id") is None
        ):
            app._insert_action_history(
                con,
                str(username or "Sistema"),
                "ADMISSION_ATTENTION_LINKED_LATER",
                (
                    f"Recibo {numero}; atención={int(admission_values[0])}; "
                    f"dispositivo={os.environ.get('COMPUTERNAME') or 'ESTACION'}; "
                    "resultado=VINCULADO"
                ),
                module="Facturación",
                entity_type="recibo",
                entity_id=str(saved_id),
                role=app.normalize_role(actor_user.get("role")),
            )

        if (
            admission_processing
            and not admission_processing.get("already_linked")
            and admission_values[0] is not None
        ):
            con.execute(
                """UPDATE admission_billing_claims
                   SET turno_origen_id=%s,turno_procesamiento_id=%s,
                       estado_herencia=%s,processed_at=NOW(),receipt_id=%s,
                       expires_at=NOW()
                   WHERE source_instance_id=%s AND attention_id=%s
                     AND session_id=%s""",
                (
                    admission_processing["turno_origen_id"],
                    admission_processing["turno_procesamiento_id"],
                    admission_processing["herencia_estado"],
                    saved_id,
                    str(admission_values[8] or "LEGACY"),
                    int(admission_values[0]),
                    str(admission_session_id or ""),
                ),
            )
            app._upsert_admission_inheritance(
                con,
                source_instance_id=str(admission_values[8] or "LEGACY"),
                attention_id=int(admission_values[0]),
                turno_origen_id=admission_processing["turno_origen_id"],
                estado="COMPLETADA",
                turno_procesamiento_id=admission_processing[
                    "turno_procesamiento_id"
                ],
                processed_by=str(username or "Sistema"),
                receipt_id=saved_id,
            )

        if item_rows:
            cursor = con.con.cursor()
            psycopg2.extras.execute_values(
                cursor,
                """INSERT INTO recibo_items(
                       recibo_id, categoria, nombre, precio_unit, cantidad, total, ars
                   ) VALUES %s""",
                [(saved_id, *row) for row in item_rows],
                page_size=500,
            )

        plan_details = plan_change_details(previous_plan, item_rows)
        if plan_details:
            app._insert_action_history(
                con, str(username or "Sistema"), "Montos del plan SENASA",
                f"Recibo {numero}: {plan_details}",
                module="Facturación", entity_type="recibo", entity_id=str(saved_id),
                role=app.normalize_role(actor_user.get("role")), ars_name=str(ars or ""),
            )

        if editing:
            revision_snapshot = {
                "previous": {
                    "name": str(current["nombre"] or ""),
                    "service_date": str(current["fecha"] or ""),
                    "total": previous_total,
                    "room": float(current["sala"] or 0),
                    "ars": str(current["ars"] or ""),
                    "coverage": str(current["tipo_cobertura"] or ""),
                    "authorization": str(current["numero_autorizacion"] or ""),
                    "document_state": str(current["estado_documento"] or app.DOCUMENT_PRELIMINARY),
                },
                "new": {
                    "name": str(nombre or ""),
                    "service_date": str(fecha or ""),
                    "total": float(total),
                    "room": float(sala),
                    "ars": str(ars or ""),
                    "coverage": str(coverage or ""),
                    "authorization": authorization_number,
                    "document_state": document_state,
                    "item_count": len(item_rows),
                },
                "difference": float(total) - previous_total,
                "previously_invoiced": was_invoiced,
            }
            con.execute(
                """INSERT INTO recibo_facturacion_history(
                       recibo_id, estado_anterior, estado_nuevo, realizado_por, realizado_at,
                       motivo, observacion, referencia, evento_tipo, preflight_json, riesgo,
                       total_al_momento, ars_al_momento, recibo_version
                   ) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0,%s,%s,%s)""",
                (
                    saved_id, current_status, current_status, str(username or "Sistema"),
                    app.now_str(),
                    "Edición posterior a reapertura" if was_invoiced else "Edición de recibo pendiente",
                    (
                        f"Monto anterior RD$ {previous_total:,.2f}; "
                        f"monto nuevo RD$ {float(total):,.2f}; "
                        f"diferencia RD$ {float(total) - previous_total:+,.2f}"
                    ),
                    authorization_number or None,
                    "EDICION_POST_REAPERTURA" if was_invoiced else "EDICION_DOCUMENTO",
                    json.dumps(revision_snapshot, ensure_ascii=False),
                    float(total), str(ars or ""), next_revision,
                ),
            )

        if self_pay:
            from self_pay_billing import save_payment
            save_payment(con, saved_id, coverage, payment_status, exemption_reason, username)
            con.execute("UPDATE recibos SET receipt_origin='SELF_PAY',estado_facturacion='NO_FACTURADO' WHERE id=%s", (saved_id,))
            document_context = {**dict(document_context or {}), "payment_status": payment_status, "exemption_reason": exemption_reason}

        if editing:
            from receipt_list_consistency import sync_pending_lists

            if str(current["ars"] or "") != str(ars or ""):
                from receipt_ars_correction import detach_previous_insurer_batches

                detach_previous_insurer_batches(con, saved_id, ars, str(username or "Sistema"), app.now_str())
            sync_pending_lists(con, saved_id, str(username or "Sistema"), app.now_str())

        document_version = app.save_receipt_document_snapshot(
            con,
            saved_id,
            str(username or "Sistema"),
            document_context=dict(document_context or {}),
            target_storage_mode=(
                app.new_receipt_storage_mode() if not editing else None
            ),
        )
        saved_storage_mode = (
            document_version.get("storage_mode")
            or (app.new_receipt_storage_mode() if not editing else "SNAPSHOT")
        )
        con.execute(
            "INSERT INTO action_history(username, action, details, created_at) VALUES(%s,%s,%s,%s)",
            (
                str(username or "Sistema"),
                action,
                (
                    f"{details} - Documento v{document_version['version']} "
                    f"{saved_storage_mode}"
                ),
                app.now_str(),
            ),
        )

        if local_request_id:
            from receipt_command_sync import confirm_receipt_request
            confirm_receipt_request(con, local_request_id, local_request_hash, saved_id)

    if committed_document is not None:
        committed_document.update(document_version)
        committed_document["receipt_number"] = document_version["snapshot"]["header"]["receipt_number"]
    return saved_id
