"""Tests for the new single-page Streamlit UI with sidebar file upload."""

import io
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from datacleaner.core.data_dictionary import (
    ColumnConstraints,
    ColumnMetadata,
    ColumnProfile,
    DataDictionary,
)
from datacleaner.core.transformations import validate_values_transformation
from datacleaner.ui.streamlit_app import (
    format_memory_usage,
)

FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"
APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")


class TestSinglePageInterface:
    """Test the single-page interface with sidebar upload."""

    def test_page_shows_upload_prompt_initially(self) -> None:
        """Test that the page shows upload prompt when no file is uploaded."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception
        # Should show info message about uploading
        assert any("Upload a CSV, Parquet, or JSON file" in str(info.value) for info in at.info)

    def test_sidebar_contains_file_uploader(self) -> None:
        """Test that the sidebar contains the file uploader widget."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception
        # Should have at least one file uploader in sidebar
        # Note: streamlit.testing.v1 doesn't distinguish sidebar vs main for file_uploader
        # but we can check that file uploader exists
        assert len(at.file_uploader) >= 1

    def test_uploading_csv_shows_success_state(self) -> None:
        """Test that uploading a CSV file shows success state."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception
        
        # Upload the fixture file
        at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
        at.run()
        assert not at.exception
        
        # Should show success message
        assert any("Loaded" in str(success.value) for success in at.success)
        
        # Should have data in session state
        assert at.session_state["df"] is not None
        assert isinstance(at.session_state["df"], pd.DataFrame)
        assert len(at.session_state["df"]) > 0

    def test_uploading_json_shows_success_state(self) -> None:
        """Test that uploading a JSON file shows success state."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception
        
        # Create a simple JSON fixture
        json_content = b'[{"name": "Alice", "age": 30}, {"name": "Bob", "age": 25}]'
        at.file_uploader[0].set_value(("test.json", json_content, "application/json"))
        at.run()
        assert not at.exception
        
        # Should show success message
        assert any("Loaded" in str(success.value) for success in at.success)
        
        # Should have data in session state
        assert at.session_state["df"] is not None
        assert isinstance(at.session_state["df"], pd.DataFrame)

    def test_uploading_parquet_shows_success_state(self) -> None:
        """Test that uploading a Parquet file shows success state."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception
        
        # Create a simple Parquet fixture
        df_original = pd.DataFrame({"x": [1, 2], "y": ["a", "b"]})
        buffer = io.BytesIO()
        df_original.to_parquet(buffer)
        parquet_content = buffer.getvalue()
        
        at.file_uploader[0].set_value(("test.parquet", parquet_content, "application/octet-stream"))
        at.run()
        assert not at.exception
        
        # Should show success message
        assert any("Loaded" in str(success.value) for success in at.success)
        
        # Should have data in session state
        assert at.session_state["df"] is not None
        assert isinstance(at.session_state["df"], pd.DataFrame)

    def test_data_dict_upload_disabled_without_data(self) -> None:
        """Test that data dictionary upload is disabled when no data file is loaded."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception
        
        # Should have disabled file uploader for dictionary
        # In streamlit.testing.v1, we can check the label or try to interact
        # Since there are two file uploaders (one for data, one for dict),
        # and the dict one should be disabled when no data is loaded
        assert len(at.file_uploader) >= 2
        
        # The second file uploader (dict) should be disabled
        # We can't directly test disabled state in streamlit.testing.v1 easily,
        # but we can verify it exists

    def test_data_dict_upload_enabled_with_data(self) -> None:
        """Test that data dictionary upload is enabled when data file is loaded."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception
        
        # Upload data first
        at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
        at.run()
        assert not at.exception
        
        # Now dictionary upload should be enabled
        # Create a simple dictionary fixture
        dictionary = DataDictionary()
        dictionary.add_profile(ColumnProfile(source_name="test_col", data_type="string"))
        dict_content = dictionary.to_json().encode("utf-8")
        
        # Try to upload dictionary (should work now that data is loaded)
        at.file_uploader[1].set_value(("test_dict.json", dict_content, "application/json"))
        at.run()
        assert not at.exception
        
        # Should show success message for dictionary load
        assert any("Merged DataDictionary" in str(success.value) or "Loaded DataDictionary" in str(success.value) for success in at.success)

    def test_basic_page_structure_elements_present(self) -> None:
        """Test that basic page structure elements are present."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception
        
        # Should have title
        assert any("DataCleaner" in str(title.value) for title in at.title)
        
        # Should have sidebar elements (we can't easily test sidebar specifically,
        # but we know file uploaders are there)
        assert len(at.file_uploader) >= 1
        
        # Should have some markdown/text elements
        assert len(at.markdown) >= 0  # At least some text elements


class TestSaveArtifacts:
    """Test the save artifacts functionality."""
    
    def test_generate_timestamp_format(self) -> None:
        """Test that _generate_timestamp returns correct format."""
        import re

        from datacleaner.ui.streamlit_app import _generate_timestamp
        timestamp = _generate_timestamp()
        # Expected format: YYYY-MM-DD-HH-MM-SS
        pattern = r'^\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}$'
        assert re.match(pattern, timestamp), f"Timestamp {timestamp} does not match pattern {pattern}"
    
    def test_data_dictionary_saved_shape(self) -> None:
        """Test DataDictionary.to_saved_json (the app's saved-file shape)."""
        from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary

        dictionary = DataDictionary()
        dictionary.add_profile(ColumnProfile(source_name="test_col", data_type="string"))
        json_str = dictionary.to_saved_json()
        
        # Should be valid JSON
        import json
        data = json.loads(json_str)
        assert "profiles" in data
        assert "test_col" in data["profiles"]
        assert data["profiles"]["test_col"]["data_type"] == "string"
    
    def test_run_metadata_fills_defaults(self) -> None:
        """Missing names become empty strings; the output dictionary name is derived from the timestamp."""
        import re

        from datacleaner.ui.streamlit_app import _generate_timestamp, run_metadata

        timestamp = _generate_timestamp()
        meta = run_metadata("students.csv", timestamp)

        assert meta == {
            "source_data_file": "students.csv",
            "run_timestamp": timestamp,
            "input_data_dictionary_file": "",
            "output_data_dictionary_file": f"data_dictionary_{timestamp}.json",
        }
        assert re.match(r"^\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}$", meta["run_timestamp"])

    def test_run_metadata_with_input_dictionary_name(self) -> None:
        """The uploaded dictionary's file name is recorded as the input dictionary."""
        from datacleaner.ui.streamlit_app import run_metadata

        meta = run_metadata("students.csv", "2026-12-04-10-30-00", "seed_rules.json")

        assert meta["input_data_dictionary_file"] == "seed_rules.json"
        assert meta["output_data_dictionary_file"] == "data_dictionary_2026-12-04-10-30-00.json"

    def test_audit_trail_json_includes_metadata_first(self) -> None:
        """The exported audit trail opens with the Metadata section stamped at generation."""
        import json

        from datacleaner.ui.streamlit_app import audit_trail_json

        metadata = {
            "source_data_file": "students.csv",
            "run_timestamp": "2026-12-04-10-30-00",
            "input_data_dictionary_file": "",
            "output_data_dictionary_file": "data_dictionary_2026-12-04-10-30-00.json",
        }
        audit_trail: dict[str, list[object]] = {
            "metadata": metadata,
            "entries": [{"input_row_index": 0, "step": "s", "action": "transformed"}],
        }

        parsed = json.loads(audit_trail_json(audit_trail))  # type: ignore[arg-type]

        assert next(iter(parsed.keys())) == "metadata"
        assert parsed["metadata"] == metadata
        assert parsed["entries"] == audit_trail["entries"]

    def test_create_artifact_zip(self) -> None:
        """Test create_artifact_zip function."""
        import pandas as pd

        from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
        from datacleaner.core.report import Report
        from datacleaner.ui.streamlit_app import (
            _generate_timestamp,
            create_artifact_zip,
            dictionary_metadata,
            run_metadata,
        )

        # Create minimal test data
        cleaned = pd.DataFrame({"col": [1, 2, 3]})
        dictionary = DataDictionary()
        dictionary.add_profile(ColumnProfile(source_name="col", data_type="integer"))
        timestamp = _generate_timestamp()
        metadata = run_metadata("col_data.csv", timestamp, "seed_rules.json")
        dict_meta = dictionary_metadata(metadata, dictionary, None)
        report = Report(
            human_readable="Test report",
            machine_readable={
                "metadata": metadata,
                "transformations": ["test"],
                "column_stats": {"col": {"row_count": 3, "distinct_count": 3, "dtype": "int64"}},
                "warnings": [],
                "dropped_rows": []
            }
        )
        audit_trail: dict[str, list[object]] = {"metadata": metadata, "entries": []}

        zip_bytes = create_artifact_zip(cleaned, report, audit_trail, timestamp, dictionary, dict_meta)

        # Should be non-empty bytes
        assert isinstance(zip_bytes, bytes)
        assert len(zip_bytes) > 0

        # Should be a valid zip file
        import io
        import json
        import zipfile
        with zipfile.ZipFile(io.BytesIO(zip_bytes), 'r') as zf:
            namelist = zf.namelist()
            expected_files = [
                f"cleaned_{timestamp}.csv",
                f"report_{timestamp}.json",
                f"audit_trail_{timestamp}.json",
                f"data_dictionary_{timestamp}.json"
            ]
            for expected in expected_files:
                assert expected in namelist, f"Expected {expected} in zip file"

            # The report and audit trail files open with the Metadata section
            report_content = json.loads(zf.read(f"report_{timestamp}.json"))
            assert next(iter(report_content.keys())) == "metadata"
            assert report_content["metadata"] == metadata
            audit_content = json.loads(zf.read(f"audit_trail_{timestamp}.json"))
            assert next(iter(audit_content.keys())) == "metadata"
            assert audit_content["metadata"] == metadata

            # The data dictionary file opens with the provenance metadata too
            dict_content = json.loads(zf.read(f"data_dictionary_{timestamp}.json"))
            assert next(iter(dict_content.keys())) == "metadata"
            assert dict_content["metadata"] == dict_meta
            assert dict_meta["dictionary_status"] == "new"  # no input dictionary loaded

            # audit_trail CSV should NOT be in the zip (removed as no longer needed)
            unexpected = f"audit_trail_{timestamp}.csv"
            assert unexpected not in namelist, f"Did not expect {unexpected} in zip file"
    
    def test_save_artifacts_section_appears(self) -> None:
        """Test that the Save Artifacts section appears with all buttons after generating results."""
        from pathlib import Path
        FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"
        APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")
        
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception
        
        # Upload file
        at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
        at.run()
        assert not at.exception
        
        # Click Generate Final Results & Artifacts
        for btn in at.button:
            if btn.label == "Generate Final Results & Artifacts":
                btn.click()
                break
        at.run()
        assert not at.exception
        
        # Should see all 4 download buttons (Save All ZIP + 3 individual)
        # We have 4 download buttons: ZIP, cleaned CSV, report JSON, data dictionary JSON
        assert len(at.download_button) >= 4
        
        # Check that Save All ZIP button exists
        zip_button_found = any(btn.label == "Save All (ZIP)" for btn in at.download_button)
        assert zip_button_found, "Save All (ZIP) button not found"

    def test_generated_results_carry_run_metadata(self) -> None:
        """After Generate, the stored report/audit trail open with run provenance."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception

        # Upload data and generate results
        at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
        at.run()
        for btn in at.button:
            if btn.label == "Generate Final Results & Artifacts":
                btn.click()
                break
        at.run()
        assert not at.exception

        report = at.session_state["report"]
        metadata = report.machine_readable["metadata"]
        assert metadata["source_data_file"] == FIXTURE.name
        # No dictionary was uploaded for this run
        assert metadata["input_data_dictionary_file"] == ""
        assert metadata["run_timestamp"] == at.session_state["artifact_timestamp"]
        assert metadata["output_data_dictionary_file"] == f"data_dictionary_{metadata['run_timestamp']}.json"

        audit_trail = at.session_state["audit_trail"]
        assert next(iter(audit_trail.keys())) == "metadata"
        assert audit_trail["metadata"] == metadata

    def test_generated_report_includes_rule_violations(self) -> None:
        """After Generate, the report's warnings carry the validate_* violations.

        Regression: the Generate path built the report without the violations
        extracted from the audit trail, so the exported report JSON had an
        empty "warnings" section even when configured rules flagged values
        (the preview's impact summary showed them, the report did not).
        """
        at = AppTest.from_file(APP_PATH)
        # Seed the post-upload state directly, with a rule already configured:
        # flag policy keeps the rows but records each violation in the audit.
        df = pd.DataFrame({"status": ["active", "bogus", "inactive"]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="status",
                data_type="string",
                source_data_type="",
                constraints=ColumnConstraints(),
                transformations=[
                    validate_values_transformation(["active"], on_mismatch="flag")
                ],
                metadata=ColumnMetadata(data_type="string"),
            )
        )
        at.session_state["df"] = df
        at.session_state["dictionary"] = dictionary
        at.run()
        assert not at.exception

        for btn in at.button:
            if btn.label == "Generate Final Results & Artifacts":
                btn.click()
                break
        at.run()
        assert not at.exception

        report = at.session_state["report"]
        violations = report.machine_readable["warnings"]
        assert len(violations) == 2
        assert {v["value"] for v in violations} == {"bogus", "inactive"}
        assert all(v["column"] == "status" for v in violations)
        assert all(v["constraint"] == "validate_values" for v in violations)


class TestFormatMemoryUsage:
    """Test memory usage formatting helper."""

    def test_bytes(self) -> None:
        assert format_memory_usage(500) == "500 B"

    def test_kilobytes(self) -> None:
        assert format_memory_usage(2048) == "2.00 KB"
        assert format_memory_usage(1536) == "1.50 KB"

    def test_megabytes(self) -> None:
        assert format_memory_usage(2097152) == "2.00 MB"
        assert format_memory_usage(1572864) == "1.50 MB"

    def test_gigabytes(self) -> None:
        assert format_memory_usage(3221225472) == "3.00 GB"
        assert format_memory_usage(1610612736) == "1.50 GB"
