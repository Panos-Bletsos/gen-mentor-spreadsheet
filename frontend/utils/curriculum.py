"""Fixed L1-L10 curriculum, groups and conditions (D-02, D-03, D-13). No Streamlit import."""

from __future__ import annotations

import json
from pathlib import Path

CURRICULUM_PATH = Path(__file__).resolve().parents[1] / "assets" / "curriculum.json"
CURRICULUM_GOAL_NAME = "Spreadsheet formulas L1-L10"


def load_curriculum(path: Path = CURRICULUM_PATH) -> list[dict]:
    lessons = json.loads(Path(path).read_text(encoding="utf-8"))
    if [l.get("id") for l in lessons] != [f"L{n}" for n in range(1, 11)]:
        raise ValueError(f"{path}: need lessons L1..L10 in order")
    for l in lessons:
        if not l.get("topic") or not l.get("scope_note"):
            raise ValueError(f"{path}: {l['id']} needs topic and scope_note")
    return lessons


def group_for(participant_id: int) -> str:
    return "A" if participant_id % 2 == 1 else "B"


def condition_for(lesson_number: int, group: str) -> str:
    odd = lesson_number % 2 == 1
    return "Doing" if odd == (group == "A") else "Text"


def is_unlocked(lesson_number: int, done: dict) -> bool:
    return lesson_number == 1 or bool(done.get(f"L{lesson_number - 1}", False))


def curriculum_goal(curriculum: list[dict]) -> dict:
    """Stub GenMentor goal so the Text pages and chatbot run without onboarding."""
    return {
        "id": 0,
        "learning_goal": CURRICULUM_GOAL_NAME,
        "skill_gaps": [],
        "learner_profile": {
            "learner_information": "Near-novice: uses spreadsheets but rarely writes formulas.",
            "cognitive_status": {"overall_progress": 0, "mastered_skills": [], "in_progress_skills": []},
            "behavioral_patterns": {"additional_notes": ""},
        },
        "learning_path": [
            {
                "id": l["id"],
                "title": l["topic"],
                "abstract": l["scope_note"],
                "associated_skills": [s.strip() for s in l["topic"].split(",")],
                "if_learned": False,
            }
            for l in curriculum
        ],
        "is_completed": False,
        "is_deleted": False,
    }
