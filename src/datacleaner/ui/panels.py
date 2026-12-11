"""Large widget panels: per-column context inputs and bulk-apply."""

from __future__ import annotations

import streamlit as st

from datacleaner.core.column_profiling import _suggest_standardized_name
from datacleaner.core.data_dictionary import DataDictionary
from datacleaner.core.transformations import Transformation
from datacleaner.ui.dictionary_views import format_constraints
from datacleaner.ui.session import current
from datacleaner.ui.transformation_forms import (
    ACTION_FORMS,
    action_options,
    add_preview,
    apply_initial_seed,
    describe_transformation,
    format_action_option,
    read_params,
    ready_to_save,
    render_params,
)
from datacleaner.ui.transforms import (
    select_columns_by_pattern,
    select_columns_by_type,
)
from datacleaner.ui.transforms_ui import (
    PENDING_DELETE_KEY,
    _append_transformation_callback,
    _bulk_apply_callback,
    _cancel_delete_callback,
    _cancel_edit_callback,
    _confirm_delete_callback,
    _move_transformation_callback,
    _request_delete_callback,
    _save_edit_callback,
    _start_edit_callback,
)

# The action dropdowns list actions alphabetically and stably.
_ACTION_OPTIONS = action_options()

# Layout for the per-transformation rows (see the ``tf_row_`` containers in
# _render_column_context_inputs). Streamlit hard-codes flex-wrap on horizontal
# containers and has no built-in text-overflow support, so this scoped
# stylesheet keeps the action buttons on a single line at the right edge and
# lets the description shrink with a text ellipsis instead. The selectors only
# match blocks whose key starts with ``tf_row_``, so other layouts are untouched.
_TRANSFORM_ROW_CSS = """
<style>
[class*="st-key-tf_row_"] {
    flex-wrap: nowrap;
}
[class*="st-key-tf_row_"] > [data-testid="stElementContainer"] {
    flex-shrink: 0;
}
[class*="st-key-tf_row_"] > [data-testid="stElementContainer"]:first-child {
    flex: 1 1 auto;
    min-width: 0;
}
[class*="st-key-tf_row_"] [data-testid="stMarkdownContainer"] {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
}
</style>
"""


def _render_transformation_edit_form(name: str, index: int, tf: Transformation) -> None:
    """Render the inline edit form for the transformation at ``index``.

    Renders the action's parameter widgets from ACTION_FORMS, pre-filled from
    the transformation's current params (see ``seed_params``). The action type
    is fixed while editing: changing type means delete + re-add.
    """
    suffix = f"{name}_{index}"
    st.markdown(f"**Edit {index + 1}: `{tf.type}`**")

    row = ACTION_FORMS.get(tf.type)
    if row is not None and row.params:
        # explicit_defaults=False: seed_params just wrote every key via the
        # Session State API, so declared defaults would only trip Streamlit's
        # state-duplication policy — the seeded values win regardless.
        render_params(
            tf.type, "edit_p_", f"_{suffix}", col=name, explicit_defaults=False
        )
    else:
        # trim / drop_column / drop_null — and legacy actions loaded from
        # saved files — carry no editable parameters.
        st.caption("This transformation has no parameters.")

    needs_bound = row is not None and not ready_to_save(
        tf.type, read_params(tf.type, "edit_p_", f"_{suffix}")
    )
    c_save, c_cancel = st.columns(2)
    c_save.button(
        "Save changes",
        key=f"tf_edit_save_{suffix}",
        on_click=_save_edit_callback,
        args=(name, index),
        type="primary",
        disabled=needs_bound,
        help="Enter a minimum and/or maximum first" if needs_bound else None,
    )
    c_cancel.button(
        "Cancel",
        key=f"tf_edit_cancel_{suffix}",
        on_click=_cancel_edit_callback,
        args=(name, index),
    )


def render_column_context_inputs(dictionary: DataDictionary) -> None:
    """Render the per-column accordion (ColumnContextInput) and write edits back.

    ``dictionary`` must be the session's current dictionary. Each column card exposes
    the derived constraints summary (read-only), an explicit allowed-values
    suggestion, and an ordered transformation list with add / edit / remove /
    reorder controls. Edits are written back into the dictionary in place as the
    widgets are rendered.
    """
    for name, profile in dictionary.profiles.items():
        checkbox_on = current().standardize_columns
        widget_key = f"std_{name}"
        if checkbox_on and not profile.standardized_name:
            suggested = _suggest_standardized_name(name)
            profile.standardized_name = suggested
            st.session_state[widget_key] = suggested
        elif widget_key not in st.session_state and profile.standardized_name:
            st.session_state[widget_key] = profile.standardized_name
        desc_widget_key = f"desc_{name}"
        if desc_widget_key not in st.session_state:
            st.session_state[desc_widget_key] = profile.description
        heading = f"Column: {name}" + (f" ({profile.standardized_name})" if profile.standardized_name else "")
        # One-line summary in the heading so columns are scannable while collapsed.
        heading_bits = [profile.data_type or "unknown type"]
        heading_meta = profile.metadata
        if heading_meta.missing_count is not None:
            heading_bits.append(f"{heading_meta.missing_count} nulls")
        if profile.transformations:
            n_tfs = len(profile.transformations)
            heading_bits.append(f"{n_tfs} transformation{'s' if n_tfs != 1 else ''}")
        heading += " · " + " · ".join(heading_bits)
        with st.expander(heading, expanded=False, key=f"acc_{name}"):
            # Inline column badges / summary to avoid heavy nested tables
            meta = profile.metadata
            type_str = profile.data_type or "unknown"
            range_str = f" | Range: {meta.min_value} - {meta.max_value}" if meta.min_value is not None or meta.max_value is not None else ""
            if meta.missing_count is None:
                nulls_str = ""
            elif meta.null_ratio is not None and meta.missing_count != 0:
                nulls_str = f" | Nulls: {meta.missing_count} ({meta.null_ratio:.1%})"
            else:
                nulls_str = f" | Nulls: {meta.missing_count}"
            unique_str = f" | Unique: {meta.distinct_count}" if meta.distinct_count is not None else ""
            st.caption(f"**Type**: {type_str}{range_str}{nulls_str}{unique_str}")

            # Type mismatch badge (if dictionary was loaded with different type)
            mismatches = current().type_mismatches
            if name in mismatches:
                dict_type, detected_type = mismatches[name]
                st.caption(f":material/warning: Type mismatch: dictionary={dict_type}, detected={detected_type} — using detected type")

            c_name, c_desc = st.columns(2)
            with c_name:
                profile.standardized_name = st.text_input(
                    "Standardized name", key=widget_key
                )
            with c_desc:
                profile.description = st.text_area(
                    "Description",
                    key=desc_widget_key,
                    placeholder=None, # _suggest_description(name),
                    help="Add useful metadata about the column: currency in USD, time in UTC, ext price=unit price x qty, sourced from column x in table y, etc.",
                )
            # Min/Max bounds live exclusively in set_range transformations; the
            # derived constraints summary below reflects them.

            # Derived constraints summary: a read-only rollup of the column's
            # constraint-type transformations (set_range / validate_regex /
            # validate_values). Nothing here is enforced directly — the rules
            # live in the transformation list below.
            constraints_summary = format_constraints(profile.constraints)
            if constraints_summary != "none":
                st.caption(f"**Constraints**: {constraints_summary}")

            st.markdown("**Transformations**")
            if not profile.transformations:
                st.caption("No transformations configured.")

            # Get per-transformation status from the preview (if available)
            preview_stats = current().preview_stats
            tf_applied = preview_stats.transformations_applied if preview_stats else {}
            tf_configured = preview_stats.transformations_configured if preview_stats else {}
            col_applied_types = set(tf_applied.get(name, ()))
            col_configured_types = set(tf_configured.get(name, ()))
            
            # One stylesheet per panel render configures every tf_row_ block below.
            st.markdown(_TRANSFORM_ROW_CSS, unsafe_allow_html=True)
            editing_index = st.session_state.get(f"tf_edit_{name}")
            pending_delete = st.session_state.get(PENDING_DELETE_KEY)
            for i, tf in enumerate(list(profile.transformations)):
                if editing_index == i:
                    # Inline edit form replaces the row while it is being edited.
                    _render_transformation_edit_form(name, i, tf)
                    continue
                # Row layout: the description stretches to fill the row and
                # ellipsizes when narrow (_TRANSFORM_ROW_CSS), while the action
                # buttons keep their natural width on a single right-aligned line.
                desc = describe_transformation(tf)
                # Show row count if this transformation was applied in preview
                if tf.type in col_applied_types:
                    desc += " ✓"
                elif tf.type in col_configured_types:
                    desc += " (0 rows)"
                # Two-step delete: the first click arms an inline confirmation on
                # this row only; the transformation is removed only after the
                # confirmed Delete click. (Ignored while any row is being edited.)
                confirming_delete = (
                    pending_delete == (name, i) and editing_index is None
                )
                with st.container(
                    horizontal=True,
                    vertical_alignment="center",
                    key=f"tf_row_{name}_{i}",
                ):
                    st.markdown(f"{i + 1}. {desc}", width="stretch")
                    st.button(
                        ":material/edit:",
                        key=f"tf_edit_btn_{name}_{i}",
                        on_click=_start_edit_callback,
                        args=(name, i),
                        help="Edit this transformation",
                    )
                    # While a row is being edited the list must not reposition or
                    # shrink, so reorder/delete are disabled across all rows.
                    st.button(
                        ":material/arrow_upward:",
                        key=f"tf_up_{name}_{i}",
                        on_click=_move_transformation_callback,
                        args=(name, i, -1),
                        disabled=i == 0 or editing_index is not None,
                        help="Move this transformation up",
                    )
                    st.button(
                        ":material/arrow_downward:",
                        key=f"tf_down_{name}_{i}",
                        on_click=_move_transformation_callback,
                        args=(name, i, 1),
                        disabled=i == len(profile.transformations) - 1 or editing_index is not None,
                        help="Move this transformation down",
                    )
                    if confirming_delete:
                        st.caption("Delete this transformation?")
                        st.button(
                            "Delete",
                            key=f"tf_del_yes_{name}_{i}",
                            on_click=_confirm_delete_callback,
                            args=(name, i),
                            type="primary",
                            help="Remove this transformation from the column",
                        )
                        st.button(
                            "Cancel",
                            key=f"tf_del_no_{name}_{i}",
                            on_click=_cancel_delete_callback,
                            help="Keep this transformation",
                        )
                    else:
                        st.button(
                            ":material/delete:",
                            key=f"tf_del_{name}_{i}",
                            on_click=_request_delete_callback,
                            args=(name, i),
                            disabled=editing_index is not None,
                            help="Delete this transformation",
                        )

            add_type = st.selectbox(
                "Action",
                options=_ACTION_OPTIONS,
                index=None,
                placeholder="Choose an action…",
                key=f"add_type_{name}",
                format_func=format_action_option,
            )
            if add_type:
                # Data-driven prefill (validate_values allowed list,
                # convert_type target), then the action's parameter widgets
                # with their add-form captions, then the live previews.
                apply_initial_seed(add_type, "add_p_", f"_{name}", name, profile)
                render_params(add_type, "add_p_", f"_{name}", col=name, captions=True)
                add_preview(add_type, "add_p_", f"_{name}", name, profile)

            needs_bound = add_type is not None and not ready_to_save(
                add_type, read_params(add_type, "add_p_", f"_{name}")
            )
            st.button(
                "Add transformation",
                key=f"add_btn_{name}",
                on_click=_append_transformation_callback,
                args=(name,),
                type="primary",
                disabled=needs_bound,
                help=(
                    "Enter a minimum and/or maximum first" if needs_bound else None
                ),
            )


def render_bulk_apply_panel(dictionary: DataDictionary) -> None:
    """Render the bulk-apply panel for copying a transformation to multiple columns.

    Provides three selection modes:
    - by data type (integer, float, string, ...)
    - by name regex pattern
    - multi-select (checkboxes for each column)
    """
    with st.expander("Bulk-apply transformation", expanded=False, key="bulk_apply_accordion"):
        st.caption(
            "Use this when many columns need the same change — especially columns that share a "
            "data type or a naming pattern (e.g., trim + Title Case across every text column). "
            "Apply the broad strokes here first, then look through the column list below and "
            "fine-tune any column that needs individual attention."
        )

        # bulk_mode is initialized here instead of via the widget's `default`
        # parameter: the post-apply reset assigns this key via the Session
        # State API, and a widget that also declares a default would trigger
        # Streamlit's "created with a default value but also had its value set
        # via the Session State API" warning on every such rerun.
        if "bulk_mode" not in st.session_state:
            st.session_state["bulk_mode"] = "by_type"
        mode = st.segmented_control(
            "Select columns by",
            options=["by_type", "by_pattern", "multi_select"],
            format_func=lambda m: {
                "by_type": "Data type",
                "by_pattern": "Name pattern (regex)",
                "multi_select": "Multi-select",
            }[m],
            key="bulk_mode",
        ) or "by_type"

        if mode == "by_type":
            type_options = sorted(
                {p.data_type for p in dictionary.profiles.values() if p.data_type}
            )
            if type_options:
                st.selectbox(
                    "Data type",
                    options=type_options,
                    key="bulk_type",
                )
            else:
                st.info("No data types detected yet.")
                return
        elif mode == "by_pattern":
            st.text_input(
                "Regex pattern (matched against column name)",
                key="bulk_pattern",
                value="",
                placeholder="e.g. Name|Date",
            )
        elif mode == "multi_select":
            col_names = sorted(dictionary.profiles.keys())
            st.multiselect(
                "Columns",
                options=col_names,
                key="bulk_columns",
            )

        # Live match preview: show what "Apply to selected columns" will hit
        matched: list[str] = []
        if mode == "by_type":
            selected_type = str(st.session_state.get("bulk_type", "") or "")
            if selected_type:
                matched = select_columns_by_type(dictionary, selected_type)
        elif mode == "by_pattern":
            pattern = str(st.session_state.get("bulk_pattern", "") or "")
            if pattern:
                matched = select_columns_by_pattern(dictionary, pattern)
        else:
            matched = list(st.session_state.get("bulk_columns", []))
        if matched:
            preview_names = ", ".join(matched[:5]) + ("…" if len(matched) > 5 else "")
            st.caption(f"Matches {len(matched)} column(s): {preview_names}")
        else:
            st.caption("Matches 0 column(s)")

        # Transformation builder
        action = st.selectbox(
            "Transformation",
            options=_ACTION_OPTIONS,
            index=None,
            placeholder="Choose an action…",
            key="bulk_action",
            format_func=format_action_option,
        )

        if action:
            row = ACTION_FORMS[action]
            if row.params:
                render_params(action, "bulk_p_")
            elif row.blurb:
                st.caption(row.blurb)

        needs_bound = action is not None and not ready_to_save(
            action, read_params(action, "bulk_p_")
        )
        st.button(
            "Apply to selected columns",
            key="bulk_apply_btn",
            on_click=_bulk_apply_callback,
            type="primary",
            disabled=needs_bound,
            help="Enter a minimum and/or maximum first" if needs_bound else None,
        )
