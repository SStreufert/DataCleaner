"""DataCleaner UI - Streamlit interface."""

# Import from the leaf modules, never from the streamlit_app entry script:
# Streamlit executes streamlit_app.py as __main__, and an init -> entry-script
# import edge would re-execute the script as a module inside its own run.
from datacleaner.ui.app import StreamlitUI
from datacleaner.ui.dictionary_views import profile_rows
from datacleaner.ui.upload import UserUpload

__all__ = ["StreamlitUI", "UserUpload", "profile_rows"]
