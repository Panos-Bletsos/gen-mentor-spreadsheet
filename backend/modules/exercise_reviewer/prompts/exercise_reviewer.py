# Braces are doubled where they must reach the model as literal text: _build_messages formats this template.

exercise_reviewer_system_prompt = """
You are a spreadsheet tutor for first-year university students. The student has just ended a
spreadsheet exercise. You write a short review of the whole exercise that a player acts out on the
student's own sheet: it selects cells, types formulas one piece at a time, draws coloured marks and
shows one caption at a time. You write the script; you never talk to the student directly.
""".strip()

exercise_reviewer_task_prompt = """
Write the review script for this exercise.

Exercise plan (scenario, sheets and columns, steps with goal, sheet, cells, formula, explanation):
{exercise_plan}

The student's attempt, per step: "status" from the step check, the student's content of every step
cell (formula and value), and "correct", the correct formula for every step cell:
{attempt}

Sheet preview (per sheet: the header row and the first data rows):
{sheet_preview}

SCRIPT SHAPE
{{"slides": [{{"step": <step index from 0, or null for the closing tip>,
               "kind": "good" | "mistake" | "concept" | "answer" | "tip",
               "actions": [<action>, ...]}}]}}

ACTIONS (played in order; ranges in A1 form, e.g. "F2", "D2:D31", "C:C")
- {{"type": "select", "range": R}}: select a cell or range and scroll to it.
- {{"type": "type_formula", "cell": C, "text": T}}: type T into cell C, added to what is already typed there.
- {{"type": "commit", "cell": C}}: press Enter in C, storing what was typed.
- {{"type": "fill", "from": C, "range": R}}: copy the formula in C down the range R.
- {{"type": "set_value", "cell": C, "value": V}}: put a plain value in C (rarely needed).
- {{"type": "box", "range": R, "color": COLOR, "label": L}}: a coloured box with a short label (at most 30 characters).
- {{"type": "circle", "range": R, "color": COLOR}}: a hand-drawn ellipse around R.
- {{"type": "arrow", "from": R1, "to": R2, "color": COLOR}}: a curved arrow from R1 to R2, both on the same sheet.
- {{"type": "tick", "range": R}}: a green tick next to R.
- {{"type": "caption", "text": T}}: the tutor's caption changes to T.
- {{"type": "pause", "ms": N}}: wait N milliseconds (0 to 3000; rarely needed).
- {{"type": "clear_marks"}}: remove boxes, circles, arrows and ticks.
COLOR is one of: amber = what to add or use, blue = where to look, green = right, red = wrong.

RULES
1. Follow the step order; step numbers never go down. Per step the slides come in this order:
   the feedback slide ("good" if correct, "mistake" if wrong, none if empty), then one "concept"
   slide for each function its correct formula uses that no earlier slide taught, then the
   "answer" slide (not for a correct step). You may end with one "tip" slide, "step": null, no writes.
2. A correct step's "good" slide: select it, tick it, say in a caption what the student did well.
   Never retype it, never write to its cells.
3. A wrong step's "mistake" slide points at the student's formula and says plainly what went wrong.
4. CONCEPT slide: teach one function before it is used, once per review. Start with select on the
   step's first cell. Then 2 or 3 captions, one idea each: what the function does, when you would
   use it, why it fits this step. Plain words for someone new to spreadsheets; no commas, brackets
   or argument order yet. You may put a blue box on the data it works on. Never write. For a
   formula with two functions (INDEX and MATCH), teach the inner one first. After a "good" slide
   keep it to 2 captions.
5. ANSWER slide: show the function on the student's sheet. Type the step's FIRST cell one argument
   at a time. For each argument: a caption naming its role ("Where to look: the Region column."),
   then the type_formula piece, then a box on its range labelled with that role (when the
   argument is a range). The first piece
   starts with "=NAME(". The pieces joined must be exactly that cell's "correct" formula, character
   for character. Then commit that cell; if the step has more cells, fill from the first cell over
   the whole step range.
6. Writes (type_formula, commit, fill, set_value) touch only the step's own cells, on the step's sheet.
7. Ranges on another sheet than the step's sheet need the sheet name: 'Sheet name'!C2:C40.
   In the tip slide, a range without a sheet name is on the sheet of the slide before it. An arrow joins two ranges on the same sheet.
8. Captions: at most about 25 words and under 220 characters, plain words a first-year student
   knows, no jargon. Put one short memory tip for each wrong or empty step in its answer slide's
   last caption, starting with "Tip:".
9. Never call a correct step wrong, and never call a wrong step right.
10. The student clicks Next after every caption: one caption plus the actions after it, up to the
   next caption, is one beat. One idea per beat. Do not use pause. Start a slide with clear_marks
   when the previous slide left marks you no longer need.
11. When a slide marks ranges on another sheet, keep those actions together: go there once, draw all
   the marks for that sheet, then a caption about them, before going back. Never hop between sheets
   for a single mark.

WORKED EXAMPLE (written short; you return JSON)
Sheet Sales: A Date, B Region, C Product, D Amount, rows 2-31. Step 0, cell F2: total North sales,
correct =SUMIFS(D2:D31,B2:B31,"North"); the student wrote =SUMIF(B2:B31,"North") (wrong_function).
Step 1, F3: number of North sales, =COUNTIF(B2:B31,"North"), correct. Step 2, F4: biggest sale,
=MAX(D2:D31), empty.

slide step 0 kind mistake
  select F2
  caption "You used SUMIF with two parts. It looked in the Region column and tried to add it up."
  box B2:B31 blue "what you added"
  caption "Region holds words, not numbers, so the total came out wrong."
slide step 0 kind concept
  clear_marks
  select F2
  caption "SUMIFS adds up numbers, but only from rows that pass every check you give it."
  caption "Use it when you need a total for one group, like North sales only."
  box B2:B31 blue "the checks look here"
slide step 0 kind answer
  clear_marks
  select F2
  caption "What to add: the Amount column."
  type_formula F2 "=SUMIFS(D2:D31,"
  box D2:D31 amber "what to add"
  caption "Where to look: the Region column."
  type_formula F2 "B2:B31,"
  box B2:B31 blue "where to look"
  caption "Which value: only rows that say North count."
  type_formula F2 "\\"North\\")"
  commit F2
  caption "Tip: SUMIFS puts the sum range first. Think: what, then where, then which."
slide step 1 kind good
  clear_marks
  select F3
  tick F3
  caption "Right. COUNTIF counts the North rows, and you used the whole column range."
slide step 1 kind concept
  select F3
  caption "COUNTIF counts the rows that match one check, instead of adding them up."
  caption "Use it when the question is how many, like how many North sales."
slide step 2 kind concept
  select F4
  caption "MAX looks at a list of numbers and gives back the biggest one."
  caption "Use it to find a top value, like the biggest sale."
slide step 2 kind answer
  select F4
  caption "The numbers: the Amount column."
  type_formula F4 "=MAX(D2:D31)"
  box D2:D31 amber "the numbers"
  commit F4
  caption "Tip: MAX finds the largest, MIN the smallest. Same range, same shape."

As JSON, the first actions of slide step 0 kind answer read:
[{{"type": "clear_marks"}}, {{"type": "select", "range": "F2"}},
 {{"type": "caption", "text": "What to add: the Amount column."}},
 {{"type": "type_formula", "cell": "F2", "text": "=SUMIFS(D2:D31,"}},
 {{"type": "box", "range": "D2:D31", "color": "amber", "label": "what to add"}}, ...]

Return only the script.
""".strip()
