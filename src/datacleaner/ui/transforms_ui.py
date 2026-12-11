"""Widget-level transformation callbacks: per-column add/edit/delete/reorder,
and the bulk-apply handler. The action vocabulary itself — parameter widgets,
build/seed/describe logic — lives in ``transformation_forms.py``; this module
owns the Streamlit callbacks that drive those forms."""

from __future__ import annotations

from collections.abc import MutableMapping
from typing import Any

import streamlit as st

from datacleaner.ui.session import current
from datacleaner.ui.transformation_forms import (
    build_from_params,
    clear_param_keys,
    read_params,
    seed_params,
)
from datacleaner.ui.transforms import (
    append_transformation,
    bulk_apply_transformation,
    move_transformation,
    remove_transformation,
    replace_transformation,
    select_columns_by_pattern,
    select_columns_by_type,
)


def reset_column_context_widgets(
    state: MutableMapping[str, Any] | None = None,
) -> None:
    """Clear per-column accordion widget state so a freshly loaded dictionary is
    reflected, instead of stale widget values carried over from a prior dictionary.

    Keyed widgets (standardized name, constraints, violation policy, transformations)
    keep their last value across reruns; when the whole dictionary is replaced we must
    drop those keys so each widget re-initialises from the new dictionary's values.

    Called by ``DefinitionsSession`` during its transitions (new upload, dictionary
    load); this module owns the widget names, so the prefix list lives here.
    ``state`` defaults to ``st.session_state``; the session passes its own mapping
    so tests can run without a Streamlit runtime.
    """
    target = st.session_state if state is None else state
    prefixes = (
        "std_",
        "desc_",
        "type_",
        "min_",
        "max_",
        "regex_",
        "av_",
        "din_",
        "vr_",
        "add_type_",
        "add_value_",
        "add_p_",
        "add_p_mapping_",  # for map_values
        "add_p_min_policy_",
        "add_p_max_policy_",
        "add_p_min_value_",
        "add_p_max_value_",
        "add_btn_",
        "tf_up_",
        "tf_down_",
        "tf_del_",
        "tf_edit_",
        "edit_p_",
        "acc_",
        "fix_min_policy_",
        "fix_max_policy_",
        "fix_min_val_",
        "fix_max_val_",
        "fix_set_range_",
    )
    for key in list(target.keys()):
        if isinstance(key, str) and key.startswith(prefixes):
            del target[key]


def _append_transformation_callback(col: str) -> None:
    """Streamlit on_click handler: append the selected transformation to a column."""
    add_type = st.session_state.get(f"add_type_{col}", "")
    if not add_type:
        return
    dictionary = current().dictionary
    if dictionary is None:
        return
    profile = dictionary.profiles[col]
    transformation = build_from_params(add_type, read_params(add_type, "add_p_", f"_{col}"))
    if transformation is not None:
        append_transformation(profile, transformation)
        dictionary.configured = True
        st.toast(f"Added {add_type} to {col}")
    elif add_type != "set_range":
        # set_range already shows its own, more specific warning.
        st.warning(f"Could not build the {add_type} transformation — check the inputs.")
    st.session_state[f"add_type_{col}"] = None


# Session-state key holding the ``(column, index)`` of the transformation row
# whose delete button was clicked but not yet confirmed. Absent means no delete
# is pending; only one row can be armed at a time.
PENDING_DELETE_KEY = "tf_del_pending"


def _request_delete_callback(col: str, index: int) -> None:
    """Streamlit on_click handler: arm the delete confirmation for a row.

    The first click must not delete anything; the row re-renders with an
    inline Delete/Cancel confirmation instead.
    """
    st.session_state[PENDING_DELETE_KEY] = (col, index)


def _confirm_delete_callback(col: str, index: int) -> None:
    """Streamlit on_click handler: confirmed delete of a transformation."""
    st.session_state.pop(PENDING_DELETE_KEY, None)
    dictionary = current().dictionary
    if dictionary is None:
        return
    remove_transformation(dictionary.profiles[col], index)


def _cancel_delete_callback() -> None:
    """Streamlit on_click handler: dismiss the delete confirmation."""
    st.session_state.pop(PENDING_DELETE_KEY, None)


def _move_transformation_callback(col: str, index: int, delta: int) -> None:
    """Streamlit on_click handler: reorder a transformation by ``delta``."""
    # Reordering shifts row indices, so a pending delete confirmation could
    # end up pointing at the wrong row; drop it.
    st.session_state.pop(PENDING_DELETE_KEY, None)
    dictionary = current().dictionary
    if dictionary is None:
        return
    move_transformation(dictionary.profiles[col], index, delta)


def _clear_edit_widgets(col: str, index: int) -> None:
    """Remove the edit-form widget keys for transformation ``index`` of ``col``.

    The key list is derived from ACTION_FORMS, so every action's parameters
    clear without a hand-maintained list.
    """
    clear_param_keys("edit_p_", f"_{col}_{index}")


def _start_edit_callback(col: str, index: int) -> None:
    """Streamlit on_click handler: enter edit mode for one transformation.

    Only one row per column is editable at a time; the previous edit's widget
    keys are cleared so its unsaved changes are discarded.
    """
    previous = st.session_state.get(f"tf_edit_{col}")
    if isinstance(previous, int):
        _clear_edit_widgets(col, previous)
    # An open edit form disables delete anyway; drop a stale confirmation so it
    # cannot resurface pointing at a shifted row after the edit ends.
    st.session_state.pop(PENDING_DELETE_KEY, None)
    dictionary = current().dictionary
    if dictionary is None:
        return
    profile = dictionary.profiles[col]
    tf = profile.transformations[index]
    # Seed the edit form from the transformation's current params. List params
    # are never truncated: ``allowed`` is joined as full newline-separated
    # text (one value per line) and ``mapping`` as one ``key -> value`` line
    # per entry.
    seed_params(tf.type, tf.params, "edit_p_", f"_{col}_{index}", col)
    st.session_state[f"tf_edit_{col}"] = index


def _cancel_edit_callback(col: str, index: int) -> None:
    """Streamlit on_click handler: leave edit mode without saving."""
    st.session_state.pop(f"tf_edit_{col}", None)
    _clear_edit_widgets(col, index)


def _save_edit_callback(col: str, index: int) -> None:
    """Streamlit on_click handler: replace the edited transformation in place."""
    dictionary = current().dictionary
    if dictionary is None:
        return
    profile = dictionary.profiles[col]
    if not (0 <= index < len(profile.transformations)):
        return
    tf = profile.transformations[index]
    transformation = build_from_params(
        tf.type, read_params(tf.type, "edit_p_", f"_{col}_{index}")
    )
    if transformation is not None:
        transformation.origin = tf.origin
        replace_transformation(profile, index, transformation)
        dictionary.configured = True
        st.session_state.pop(f"tf_edit_{col}", None)
        _clear_edit_widgets(col, index)
        st.toast(f"Updated {tf.type} on {col}")
    elif tf.type != "set_range":
        # set_range already shows its own, more specific warning.
        st.warning("Could not update the transformation — check the inputs.")


def _bulk_apply_callback() -> None:
    """Streamlit on_click handler: apply the configured transformation to selected columns."""
    mode = st.session_state.get("bulk_mode") or "by_type"
    action = st.session_state.get("bulk_action")
    if not action:
        return

    dictionary = current().dictionary
    if dictionary is None:
        return
    if mode == "by_type":
        data_type = st.session_state.get("bulk_type", "")
        columns = select_columns_by_type(dictionary, data_type)
    elif mode == "by_pattern":
        pattern = st.session_state.get("bulk_pattern", "")
        columns = select_columns_by_pattern(dictionary, pattern)
    elif mode == "multi_select":
        columns = st.session_state.get("bulk_columns", [])
    else:
        return

    if not columns:
        st.warning("No columns matched the current selection.")
        return

    transformation = build_from_params(action, read_params(action, "bulk_p_"))
    if transformation is not None:
        bulk_apply_transformation(dictionary, columns, transformation)
        st.toast(f"Applied {action} to {len(columns)} column(s)")
    elif action != "set_range":
        # set_range already shows its own, more specific warning.
        st.warning(f"Could not build the {action} transformation — check the inputs.")

    # Reset the bulk-apply form state after successful application. These keys
    # are ASSIGNED (not deleted): assigning via the Session State API is what
    # pushes the reset values to the browser so the form visibly clears — a
    # backend `del` only resets the server-side state, which the browser
    # ignores for widgets it already knows. This is warning-free as long as
    # none of the backing widgets declare defaults: bulk_mode's default was
    # therefore moved to an explicit init in render_bulk_apply_panel, and
    # text_input/selectbox/multiselect without defaults never conflict.
    st.session_state["bulk_mode"] = "by_type"
    st.session_state["bulk_type"] = ""
    st.session_state["bulk_pattern"] = ""
    st.session_state["bulk_columns"] = []
    st.session_state["bulk_action"] = None
    # Every parameter widget's key is dropped — the list is derived from
    # ACTION_FORMS, so a new action resets automatically (a hand-written list
    # had already drifted once: the validate widgets were never reset).
    clear_param_keys("bulk_p_")
    # The two selects keep their defaults via assignment, for the same
    # browser-sync reason as the keys above.
    st.session_state["bulk_p_mode"] = "lower"
    st.session_state["bulk_p_strategy"] = "value"
