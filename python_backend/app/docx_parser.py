import io
import re
from typing import Any, Dict, List, Optional, Tuple
from docx import Document

# Matches: "1. Question", "Q1. Question", "Q1) Question", "Question 1: Question"
QUESTION_PREFIX_RE = re.compile(
    r"^\s*(?:Q(?:uestion)?\s*)?\d+\s*[.):\-]\s*(.+)$",
    re.IGNORECASE,
)

# Matches a single option line: "A) text", "a. text", "(A) text", "A: text", "A - text"
OPTION_LINE_RE = re.compile(
    r"^\s*\(?([A-Da-d])[\).:\-]\s*(.+?)\s*$"
)

# Matches multiple inline options on one line: "A) foo  B) bar  C) baz  D) qux"
INLINE_OPTIONS_RE = re.compile(
    r"(?:^|\s+)\(?([A-Da-d])[\).:\-]\s+(.*?)(?=(?:\s+\(?[A-Da-d][\).:\-]\s+)|$)"
)

# Matches section header: "SECTION 1 – QUANTITATIVE APTITUDE"
SECTION_HEADER_RE = re.compile(
    r"^\s*SECTION\s+\d+\s*[–—:\-]\s*(.+?)\s*$",
    re.IGNORECASE,
)

# Stops parsing at the trailing Answer Key reference section
ANSWER_KEY_HEADER_RE = re.compile(
    r"^\s*answer\s+key\b",
    re.IGNORECASE,
)

# Lines to skip cleanly (explanations, instructions, section subheaders)
SKIP_LINE_RE = re.compile(
    r"^\s*(?:explanation|note|instructions?|candidate\s+name|date)\s*[:\-]|^\s*\d+\s+questions?\s*\|",
    re.IGNORECASE,
)

# Matches answer line: "Answer: B", "Ans: c", "Correct Answer: (D)", "Correct answer: B. 20%"
ANSWER_RE = re.compile(
    r"^\s*(?:correct\s*answer|correct\s*option|correct|answer|ans)\s*[:\-]\s*(.+?)\s*$",
    re.IGNORECASE,
)

# Extracts a single unambiguous answer letter (rejects "No correct option" or "A and B")
SINGLE_ANSWER_LETTER_RE = re.compile(
    r"^\(?([A-Da-d])\)?(?:\s*[\).:\-].*)?$"
)
AMBIGUOUS_ANSWER_RE = re.compile(
    r"^\(?([A-Da-d])\)?\s*(?:and|or|&|/|,)\s*\(?([A-Da-d])\)?(?:\s*[–—\-:]\s*(.+))?$",
    re.IGNORECASE,
)
NO_CORRECT_OPTION_RE = re.compile(
    r"^no\s+correct\s+option\s*[–—\-:]\s*(.+?)\s*$",
    re.IGNORECASE,
)

CATEGORY_RE = re.compile(r"^\s*category\s*[:\-]\s*(.+?)\s*$", re.IGNORECASE)
DIFFICULTY_RE = re.compile(r"^\s*difficulty\s*[:\-]\s*(.+?)\s*$", re.IGNORECASE)
MARKS_RE = re.compile(r"^\s*(?:marks?|points?|score)\s*[:\-]\s*(\d+)\s*$", re.IGNORECASE)


def _is_paragraph_bold_or_highlighted(para: Any) -> bool:
    """Returns True if the meaningful text runs in a paragraph are predominantly bold or highlighted."""
    total_chars = 0
    marked_chars = 0
    for run in para.runs:
        text = (run.text or "").strip()
        if not text:
            continue
        length = len(text)
        total_chars += length
        if run.bold or run.font.highlight_color is not None:
            marked_chars += length
    return total_chars > 0 and marked_chars >= total_chars * 0.6


def _extract_tables(doc: Any) -> List[Dict[str, Any]]:
    """Parses MCQs from Word tables if headers resemble question/options/answer columns."""
    extracted: List[Dict[str, Any]] = []
    for table in doc.tables:
        if len(table.rows) < 2:
            continue
        headers = [
            re.sub(r"\s+", "_", cell.text.strip().lower())
            for cell in table.rows[0].cells
        ]
        # Check if table looks like an MCQ table
        has_q = any(h in ("question", "question_text", "mcq", "q") for h in headers)
        has_a = any(h in ("a", "option_a", "opt_a") for h in headers)
        if not (has_q and has_a):
            continue

        for row in table.rows[1:]:
            cells = [c.text.strip() for c in row.cells]
            if not any(cells):
                continue
            row_map = {headers[i]: cells[i] for i in range(min(len(headers), len(cells)))}
            extracted.append(
                {
                    "questionText": row_map.get("question_text") or row_map.get("question") or row_map.get("mcq") or row_map.get("q") or "",
                    "optionA": row_map.get("option_a") or row_map.get("opt_a") or row_map.get("a") or "",
                    "optionB": row_map.get("option_b") or row_map.get("opt_b") or row_map.get("b") or "",
                    "optionC": row_map.get("option_c") or row_map.get("opt_c") or row_map.get("c") or "",
                    "optionD": row_map.get("option_d") or row_map.get("opt_d") or row_map.get("d") or "",
                    "correctOption": row_map.get("correct_option") or row_map.get("correct_answer") or row_map.get("answer") or row_map.get("ans") or row_map.get("correct") or "",
                    "category": row_map.get("category") or "General",
                    "difficulty": row_map.get("difficulty") or "Medium",
                    "marks": row_map.get("marks") or row_map.get("points") or 1,
                    "isActive": row_map.get("is_active", 1),
                }
            )
    return extracted


def _strip_star_marker(text: str) -> Tuple[str, bool]:
    stripped = text.strip()
    if stripped.endswith("*"):
        return stripped[:-1].strip(), True
    if stripped.startswith("*"):
        return stripped[1:].strip(), True
    return stripped, False


def _flush_block(current: Optional[Dict[str, Any]], results: List[Dict[str, Any]]) -> None:
    if not current:
        return
    if current.get("questionText") or current.get("optionA"):
        results.append(current)


def parse_docx_mcqs(file_bytes: bytes) -> List[Dict[str, Any]]:
    """
    Reads an MS Word (.docx) file and extracts MCQ dictionaries ready for validation/insertion.

    Supported formats:
    1. Paragraph blocks:
         1. What is 2 + 2?
         A) 3
         B) 4
         C) 5
         D) 6
         Answer: B
         Category: Math
         Difficulty: Easy
         Marks: 1
       Also supports inline options ("A) 3  B) 4  C) 5  D) 6"),
       trailing '*' on the correct option, or bold/highlighted correct option.
    2. Word tables with header columns (question_text, option_a..d, correct_option, ...).
    """
    doc = Document(io.BytesIO(file_bytes))
    results: List[Dict[str, Any]] = []

    # 1. Check tables first
    table_questions = _extract_tables(doc)
    results.extend(table_questions)

    # 2. Parse paragraph-based MCQs
    current: Optional[Dict[str, Any]] = None
    current_category = "General"
    current_difficulty = "Medium"
    in_explanation = False
    stop_parsing = False

    def new_question(text: str) -> Dict[str, Any]:
        return {
            "questionText": text.strip(),
            "optionA": "",
            "optionB": "",
            "optionC": "",
            "optionD": "",
            "correctOption": "",
            "category": current_category,
            "difficulty": current_difficulty,
            "marks": 1,
            "isActive": 1,
        }

    for para in doc.paragraphs:
        if stop_parsing:
            break
        raw_text = (para.text or "").replace("\xa0", " ").strip()
        if not raw_text:
            continue

        # Handle embedded line breaks (Shift+Enter) inside a single paragraph
        sublines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        para_is_marked = _is_paragraph_bold_or_highlighted(para)

        for line in sublines:
            # Stop at trailing Answer Key summary section
            if ANSWER_KEY_HEADER_RE.match(line):
                _flush_block(current, results)
                current = None
                stop_parsing = True
                break

            # Track section headers -> category
            sec_match = SECTION_HEADER_RE.match(line)
            if sec_match:
                _flush_block(current, results)
                current = None
                in_explanation = False
                current_category = sec_match.group(1).strip().title()
                continue

            # Ignore header/instruction/explanation lines
            if SKIP_LINE_RE.match(line):
                if line.lower().startswith("explanation"):
                    in_explanation = True
                continue

            # Explicit Answer line
            ans_match = ANSWER_RE.match(line)
            if ans_match and current is not None:
                in_explanation = False
                ans_text = ans_match.group(1).strip()
                no_opt_match = NO_CORRECT_OPTION_RE.match(ans_text)
                amb_match = AMBIGUOUS_ANSWER_RE.match(ans_text)
                if no_opt_match:
                    # Auto-fix: put the true answer in Option D so the MCQ is valid & gradable
                    current["optionD"] = no_opt_match.group(1).strip()
                    current["correctOption"] = "D"
                elif amb_match:
                    # Auto-fix: "A and B – <reason>" becomes Option D with the combined answer
                    desc = (amb_match.group(3) or "").strip()
                    current["optionD"] = desc if desc else f"Both {amb_match.group(1).upper()} and {amb_match.group(2).upper()}"
                    current["correctOption"] = "D"
                else:
                    letter_match = SINGLE_ANSWER_LETTER_RE.match(ans_text)
                    if letter_match:
                        current["correctOption"] = letter_match.group(1).upper()
                continue

            # Optional metadata lines
            cat_match = CATEGORY_RE.match(line)
            if cat_match and current is not None:
                current["category"] = cat_match.group(1).strip()
                continue

            diff_match = DIFFICULTY_RE.match(line)
            if diff_match and current is not None:
                current["difficulty"] = diff_match.group(1).strip()
                continue

            marks_match = MARKS_RE.match(line)
            if marks_match and current is not None:
                current["marks"] = int(marks_match.group(1))
                continue

            # New numbered question line
            q_match = QUESTION_PREFIX_RE.match(line)
            if q_match:
                in_explanation = False
                _flush_block(current, results)
                current = new_question(q_match.group(1))
                continue

            # Skip continuation lines of an Explanation block
            if in_explanation:
                continue

            # Inline multi-option line (e.g. "A) 1  B) 2  C) 3  D) 4")
            inline_matches = list(INLINE_OPTIONS_RE.finditer(line))
            if current is not None and len(inline_matches) >= 2:
                seen_keys = {m.group(1).upper() for m in inline_matches}
                if len(seen_keys) >= 2:
                    for m in inline_matches:
                        key = m.group(1).upper()
                        opt_text, had_star = _strip_star_marker(m.group(2))
                        current[f"option{key}"] = opt_text
                        if had_star and not current["correctOption"]:
                            current["correctOption"] = key
                    continue

            # Single option line (e.g. "A) foo")
            opt_match = OPTION_LINE_RE.match(line)
            if opt_match and current is not None:
                key = opt_match.group(1).upper()
                opt_text, had_star = _strip_star_marker(opt_match.group(2))
                current[f"option{key}"] = opt_text
                if (had_star or (len(sublines) == 1 and para_is_marked)) and not current["correctOption"]:
                    current["correctOption"] = key
                continue

            # Ignore title/preamble text before the first numbered question
            if current is None:
                continue

            # Multi-line question continuation before options start
            if not current["optionA"]:
                current["questionText"] = f"{current['questionText']} {line}".strip()

    _flush_block(current, results)
    return results
