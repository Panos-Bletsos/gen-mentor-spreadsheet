"""Static check: the final test page has no tutor, no chatbot and no answer review.

Reads the import lines of pages/final_test.py (and utils/final_test.py, which it uses) and
fails if any imported module or name points at chat, tutor or review code.
"""

import ast
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[1]
FILES = [FRONTEND / "pages" / "final_test.py", FRONTEND / "utils" / "final_test.py"]
BANNED_WORDS = ("chat", "tutor", "review")


def _imports(path: Path) -> list[str]:
    """Every imported module path and imported name, e.g. 'utils.request_api', 'chat_with_tutor'."""
    names = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
            names += [a.name for a in node.names]
    return names


@pytest.mark.parametrize("path", FILES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_final_test_imports_no_chat_tutor_or_review(path):
    if not path.exists():
        pytest.skip(f"{path.name} not written yet")
    bad = [n for n in _imports(path) if any(w in n.lower() for w in BANNED_WORDS)]
    assert not bad, f"{path} imports chat/tutor/review code: {bad}"


def test_banned_check_catches_tutor_imports(tmp_path):
    f = tmp_path / "page.py"
    f.write_text("from utils.request_api import chat_with_tutor_exercise\n"
                 "from components.chatbot import render_chatbot\n"
                 "import utils.review_page\n", encoding="utf-8")
    bad = [n for n in _imports(f) if any(w in n.lower() for w in BANNED_WORDS)]
    assert len(bad) == 4
