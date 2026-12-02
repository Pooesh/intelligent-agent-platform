
import re
from decimal import Decimal, InvalidOperation

from deepeval.metrics import AnswerRelevancyMetric, GEval
from deepeval.test_case import SingleTurnParams

from app.evaluation.judge_model import get_judge_model


def extract_numerical_answer(text: str) -> str | None:
    """
    Extract the final numerical answer from a response.
    """

    number_pattern = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"

    boxed_match = re.search(
        rf"\\boxed\s*\{{\s*({number_pattern})\s*\}}",
        text,
        flags=re.IGNORECASE,
    )

    if boxed_match:
        return boxed_match.group(1)

    final_section_match = re.search(
        r"(?:clearly\s+identified\s+)?final\s+answer\s*:?\s*\**",
        text,
        flags=re.IGNORECASE,
    )

    if final_section_match:
        final_section = text[final_section_match.end():]

        final_section = re.split(
            r"\n\s*\*\*[^*\n]+:\*\*",
            final_section,
            maxsplit=1,
        )[0]

        section_numbers = re.findall(
            number_pattern,
            final_section,
        )

        if section_numbers:
            return section_numbers[-1]

    final_answer_patterns = [
        rf"(?:therefore|thus|hence)[^0-9+\-]*({number_pattern})",
        rf"(?:the answer is|the result is)[^0-9+\-]*({number_pattern})",
    ]

    for pattern in final_answer_patterns:
        matches = re.findall(
            pattern,
            text,
            flags=re.IGNORECASE,
        )

        if matches:
            return matches[-1]

    numbers = re.findall(number_pattern, text)

    return numbers[-1] if numbers else None


def check_math_correctness(
    expected_output: str,
    actual_output: str,
) -> dict:
    """
    Check mathematical answers using Python Decimal.
    """

    expected_value_text = extract_numerical_answer(
        expected_output
    )

    actual_value_text = extract_numerical_answer(
        actual_output
    )

    if expected_value_text is None or actual_value_text is None:
        return {
            "passed": False,
            "expected_value": expected_value_text,
            "actual_value": actual_value_text,
            "reason": "Could not extract numerical answers.",
        }

    try:
        expected_value = Decimal(expected_value_text)
        actual_value = Decimal(actual_value_text)

    except InvalidOperation:
        return {
            "passed": False,
            "expected_value": expected_value_text,
            "actual_value": actual_value_text,
            "reason": "Invalid numerical value.",
        }

    passed = expected_value == actual_value

    return {
        "passed": passed,
        "expected_value": str(expected_value),
        "actual_value": str(actual_value),
        "reason": (
            "Numerical answers match."
            if passed
            else "Numerical answers do not match."
        ),
    }


def _extract_names_from_list(text: str) -> list[str] | None:
    """
    Extract names from a bracketed list.

    Supports:
        [Alice]
        ["Alice"]
        ['Alice']
        ["Alice", "Bob"]
        [Alice, Bob]

    Rejects malformed lists and unsupported values.
    """

    match = re.fullmatch(
        r"\s*\[([^\]]*)\]\s*",
        text,
    )

    if not match:
        return None

    contents = match.group(1).strip()

    if not contents:
        return []

    items = contents.split(",")
    names = []

    for item in items:
        item = item.strip()

        # Support double-quoted names.
        double_quoted_match = re.fullmatch(
            r'"([A-Za-z][A-Za-z0-9_]*)"',
            item,
        )

        # Support single-quoted names.
        single_quoted_match = re.fullmatch(
            r"'([A-Za-z][A-Za-z0-9_]*)'",
            item,
        )

        # Support unquoted names.
        unquoted_match = re.fullmatch(
            r"([A-Za-z][A-Za-z0-9_]*)",
            item,
        )

        if double_quoted_match:
            names.append(double_quoted_match.group(1))

        elif single_quoted_match:
            names.append(single_quoted_match.group(1))

        elif unquoted_match:
            names.append(unquoted_match.group(1))

        else:
            return None

    return names


def _extract_stated_output_names(response: str) -> dict:
    """
    Extract names from expected-output comments or explanations.

    Expected-output statements are preferred over arbitrary mentions
    of employee names elsewhere in the generated response.
    """

    expected_output_pattern = (
        r"expected\s+output"
        r"(?:\s*,\s*which\s+is)?"
        r"\s*:?\s*`?\s*(\[[^\]]*\])"
    )

    expected_output_matches = re.findall(
        expected_output_pattern,
        response,
        flags=re.IGNORECASE,
    )

    if expected_output_matches:
        extracted_lists = [
            _extract_names_from_list(match)
            for match in expected_output_matches
        ]

        if any(names is None for names in extracted_lists):
            return {
                "names": None,
                "all_outputs": extracted_lists,
                "reason": "Could not parse an expected-output list.",
            }

        return {
            "names": extracted_lists[0],
            "all_outputs": extracted_lists,
            "reason": "Expected output extracted successfully.",
        }

    # Fallback: recognize standalone Output labels, including
    # labels inside Java comments and Markdown sections.
    output_pattern = (
        r"(?im)^\s*"
        r"(?:(?://|#|/\*+|\*+)\s*)?"
        r"output\s*:?\s*(.*)$"
    )

    output_match = re.search(
        output_pattern,
        response,
    )

    if not output_match:
        return {
            "names": None,
            "all_outputs": [],
            "reason": "Could not identify a stated output section.",
        }

    output_text = output_match.group(1)

    names = _extract_names_from_list(output_text)

    if names is not None:
        return {
            "names": names,
            "all_outputs": [names],
            "reason": "Output list extracted successfully.",
        }

    names = re.findall(
        r"[A-Za-z][A-Za-z0-9_]*",
        output_text,
    )

    return {
        "names": names,
        "all_outputs": [names],
        "reason": "Output text extracted successfully.",
    }


def check_java_filter_logic(
    user_query: str,
    actual_output: str,
) -> dict:
    """
    Perform deterministic checks for supported Java salary-filter tasks.

    This checks the requested comparison operator and consistency
    of stated output for explicitly named employee salary examples.

    It does not execute generated Java code.
    """

    query = user_query.lower()
    response = actual_output

    if "salary" not in query:
        return {
            "applicable": False,
            "passed": None,
            "reason": "Not a supported salary-filter evaluation.",
        }

    employee_pattern = (
        r"([A-Za-z][A-Za-z0-9_]*)\s+"
        r"(?:with\s+)?salary\s+"
        r"(\d+(?:\.\d+)?)"
    )

    employees = re.findall(
        employee_pattern,
        user_query,
        flags=re.IGNORECASE,
    )

    threshold_pattern = (
        r"(?:strictly\s+greater\s+than|"
        r"greater\s+than\s+or\s+equal\s+to|"
        r"greater\s+than|"
        r"at\s+least|"
        r"above|over|more\s+than|no\s+less\s+than)"
        r"\s+(\d+(?:\.\d+)?)"
    )

    threshold_match = re.search(
        threshold_pattern,
        user_query,
        flags=re.IGNORECASE,
    )

    if not employees or not threshold_match:
        return {
            "applicable": False,
            "passed": None,
            "reason": (
                "Could not identify employee salaries and threshold."
            ),
        }

    threshold = Decimal(threshold_match.group(1))

    inclusive_comparison = bool(
        re.search(
            r"(?:greater\s+than\s+or\s+equal\s+to|"
            r"at\s+least|no\s+less\s+than)",
            query,
        )
    )

    expected_names = []

    for name, salary_text in employees:
        salary = Decimal(salary_text)

        qualifies = (
            salary >= threshold
            if inclusive_comparison
            else salary > threshold
        )

        if qualifies:
            expected_names.append(name)

    extracted_output = _extract_stated_output_names(response)

    actual_names = extracted_output["names"]

    if actual_names is None:
        return {
            "applicable": True,
            "passed": False,
            "expected_names": expected_names,
            "actual_names": None,
            "all_stated_outputs": extracted_output["all_outputs"],
            "reason": extracted_output["reason"],
        }

    # Check every explicitly stated expected-output list.
    # This catches contradictions between code comments
    # and explanatory text.
    all_outputs = extracted_output["all_outputs"]

    passed = (
        bool(all_outputs)
        and all(names == expected_names for names in all_outputs)
    )

    return {
        "applicable": True,
        "passed": passed,
        "expected_names": expected_names,
        "actual_names": actual_names,
        "all_stated_outputs": all_outputs,
        "reason": (
            "Stated output matches the expected salary-filter result."
            if passed
            else "Stated output does not match the expected salary-filter result."
        ),
    }


def get_evaluation_metrics():
    """
    Create evaluation metrics using the local Ollama judge.
    """

    judge_model = get_judge_model()

    answer_relevancy = AnswerRelevancyMetric(
        model=judge_model,
        threshold=0.7,
        include_reason=True,
        async_mode=False,
    )

    correctness = GEval(
        name="Correctness",
        evaluation_steps=[
            "Compare the actual output with the expected output.",
            "Check whether the actual output contains correct information.",
            "Penalize factual contradictions and important missing details.",
            "Accept mathematically equivalent numerical representations.",
            "Evaluate the meaning of the answer, not just its exact wording.",
        ],
        evaluation_params=[
            SingleTurnParams.INPUT,
            SingleTurnParams.ACTUAL_OUTPUT,
            SingleTurnParams.EXPECTED_OUTPUT,
        ],
        model=judge_model,
        threshold=0.7,
        async_mode=False,
        verbose_mode=False,
    )

    return [
        answer_relevancy,
        correctness,
    ]
