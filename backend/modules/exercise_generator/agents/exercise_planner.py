from __future__ import annotations

import json
import logging
import math
import re
import time
from typing import Any, Optional

import numpy as np  # dependency of formulas
from base import BaseStructuredAgent, BaseAgent
from modules.data_generator.agents.data_generator import generate_with_tracing
from modules.exercise_generator.prompts.exercise_planner import (
    exercise_planner_system_prompt,
    exercise_planner_task_prompt,
    judge_quality_system_prompt,
    judge_quality_task_prompt,
    opening_message_system_prompt,
    opening_message_task_prompt,
)
from modules.ai_chatbot_tutor.formula_guard import leaks_formula
from modules.exercise_generator.expected import check_sheet_steps, compute_expected, malformed_refs, template_for_sheet, whole_line_refs
from modules.exercise_generator.schemas import (
    ExercisePlan,
    JudgeQualityResult,
)
from utils.llm_output import preprocess_response
from utils.tracing import TraceSession

logger = logging.getLogger(__name__)

MAX_JUDGE_RETRIES = 2


def _build_skill_targets(skill_gaps: list | None, topic: Any) -> str:
    """Format per-skill current→required deltas as a labeled block for the planner prompt.

    Filters to gaps that are actual gaps (is_gap=True) so the planner focuses on
    what still needs teaching. Falls back to all entries if none are flagged as gaps.
    Returns a prose-friendly string; emits "(none provided)" when input is empty.
    """
    if not skill_gaps:
        return "(none provided)"

    # Prefer entries that are actual gaps; fall back to all if none flagged
    gaps = [g for g in skill_gaps if g.get("is_gap", True)]
    if not gaps:
        gaps = skill_gaps

    lines = []
    for g in gaps:
        name = g.get("name", "Unknown skill")
        current = g.get("current_level", "unlearned")
        required = g.get("required_level", "beginner")
        reason = g.get("reason", "")
        line = f"- {name}: currently {current} → needs {required}"
        if reason:
            line += f" ({reason})"
        lines.append(line)
    return "\n".join(lines)


def _topic_to_str(topic: Any) -> str:
    """Convert topic (str or dict/ExerciseTopic) to a descriptive string."""
    if isinstance(topic, str):
        return topic
    if isinstance(topic, dict):
        parts = []
        if topic.get("skill"):
            parts.append(f"Skill: {topic['skill']}")
        if topic.get("domain"):
            parts.append(f"Domain: {topic['domain']}")
        if topic.get("goal"):
            parts.append(f"Goal: {topic['goal']}")
        if topic.get("difficulty_hint"):
            parts.append(f"Suggested difficulty: {topic['difficulty_hint']}")
        return "; ".join(parts) if parts else str(topic)
    return str(topic)


def _format_correction(judge_result: "JudgeQualityResult") -> str:
    """Frame a judge rejection as an explicit correction directive for the generator."""
    lines = ["The previous attempt was REJECTED by the quality judge."]
    if judge_result.reason:
        lines.append(f"Reason: {judge_result.reason}")
    if judge_result.fix_instruction:
        lines.append(f"Required correction — you MUST apply this to the data: {judge_result.fix_instruction}")
    return "\n".join(lines)


def _col_index_to_letter(index: int) -> str:
    """Convert 0-based column index to spreadsheet column letter(s). 0='A', 25='Z', 26='AA', etc."""
    result = ""
    n = index + 1  # 1-based
    while n > 0:
        n, remainder = divmod(n - 1, 26)
        result = chr(ord('A') + remainder) + result
    return result


def _gate_inputs(needed, cells_upper: dict) -> dict:
    """Inputs for a compiled formula: single cells as today, ranges ("F2:H9") as a 2D grid (B-P902b-4)."""
    import schedula  # type: ignore[import]  # dependency of formulas

    inputs = {}
    for addr in needed:
        if addr in cells_upper:
            inputs[addr] = [[cells_upper[addr]]]
            continue
        m = re.match(r'^([A-Z]+)([0-9]+):([A-Z]+)([0-9]+)$', addr)
        if not m:
            continue
        c1, c2 = _col_letter_to_index(m.group(1)), _col_letter_to_index(m.group(3))
        r1, r2 = int(m.group(2)), int(m.group(4))
        # np.array, not a nested list: INDEX over a plain list gives #VALUE! (B-P904-4)
        inputs[addr] = np.array([[cells_upper.get(f"{_col_index_to_letter(c)}{r}", schedula.EMPTY)
                                  for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)], dtype=object)
    return inputs


def _col_letter_to_index(letters: str) -> int:
    """'A' -> 0, 'AA' -> 26."""
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - ord('A') + 1
    return n - 1


def _check_solvability(sheet_plan_dict: dict, sheet_data_dict: dict) -> tuple[bool, str]:
    """
    Check that expected_formula_template gives a valid result (finite number or text, no
    Excel error) for all student rows.

    Returns (passed: bool, error_message: str).
    """
    import formulas  # type: ignore[import]
    from formulas.tokens.operand import XlError  # type: ignore[import]

    template = sheet_plan_dict.get("expected_formula_template", "")
    if not template:
        return (True, "")

    student_fills = sheet_plan_dict.get("student_fills", [])
    if not student_fills:
        return (True, "")

    columns = sheet_plan_dict.get("columns", [])
    cells = sheet_data_dict.get("cells", {})

    # Find max row index in cells (excluding row 1 which is the header)
    max_row = 1
    for key in cells:
        m = re.match(r'^([A-Z]+)([0-9]+)$', key.upper())
        if m:
            row_num = int(m.group(2))
            if row_num > max_row:
                max_row = row_num

    if max_row < 2:
        # No data rows
        return (True, "")

    # Build student_col_letters: set of column letters for student_fills columns
    student_col_letters = set()
    for col_name in student_fills:
        if col_name in columns:
            idx = columns.index(col_name)
            student_col_letters.add(_col_index_to_letter(idx))

    # Prepare cells dict with uppercased keys for fast lookup
    cells_upper = {k.upper(): v for k, v in cells.items()}

    for row in range(2, max_row + 1):
        for clause in template.split(";"):
            clause = clause.strip()
            if not clause:
                continue

            # Split on first '=' to get lhs and rhs
            eq_idx = clause.find("=")
            if eq_idx == -1:
                continue
            lhs = clause[:eq_idx]
            rhs = clause[eq_idx + 1:]

            # Substitute {row} with current row number
            lhs_subst = lhs.replace("{row}", str(row)).strip().upper()
            rhs_subst = rhs.replace("{row}", str(row))

            target_cell = lhs_subst
            formula_str = "=" + rhs_subst

            whole = whole_line_refs(rhs)
            if whole:
                return (False, f"Structural: formula '{formula_str}' uses whole-column range {whole[0]}; use a bounded range over the data rows")

            # Check if target_cell is in a student-fill column
            # Extract the column letter(s) from the target cell address
            m = re.match(r'^([A-Z]+)([0-9]+)$', target_cell)
            if not m:
                continue
            target_col = m.group(1)
            if target_col not in student_col_letters:
                # This clause is for a prefilled column or another sheet — skip
                continue

            # Structural check: find all cell references in the formula
            refs = re.findall(r'\$?([A-Z]+)\$?([0-9]+)', formula_str.upper())
            has_student_fill_ref = False
            for ref_col, ref_row_str in refs:
                ref_addr = ref_col + ref_row_str
                if ref_addr not in cells_upper:
                    # Check if this is another student-fill column
                    if ref_col in student_col_letters:
                        has_student_fill_ref = True
                        # Allowed: it's a student-computed cell from another row/column
                    else:
                        return (False, f"Structural: formula '{formula_str}' references cell '{ref_addr}' which is not in the generated data")

            # Evaluation: if the formula references other student-fill cells, skip evaluation
            if has_student_fill_ref:
                continue

            try:
                parser = formulas.Parser()
                func = parser.ast(formula_str)[1].compile()
                # Only pass the inputs the compiled function actually needs
                needed = set(func.inputs.keys())
                inputs = _gate_inputs(needed, cells_upper)
                result = func(**inputs)
                value = np.asarray(result, dtype=object).ravel()[0]  # SUM etc. give a scalar (B-P904-4)
                if hasattr(value, "item"):  # numpy scalar, e.g. MATCH gives np.int64
                    value = value.item()
            except Exception as e:
                return (False, f"Evaluation: formula '{formula_str}' in cell '{target_cell}' (row {row}) raised exception: {e!r}")

            # Accept text or finite numbers; reject Excel errors (XlError is a str subclass)
            is_text = isinstance(value, str) and not isinstance(value, XlError)
            is_num = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            if not (is_text or is_num):
                return (False, f"Evaluation: formula '{formula_str}' in cell '{target_cell}' (row {row}) returned an error or invalid result: {value!r}")

    return (True, "")


def _reads_sheet(formula: str, sheet_name: str) -> bool:
    """True when the formula references sheet_name (Name! or 'Name'!)."""
    name = sheet_name.lower()
    return f"{name}!" in formula.lower() or f"{name}'!" in formula.lower()


def _build_data_request(plan: ExercisePlan, sheet_plan: dict, prev_sheets_data: list[dict], retry_reason: str = "") -> dict:
    """Build a data_generator payload from the exercise plan + one sheet."""
    all_columns = sheet_plan.get("columns", [])
    prefilled = sheet_plan.get("prefilled", [])
    student_fills = sheet_plan.get("student_fills", [])

    context_parts = [
        f"Generate data for a spreadsheet exercise.",
        f"Scenario: {plan.scenario}",
        f"Sheet: {sheet_plan['name']}",
        f"This data is for teaching {plan.difficulty}-level spreadsheet skills.",
    ]

    # Specify which columns to fill and which to leave empty
    if prefilled:
        context_parts.append(f"Fill these columns with realistic data: {prefilled}")
    if student_fills:
        context_parts.append(f"Leave these columns EMPTY (students will fill them): {student_fills}")

    first_sheet = plan.sheets[0].name if plan.sheets else ""
    # Own steps, plus steps on other sheets that read this one (B-P907-2)
    step_formulas = [st.formula for st in plan.steps if st.formula and (
        (st.sheet or first_sheet) == sheet_plan["name"] or _reads_sheet(st.formula, sheet_plan["name"]))]
    if step_formulas:
        context_parts.append(f"Students will use these formulas; make sure every quoted value appears in the data exactly: {step_formulas}")

    # Tell the generator about off-grid constant cells so it emits them in the A1 cell-map.
    # Without this, the generator never knows that $H$2 should hold a numeric value.
    constants = sheet_plan.get("constants", [])
    if constants:
        const_descriptions = [
            f"{c.get('label_cell', '')}=\"{c.get('label', '')}\" and {c.get('cell', '')}=<realistic numeric value for this scenario>"
            for c in constants
        ]
        context_parts.append(
            f"IMPORTANT: Also populate these OFF-GRID constant cells (referenced by student formulas): {'; '.join(const_descriptions)}. "
            f"Include them in the cells map at their exact addresses."
        )

    if prev_sheets_data:
        prev_summary = [{"name": s["name"], "cells": s.get("cells", {})} for s in prev_sheets_data]
        context_parts.append(f"Related sheets already generated: {json.dumps(prev_summary)}")
        context_parts.append("Ensure referential integrity — where this sheet shares column names with related sheets, use the exact same values from those sheets.")

    return {
        "user_request": " ".join(context_parts),
        "row_count": plan.row_count,
        "columns": all_columns if all_columns else None,
        "constraints": retry_reason,
    }


class ExercisePlanner(BaseStructuredAgent):
    output_schema = ExercisePlan

    def __init__(self, model: Any):
        super().__init__(model=model, system_prompt=exercise_planner_system_prompt)


class QualityJudge(BaseStructuredAgent):
    output_schema = JudgeQualityResult

    def __init__(self, model: Any):
        super().__init__(model=model, system_prompt=judge_quality_system_prompt)


class OpeningMessageGenerator(BaseAgent):
    def __init__(self, model: Any):
        super().__init__(
            model=model,
            system_prompt=opening_message_system_prompt,
            jsonalize_output=False,
        )


def start_exercise_with_llm(
    llm: Any,
    topic: Any,
    learner_profile: Any = "",
    brainstorming_history: list[dict] | None = None,
    extra_context: str = "",
    skill_gaps: list | None = None,
    exercise_id: Optional[str] = None,
    llms: dict | None = None,
) -> dict:
    """Run the 4-step exercise generation chain.

    `llms` may hold per-step LLMs ("data_and_judge", "opening"); missing ones fall back to `llm`.
    Returns dict with keys: exercise_id, exercise_plan, spreadsheet_data, tutor_message.
    """
    data_llm = (llms or {}).get("data_and_judge", llm)
    opening_llm = (llms or {}).get("opening", llm)
    chain_start = time.time()
    topic_str = _topic_to_str(topic)
    quality_summary: dict = {}
    logger.info("EXERCISE [Step 1/4] Planning exercise for topic: %.80s", topic_str)

    # Build the context block: label it as brainstorming history when present,
    # otherwise pass the learning-path extra_context (session goals, KPs, outcomes).
    context = ""
    if brainstorming_history:
        history_text = "\n".join(
            f"{m.get('role', 'user')}: {m.get('content', '')}"
            for m in brainstorming_history
        )
        context = f"### Brainstorming History\n{history_text}"
    if extra_context:
        context = f"{context}\n\n{extra_context}".strip() if context else extra_context

    plan_input = {
        "topic": topic_str,
        "learner_profile": str(learner_profile),
        "skill_targets": _build_skill_targets(skill_gaps, topic),
        "context": context if context else "(none)",
    }

    # Initialise return-value locals so Pyright sees them as always-bound.
    exercise_plan: Optional[ExercisePlan] = None
    spreadsheet_data: dict = {"sheets": []}
    tutor_message: str = ""

    with TraceSession("exercise_generation", metadata={"topic": topic_str}, exercise_id=exercise_id) as trace:
        # --- Step 1: Plan Exercise ---
        planner = ExercisePlanner(llm)
        exercise_plan = None  # reassigned immediately by _run_planner()

        def _run_planner(extra_ctx: str = "") -> ExercisePlan:
            """Run ExercisePlanner, optionally with extra retry context appended."""
            pi = dict(plan_input)
            if extra_ctx:
                pi["context"] = (pi["context"] + "\n\n" + extra_ctx).strip()
            with trace.span("ExercisePlanner", "step_1_plan") as rec:
                try:
                    messages = planner._build_messages(pi, task_prompt=exercise_planner_task_prompt)
                    rec.set_input(messages)
                    raw_result: dict = planner._model.with_structured_output(ExercisePlan, include_raw=True).invoke(messages)  # type: ignore[assignment]
                    rec.set_response(raw_result["raw"])
                    ep: ExercisePlan = raw_result["parsed"]
                    rec.set_parsed(ep)
                    return ep
                except Exception as e:
                    logger.exception("EXERCISE GENERATOR EXCEPTION", e)
                    raise

        exercise_plan = _run_planner()
        unbounded = [r for st in exercise_plan.steps for r in whole_line_refs(st.formula)]
        if unbounded:
            logger.warning("EXERCISE plan uses whole-column/row ranges %s; re-planning once", unbounded)
            exercise_plan = _run_planner(extra_ctx=(
                f"Previous plan used whole-column or whole-row ranges ({', '.join(unbounded)}). "
                f"Use bounded ranges over the data rows like E2:E{exercise_plan.row_count + 1}, never E:E or 2:2."
            ))
        bad_shape = [f"{st.formula} ({p})" for st in exercise_plan.steps for p in malformed_refs(st.formula)]
        if bad_shape:
            logger.warning("EXERCISE plan has malformed formulas %s; re-planning once", bad_shape)
            exercise_plan = _run_planner(extra_ctx=(
                f"Previous plan had malformed formulas: {'; '.join(bad_shape)}. "
                "Use a single range like C2:C9, never C2:C2:C9, and close every parenthesis."
            ))
        logger.info("EXERCISE plan created: difficulty=%s, sheets=%d, rows=%d", exercise_plan.difficulty, len(exercise_plan.sheets), exercise_plan.row_count)

        # --- Step 2 & 3 & 4: Generate Data + Judge Quality + Solvability Gate ---
        logger.info("EXERCISE [Step 2/4] Generating data + quality judging + solvability")
        all_sheets_data = []
        quality_records: list[dict] = []  # per-sheet quality history for trace + returned data
        judge = QualityJudge(data_llm)

        # Outer re-plan loop: re-run the planner on structural solvability failures
        for re_plan_attempt in range(2):
            if re_plan_attempt > 0:
                logger.info("EXERCISE re-plan attempt %d triggered", re_plan_attempt)

            all_sheets_data = []
            quality_records = []
            trigger_replan = False
            replan_reason = ""

            first_sheet = exercise_plan.sheets[0].name if exercise_plan.sheets else ""
            # Reference sheets first, so a step that looks one up can be checked (B-P904-3); stable sort.
            for sheet_plan in sorted(exercise_plan.sheets, key=lambda sp: bool(sp.student_fills) or any(
                    (st.sheet or first_sheet) == sp.name for st in exercise_plan.steps)):
                sheet_dict = sheet_plan.model_dump() if hasattr(sheet_plan, "model_dump") else dict(sheet_plan)
                student_fills = sheet_dict.get("student_fills", [])

                owns_steps = any((st.sheet or first_sheet) == sheet_dict["name"] for st in exercise_plan.steps)

                # Skip reference sheets (no student_fills, no steps) — generate data but skip judge + solvability
                if not student_fills and not owns_steps:
                    logger.info("EXERCISE sheet '%s' has no student_fills or steps — generating data, skipping judge+solvability", sheet_dict["name"])
                    data_request = _build_data_request(exercise_plan, sheet_dict, all_sheets_data, "")
                    step_label = f"step_2_data_{sheet_dict['name']}_nojudge"
                    try:
                        with trace.span("SyntheticDataGenerator", step_label) as rec:
                            sheet_data = generate_with_tracing(
                                data_llm,
                                user_request=data_request["user_request"],
                                row_count=data_request["row_count"],
                                columns=data_request["columns"],
                                constraints=data_request["constraints"],
                                recorder=rec,
                            )
                    except Exception as e:
                        logger.exception("EXERCISE data generation FAILED for sheet '%s': %s", sheet_dict["name"], e)
                        raise
                    sheet_data["name"] = sheet_dict["name"]
                    sheet_data["quality_passed"] = True
                    sheet_data["quality_reason"] = ""
                    all_sheets_data.append(sheet_data)
                    quality_records.append({"name": sheet_dict["name"], "final_passed": True, "judged": False, "attempts": []})
                    continue

                logger.info("EXERCISE generating data for sheet '%s'", sheet_dict["name"])
                retry_reason = ""
                sheet_data = None
                sheet_attempts: list[dict] = []
                final_passed = False

                for attempt in range(1 + MAX_JUDGE_RETRIES):
                    # Step 2: Generate data (returns {"cells": {...}})
                    data_request = _build_data_request(exercise_plan, sheet_dict, all_sheets_data, retry_reason)
                    step_label = f"step_2_data_{sheet_dict['name']}_attempt_{attempt + 1}"
                    try:
                        with trace.span("SyntheticDataGenerator", step_label) as rec:
                            sheet_data = generate_with_tracing(
                                data_llm,
                                user_request=data_request["user_request"],
                                row_count=data_request["row_count"],
                                columns=data_request["columns"],
                                constraints=data_request["constraints"],
                                recorder=rec,
                            )
                    except (ValueError, Exception) as e:
                        retry_reason = str(e)
                        logger.warning("EXERCISE data generation FAILED for sheet '%s' (attempt %d/%d): %s", sheet_dict["name"], attempt + 1, 1 + MAX_JUDGE_RETRIES, retry_reason)
                        if attempt == MAX_JUDGE_RETRIES:
                            raise
                        continue

                    # Step 3: Judge quality
                    judge_input = {
                        "exercise_plan": exercise_plan.model_dump_json(),
                        "sheet_name": sheet_dict["name"],
                        "generated_data": json.dumps(sheet_data),
                        "previous_sheets_data": json.dumps(all_sheets_data) if all_sheets_data else "None",
                        "difficulty": exercise_plan.difficulty,
                        "expected_rows": exercise_plan.row_count,
                    }
                    judge_label = f"step_3_judge_{sheet_dict['name']}_attempt_{attempt + 1}"
                    with trace.span("QualityJudge", judge_label) as rec:
                        messages = judge._build_messages(judge_input, task_prompt=judge_quality_task_prompt)
                        rec.set_input(messages)
                        raw_result: dict = judge._model.with_structured_output(JudgeQualityResult, include_raw=True).invoke(messages)  # type: ignore[assignment]
                        rec.set_response(raw_result["raw"])
                        judge_result: JudgeQualityResult = raw_result["parsed"]
                        rec.set_parsed(judge_result)

                    sheet_attempts.append({
                        "attempt": attempt + 1,
                        "passed": judge_result.passed,
                        "reason": judge_result.reason,
                        "fix_instruction": judge_result.fix_instruction,
                    })

                    if not judge_result.passed:
                        retry_reason = _format_correction(judge_result)
                        logger.warning("EXERCISE quality judge REJECTED sheet '%s' (attempt %d/%d): %s", sheet_dict["name"], attempt + 1, 1 + MAX_JUDGE_RETRIES, judge_result.reason)
                        continue

                    logger.info("EXERCISE quality judge PASSED for sheet '%s' (attempt %d)", sheet_dict["name"], attempt + 1)

                    # Step 4 (NEW): Solvability gate
                    gate_dict = {**sheet_dict, "expected_formula_template": template_for_sheet(exercise_plan.model_dump(), sheet_dict["name"])}
                    solved, error_msg = _check_solvability(gate_dict, sheet_data)
                    if not solved:
                        logger.warning("EXERCISE solvability check FAILED for sheet '%s' (attempt %d): %s", sheet_dict["name"], attempt + 1, error_msg)
                        if "Structural:" in error_msg and re_plan_attempt == 0:
                            # Trigger re-plan — structural issue needs planner fix
                            trigger_replan = True
                            replan_reason = error_msg
                            break
                        else:
                            retry_reason = f"SOLVABILITY FAILURE: {error_msg}. Regenerate the data so every step formula gives a valid result (no errors) on every row."
                            continue

                    # Step checks: no formula errors, quoted criteria exist in the data, no all-zero answers
                    problems = check_sheet_steps(
                        exercise_plan.model_dump(), all_sheets_data + [{**sheet_data, "name": sheet_dict["name"]}], sheet_dict["name"]
                    )
                    if problems:
                        sheet_attempts.append({"attempt": attempt + 1, "passed": False, "reason": "; ".join(problems), "fix_instruction": ""})
                        retry_reason = "STEP CHECK FAILURE: " + "; ".join(problems) + ". Regenerate the data so every quoted criterion appears exactly in the data and each step gives a non-zero answer."
                        logger.warning("EXERCISE step check FAILED for sheet '%s' (attempt %d): %s", sheet_dict["name"], attempt + 1, "; ".join(problems))
                        # A criterion missing from a reference sheet can only be fixed by regenerating that sheet (B-P907-2)
                        if any("is not in the data" in p for p in problems):
                            step_formulas = [st.formula for st in exercise_plan.steps if st.formula and (st.sheet or first_sheet) == sheet_dict["name"]]
                            regenerated = False
                            for i, ref in enumerate(all_sheets_data):
                                ref_plan = next((sp for sp in exercise_plan.sheets if sp.name == ref["name"]), None)
                                if ref_plan is None or ref_plan.student_fills or any((st.sheet or first_sheet) == ref_plan.name for st in exercise_plan.steps):
                                    continue
                                if not any(_reads_sheet(f, ref_plan.name) for f in step_formulas):
                                    continue
                                others = [s for s in all_sheets_data if s["name"] != ref_plan.name]
                                ref_request = _build_data_request(exercise_plan, ref_plan.model_dump(), others,
                                    "STEP CHECK FAILURE: " + "; ".join(problems) + ". Formulas on other sheets read this sheet; every quoted value in them must appear exactly in this sheet's data.")
                                try:
                                    with trace.span("SyntheticDataGenerator", f"step_2_data_{ref_plan.name}_regen_{attempt + 1}") as rec:
                                        ref_data = generate_with_tracing(
                                            data_llm,
                                            user_request=ref_request["user_request"],
                                            row_count=ref_request["row_count"],
                                            columns=ref_request["columns"],
                                            constraints=ref_request["constraints"],
                                            recorder=rec,
                                        )
                                except Exception as e:
                                    logger.warning("EXERCISE regenerating reference sheet '%s' FAILED, keeping old data: %s", ref_plan.name, e)
                                    continue
                                ref_data.update(name=ref_plan.name, quality_passed=True, quality_reason="")
                                all_sheets_data[i] = ref_data
                                regenerated = True
                                logger.info("EXERCISE regenerated reference sheet '%s' for '%s' (attempt %d)", ref_plan.name, sheet_dict["name"], attempt + 1)
                                for r in quality_records:
                                    if r["name"] == ref_plan.name:
                                        r["attempts"].append({"attempt": attempt + 1, "regenerated_for": sheet_dict["name"], "reason": "; ".join(problems)})
                            if regenerated:
                                problems = check_sheet_steps(
                                    exercise_plan.model_dump(), all_sheets_data + [{**sheet_data, "name": sheet_dict["name"]}], sheet_dict["name"]
                                )
                                if not problems:
                                    logger.info("EXERCISE step check PASSED after regenerating reference sheet(s) for '%s' (attempt %d)", sheet_dict["name"], attempt + 1)
                                    final_passed = True
                                    break
                                sheet_attempts.append({"attempt": attempt + 1, "passed": False, "reason": "; ".join(problems), "fix_instruction": ""})
                                retry_reason = "STEP CHECK FAILURE: " + "; ".join(problems) + ". Regenerate the data so every quoted criterion appears exactly in the data and each step gives a non-zero answer."
                        continue

                    # All checks passed
                    logger.info("EXERCISE solvability check PASSED for sheet '%s' (attempt %d)", sheet_dict["name"], attempt + 1)
                    final_passed = True
                    break

                if trigger_replan:
                    break

                if not final_passed:
                    logger.warning("EXERCISE quality/solvability checks EXHAUSTED retries for sheet '%s' — shipping with quality_passed=False", sheet_dict["name"])

                sheet_data["name"] = sheet_dict["name"]
                # Attach quality flag so the developer can audit shipped-despite-failure exercises
                sheet_data["quality_passed"] = final_passed
                sheet_data["quality_reason"] = sheet_attempts[-1]["reason"] if sheet_attempts and not final_passed else ""
                all_sheets_data.append(sheet_data)
                quality_records.append({
                    "name": sheet_dict["name"],
                    "final_passed": final_passed,
                    "judged": True,
                    "attempts": sheet_attempts,
                })

            if trigger_replan and re_plan_attempt == 0:
                logger.warning("EXERCISE triggering re-plan due to structural solvability failure: %s", replan_reason)
                replan_ctx = f"Previous plan failed solvability: {replan_reason}. Fix the constants list or formula templates."
                exercise_plan = _run_planner(extra_ctx=replan_ctx)
                logger.info("EXERCISE re-plan complete: difficulty=%s, sheets=%d", exercise_plan.difficulty, len(exercise_plan.sheets))
                # Reset and retry the sheet loop with new plan
                continue
            else:
                # Either no replan needed, or we've exhausted re-plan attempts
                break

        # Back to plan order, so the student sheet stays the first tab
        plan_order = [sp.name for sp in exercise_plan.sheets]
        all_sheets_data.sort(key=lambda s: plan_order.index(s["name"]))
        # Combine into single spreadsheet_data payload
        spreadsheet_data = {"sheets": all_sheets_data}

        # Expected value of every step cell, computed once here (frontend checks against it)
        plan_with_cells, expected_values, expected_errors = compute_expected(
            exercise_plan.model_dump(), all_sheets_data
        )

        # Build exercise-level quality summary and attach to the trace
        sheets_failed = [r["name"] for r in quality_records if r["judged"] and not r["final_passed"]]
        quality_summary = {
            "quality_passed": len(sheets_failed) == 0,
            "sheets_failed": sheets_failed,
            "sheets": quality_records,
            "expected_errors": expected_errors,
        }
        trace.set_quality_summary(quality_summary)
        if expected_errors:
            raise ValueError("expected values: " + "; ".join(expected_errors))
        exercise_plan = ExercisePlan(**plan_with_cells)

        # --- Step 4: Generate Opening Message ---
        logger.info("EXERCISE [Step 3/4] Data generation complete for %d sheets", len(all_sheets_data))
        logger.info("EXERCISE [Step 4/4] Generating opening message")
        msg_gen = OpeningMessageGenerator(opening_llm)
        sheet_names = [s["name"] for s in all_sheets_data]
        columns_summary = "; ".join(
            # Extract row-1 values (header names) from the A1 cell-map, sorted by column letter.
            f"{s['name']}: {[v for k, v in sorted(s.get('cells', {}).items()) if re.match(r'^[A-Z]+1$', k.upper())]}"
            for s in all_sheets_data
        )
        constants_summary = "; ".join(
            f"{sp.name}: {[c.label + '=' + c.cell for c in sp.constants]}"
            for sp in exercise_plan.sheets
        )
        msg_input = {
            "exercise_plan": exercise_plan.model_dump_json(),
            "learner_profile": str(learner_profile),
            "sheet_names": str(sheet_names),
            "columns_summary": columns_summary,
            "constants_summary": constants_summary,
        }
        plain_opener = "Start with step 1 shown above. Ask me if you get stuck."
        try:
            with trace.span("OpeningMessageGenerator", "step_4_opening_msg") as rec:
                messages = msg_gen._build_messages(msg_input, task_prompt=opening_message_task_prompt)
                rec.set_input(messages)
                ai_response = msg_gen._model.invoke(messages)
                rec.set_response(ai_response)
                tutor_message = str(preprocess_response(
                    {"messages": [ai_response]}, only_text=True, exclude_think=True, json_output=False
                ))
                rec.set_parsed(tutor_message)
        except Exception as e:  # the exercise is ready; don't fail it over the opener (B-P904-5)
            logger.warning("EXERCISE opening message FAILED (%s); using a plain opener", e)
            tutor_message = plain_opener
        # The opening message sees the whole plan: never let it give away a step's formula.
        for st in exercise_plan.steps:
            row = re.sub(r"^[A-Z]+", "", st.cells[0]) if st.cells else "2"
            if leaks_formula(tutor_message, st.formula.replace("{row}", row)):
                logger.warning("EXERCISE opening message leaked a step formula; using a plain opener")
                tutor_message = plain_opener
                break

    logger.info("EXERCISE chain complete (%.1fs)", time.time() - chain_start)
    return {
        "exercise_id": exercise_id,
        "exercise_plan": exercise_plan.model_dump(),
        "spreadsheet_data": spreadsheet_data,
        "expected_values": expected_values,
        "tutor_message": tutor_message,
        "quality_summary": quality_summary,
    }
