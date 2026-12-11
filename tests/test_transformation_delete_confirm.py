"""UI tests for the two-step delete confirmation on transformation rows.

The delete button must not remove anything on its first click: it arms an
inline confirmation (prompt + Delete/Cancel) on that row only. Uses the
AppTest harness (prior art in test_transformation_edit_ui.py).
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from datacleaner.core.data_dictionary import ColumnMetadata, ColumnProfile
from datacleaner.core.transformations import (
    set_range_transformation,
    validate_values_transformation,
)
from datacleaner.ui.transforms_ui import PENDING_DELETE_KEY

FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"
APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")


def _load(at: AppTest) -> None:
    at.run()
    assert not at.exception
    at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
    at.run()
    assert not at.exception


def _seed_two_transformations(at: AppTest) -> None:
    """Give the Status column two transformations so row indices matter."""
    profile = at.session_state["dictionary"].profiles["Status"]
    profile.transformations.append(
        validate_values_transformation(allowed=["active", "graduated"], on_mismatch="flag")
    )
    profile.transformations.append(set_range_transformation(minimum=1, maximum=9))
    at.run()
    assert not at.exception


class TestArmingTheConfirmation:
    def _loaded(self) -> AppTest:
        at = AppTest.from_file(APP_PATH)
        _load(at)
        _seed_two_transformations(at)
        return at

    def test_first_click_arms_confirmation_without_deleting(self) -> None:
        at = self._loaded()
        at.button(key="tf_del_Status_0").click()
        at.run()
        assert not at.exception
        # Nothing was removed...
        tfs = at.session_state["dictionary"].profiles["Status"].transformations
        assert len(tfs) == 2
        # ...the row swapped its delete icon for the inline confirmation...
        assert at.button(key="tf_del_yes_Status_0")
        assert at.button(key="tf_del_no_Status_0")
        with pytest.raises(KeyError):
            at.button(key="tf_del_Status_0")
        # ...and the confirmation prompt is shown.
        assert any("Delete this transformation?" in c.value for c in at.caption)

    def test_confirmation_appears_only_on_the_armed_row(self) -> None:
        at = self._loaded()
        at.button(key="tf_del_Status_0").click()
        at.run()
        assert at.button(key="tf_del_yes_Status_0")
        with pytest.raises(KeyError):
            at.button(key="tf_del_yes_Status_1")

    def test_arming_another_row_moves_the_confirmation(self) -> None:
        at = self._loaded()
        at.button(key="tf_del_Status_0").click()
        at.run()
        at.button(key="tf_del_Status_1").click()
        at.run()
        assert not at.exception
        assert at.button(key="tf_del_yes_Status_1")
        with pytest.raises(KeyError):
            at.button(key="tf_del_yes_Status_0")
        # The other row is back to its plain delete button.
        assert at.button(key="tf_del_Status_0")


class TestCancel:
    def _armed(self) -> AppTest:
        at = AppTest.from_file(APP_PATH)
        _load(at)
        _seed_two_transformations(at)
        at.button(key="tf_del_Status_0").click()
        at.run()
        assert not at.exception
        return at

    def test_cancel_keeps_transformation_and_dismisses_confirmation(self) -> None:
        at = self._armed()
        at.button(key="tf_del_no_Status_0").click()
        at.run()
        assert not at.exception
        tfs = at.session_state["dictionary"].profiles["Status"].transformations
        assert len(tfs) == 2
        assert PENDING_DELETE_KEY not in at.session_state
        with pytest.raises(KeyError):
            at.button(key="tf_del_yes_Status_0")
        assert at.button(key="tf_del_Status_0")

    def test_cancelled_row_can_be_rearmed_and_confirmed(self) -> None:
        at = self._armed()
        at.button(key="tf_del_no_Status_0").click()
        at.run()
        at.button(key="tf_del_Status_0").click()
        at.run()
        at.button(key="tf_del_yes_Status_0").click()
        at.run()
        assert not at.exception
        tfs = at.session_state["dictionary"].profiles["Status"].transformations
        assert len(tfs) == 1


class TestConfirm:
    def _armed(self) -> AppTest:
        at = AppTest.from_file(APP_PATH)
        _load(at)
        _seed_two_transformations(at)
        at.button(key="tf_del_Status_0").click()
        at.run()
        assert not at.exception
        return at

    def test_confirm_removes_only_the_targeted_transformation(self) -> None:
        at = self._armed()
        at.button(key="tf_del_yes_Status_0").click()
        at.run()
        assert not at.exception
        tfs = at.session_state["dictionary"].profiles["Status"].transformations
        assert len(tfs) == 1
        assert tfs[0].type == "set_range"
        assert PENDING_DELETE_KEY not in at.session_state
        # The row is back to its plain delete button.
        assert at.button(key="tf_del_Status_0")

    def test_confirm_on_second_row(self) -> None:
        at = self._armed()
        at.button(key="tf_del_Status_1").click()
        at.run()
        at.button(key="tf_del_yes_Status_1").click()
        at.run()
        assert not at.exception
        tfs = at.session_state["dictionary"].profiles["Status"].transformations
        assert len(tfs) == 1
        assert tfs[0].type == "validate_values"


class TestPendingConfirmationIsCleared:
    def _armed(self) -> AppTest:
        at = AppTest.from_file(APP_PATH)
        _load(at)
        _seed_two_transformations(at)
        at.button(key="tf_del_Status_1").click()
        at.run()
        assert not at.exception
        return at

    def test_reordering_dismisses_the_confirmation(self) -> None:
        at = self._armed()
        at.button(key="tf_up_Status_1").click()
        at.run()
        assert not at.exception
        assert PENDING_DELETE_KEY not in at.session_state
        with pytest.raises(KeyError):
            at.button(key="tf_del_yes_Status_1")
        tfs = at.session_state["dictionary"].profiles["Status"].transformations
        assert len(tfs) == 2

    def test_starting_an_edit_dismisses_the_confirmation(self) -> None:
        at = self._armed()
        at.button(key="tf_edit_btn_Status_1").click()
        at.run()
        assert not at.exception
        assert PENDING_DELETE_KEY not in at.session_state
        with pytest.raises(KeyError):
            at.button(key="tf_del_yes_Status_1")

    def test_while_editing_delete_is_disabled_and_confirm_ignored(self) -> None:
        """Edit mode keeps the pre-existing behaviour: no deletes at all."""
        at = self._armed()
        at.button(key="tf_edit_btn_Status_1").click()
        at.run()
        assert at.button(key="tf_del_Status_0").disabled
        with pytest.raises(KeyError):
            at.button(key="tf_del_yes_Status_0")


class TestRemoveTransformationHelper:
    """The model-level removal keeps its out-of-range no-op contract."""

    @staticmethod
    def _profile() -> ColumnProfile:
        return ColumnProfile(
            source_name="Status",
            data_type="string",
            source_data_type="object",
            transformations=[
                validate_values_transformation(allowed=["a"], on_mismatch="flag"),
                set_range_transformation(minimum=1),
            ],
            metadata=ColumnMetadata(data_type="string"),
        )

    def test_remove_first_of_two_keeps_the_rest(self) -> None:
        from datacleaner.ui.transforms import remove_transformation

        profile = self._profile()
        remove_transformation(profile, 0)
        assert len(profile.transformations) == 1
        assert profile.transformations[0].type == "set_range"

    def test_out_of_range_index_is_a_no_op(self) -> None:
        from datacleaner.ui.transforms import remove_transformation

        profile = self._profile()
        remove_transformation(profile, 5)
        remove_transformation(profile, -1)
        assert len(profile.transformations) == 2
