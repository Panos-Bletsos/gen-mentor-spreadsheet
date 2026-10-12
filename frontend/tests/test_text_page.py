"""F5: Text lesson pages must not offer a Regenerate button (it would give Text participants extra content)."""
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "pages" / "knowledge_document.py"


def test_no_regenerate_button():
    assert "Regenerate" not in PAGE.read_text()
