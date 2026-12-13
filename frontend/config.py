import os
from pathlib import Path

backend_endpoint = os.environ.get("BACKEND_URL", "http://127.0.0.1:5000/")
use_mock_data = False
use_search = False
interactive_exercises: bool = True

# Participant ID: odd -> group A, even -> group B. Set PARTICIPANT_ID when starting the frontend.
participant_id: int = int(os.environ.get("PARTICIPANT_ID", "1"))

# Interactive answer review: "1" skips the LLM and always plays the plain fallback script (browser checks).
review_force_fallback: bool = os.environ.get("REVIEW_FORCE_FALLBACK") == "1"

# Folder for data_store.json, events.jsonl and the final test snapshot. USER_DATA_DIR moves it;
# unset or empty keeps frontend/user_data as before. A relative value is taken from the current folder.
_user_data_env = os.environ.get("USER_DATA_DIR", "")
user_data_dir: Path = (Path(_user_data_env).expanduser().resolve() if _user_data_env
                       else Path(__file__).resolve().parent / "user_data")
