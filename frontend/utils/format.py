import ast
import re

_CODE_RE = re.compile(r"(```[\s\S]*?```|`[^`\n]*`)")


_LEAD_RE = re.compile(r"^(\s*)(>|[#+*-](?=\s|$)|\d+(?=[.)](?:\s|$)))")


def _lead(m):
    # "1. x" -> "1\. x" (a backslash before a digit is not an escape); others get a backslash in front
    if m.group(2)[0].isdigit():
        return m.group(1) + m.group(2) + "\\"
    return m.group(1) + "\\" + m.group(2)


def md_text(s):
    """Escape `$` so Streamlit shows it as text, not LaTeX math. Code spans stay as they are.

    One-line text (options, goals, titles) also gets leading markdown escaped, so ">100" is not a
    quote (B-P902b-3). Multi-line text (documents, chat) keeps its real quotes and headings.
    """
    if s is None:
        return ""
    parts = _CODE_RE.split(str(s))
    out = "".join(p if i % 2 else re.sub(r"(?<!\\)\$", r"\\$", p) for i, p in enumerate(parts))
    return out if "\n" in out else _LEAD_RE.sub(_lead, out, count=1)


TEXT_WORD_BUDGET = 600  # plan 13: 10 min = 5 quiz + 1 margin + 4 reading x 150 wpm (English first language)
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def count_words(text) -> int:
    """Plan 13: tokens between spaces that hold a letter or digit. `=SUM(A1:A5)` is 1; `|`, `---`, `#` are 0.
    Same rule as backend agents/search_enhanced_knowledge_drafter.count_words (keep both the same)."""
    return sum(1 for t in str(text or "").split() if re.search(r"[A-Za-z0-9]", t))


def document_stats(document) -> dict:
    """words, n_points (### headings), n_tables (markdown separator rows), word_budget."""
    lines = str(document or "").splitlines()
    return {
        "words": count_words(document),
        "n_points": sum(1 for l in lines if l.startswith("### ")),
        "n_tables": sum(1 for l in lines if _TABLE_SEP_RE.match(l)),
        "word_budget": TEXT_WORD_BUDGET,
    }


def convert_knowledge_perspectives_to_markdown(data):
    markdown_text = ""
    for category, items in data.items():
        markdown_text += f"- **{category.capitalize()}**\n"
        for item in items:
            markdown_text += f"  - {item}\n"
    return markdown_text


def prepare_markdown_document(document_structure, knowledge_points, knowledge_drafts):
    if isinstance(knowledge_points, str):
        knowledge_points = ast.literal_eval(knowledge_points)
    if isinstance(knowledge_drafts, str):
        knowledge_drafts = ast.literal_eval(knowledge_drafts)
    if isinstance(document_structure, str):
        document_structure = ast.literal_eval(document_structure)
    print("!!!doucment_stru:",document_structure)
    part_titles = {
        'foundational': "## Foundational Concepts",
        'practical': "## Practical Applications",
        'strategic': "## Strategic Insights"
    }

    learning_document = f"# {document_structure['title']}"
    learning_document += f"\n\n{document_structure['overview']}"

    for k_type, part_title in part_titles.items():
        learning_document += f"\n\n{part_title}\n"
        for k_id, knowledge_point in enumerate(knowledge_points):
            if knowledge_point['type'] != k_type:
                continue
            knowledge_draft = knowledge_drafts[k_id]
            learning_document += f"\n\n### {knowledge_draft['title']}\n"
            learning_document += f"\n\n{knowledge_draft['content']}\n"
    learning_document += f"\n\n## Summary\n\n{document_structure['summary']}"
    return learning_document
