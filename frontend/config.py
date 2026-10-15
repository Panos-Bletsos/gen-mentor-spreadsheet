import os

backend_endpoint = os.environ.get("BACKEND_URL", "http://127.0.0.1:5000/")
use_mock_data = False
use_search = False
interactive_exercises: bool = True

# Participant ID (D-02): odd -> group A, even -> group B. Set PARTICIPANT_ID when starting the frontend.
participant_id: int = int(os.environ.get("PARTICIPANT_ID", "1"))
