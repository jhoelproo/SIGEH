"""Find one projected attention by its identity, in a form PostgreSQL can index.

A receipt points at its attention either by the central UUID or, for older
links, by the local attention number and its source. Comparing the UUID column
as text (``global_attention_id::TEXT=%s``) gives the right row but hides the
column from its unique index, so every lookup reads the whole projection.

``projection_identity_filter`` returns the same match as that text comparison
as a condition on the bare columns. The text comparison only ever matched the
canonical spelling PostgreSQL prints for a UUID, so any other value (not a
UUID, or a UUID written another way) matches no row and needs no query.
"""

from __future__ import annotations

import uuid


def projection_identity_filter(
    global_attention_id, attention_id, source_instance_id
) -> tuple[str, tuple] | None:
    """Condition and parameters for one projected attention, or None for no match.

    The condition names ``global_attention_id``, ``attention_id`` and
    ``source_instance_id`` without an alias: use it where the projection is the
    only table in scope.
    """
    global_id = str(global_attention_id or "")
    if not global_id:
        return (
            "attention_id=%s AND source_instance_id=%s",
            (attention_id, source_instance_id),
        )
    try:
        canonical = str(uuid.UUID(global_id))
    except ValueError:
        return None
    if canonical != global_id:
        return None
    return "global_attention_id=%s::uuid", (global_id,)
