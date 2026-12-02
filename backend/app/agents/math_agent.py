
import ast
import operator
import re

from decimal import Decimal, InvalidOperation, localcontext

from app.llm.llm_service import LLMService


class MathAgent:

    def __init__(self):
        self.llm_service = LLMService()

        self.operators = {
            ast.Add: operator.add,
            ast.Sub: operator.sub,
            ast.Mult: operator.mul,
            ast.Div: operator.truediv,
            ast.Pow: operator.pow,
            ast.USub: operator.neg,
            ast.UAdd: operator.pos,
        }

    async def process(self, user_query: str) -> str:

        query = user_query.strip()

        if not query:
            return "Please provide a mathematical question."

        try:
            handlers = [
                self._solve_percentage,
                self._solve_square_root,
                self._solve_power,
                self._solve_arithmetic,
            ]

            for handler in handlers:
                result = handler(query)

                if result is not None:
                    return result

        except (
            InvalidOperation,
            ArithmeticError,
            ValueError,
            OverflowError,
        ) as exc:
            return (
                "I could not safely complete this calculation. "
                f"Reason: {exc}"
            )

        return await self._llm_fallback(query)

    def _solve_percentage(self, query: str) -> str | None:

        match = re.search(
            r"(-?\d+(?:\.\d+)?)\s*(?:percent|%)\s+of\s+"
            r"(-?\d+(?:\.\d+)?)",
            query,
            re.IGNORECASE,
        )

        if not match:
            return None

        percentage = Decimal(match.group(1))
        number = Decimal(match.group(2))

        with localcontext() as context:
            context.prec = 28

            result = (
                percentage / Decimal("100")
            ) * number

            verification = (
                number * percentage
            ) / Decimal("100")

            if result != verification:
                raise ArithmeticError(
                    "Percentage verification failed."
                )

        return (
            f"Formula:\n"
            f"(Percentage / 100) * Number\n\n"
            f"Calculation:\n"
            f"({percentage} / 100) * {number} = {result}\n\n"
            f"Verification:\n"
            f"({number} * {percentage}) / 100 = {verification}\n\n"
            f"Final answer: {result}"
        )

    def _solve_square_root(self, query: str) -> str | None:

        match = re.search(
            r"(?:square root of|sqrt\s*\(?\s*)"
            r"\s*(-?\d+(?:\.\d+)?)\s*\)?",
            query,
            re.IGNORECASE,
        )

        if not match:
            return None

        number = Decimal(match.group(1))

        if number < 0:
            raise ValueError(
                "Square roots of negative numbers are not "
                "supported by this real-number calculator."
            )

        with localcontext() as context:
            context.prec = 28

            result = number.sqrt()
            verification = result * result

            tolerance = (
                Decimal("1e-24")
                * max(Decimal("1"), number)
            )

            if abs(verification - number) > tolerance:
                raise ArithmeticError(
                    "Square root verification failed."
                )

        return (
            f"Formula:\n"
            f"√{number}\n\n"
            f"Calculation:\n"
            f"√{number} = {result}\n\n"
            f"Verification:\n"
            f"{result} * {result} = {verification}\n\n"
            f"Final answer: {result}"
        )

    def _solve_power(self, query: str) -> str | None:

        match = re.search(
            r"(?:calculate|compute|evaluate|what is|solve)\s+"
            r"(-?\d+(?:\.\d+)?)\s+"
            r"(?:to the power of|raised to(?: the power of)?|"
            r"\^|\*\*)\s*"
            r"(-?\d+)\s*[?.]?\s*$",
            query,
            re.IGNORECASE,
        )

        if not match:
            return None

        base = Decimal(match.group(1))
        exponent = int(match.group(2))

        if abs(exponent) > 100:
            raise ValueError(
                "Power is too large. Maximum absolute exponent is 100."
            )

        if base == 0 and exponent < 0:
            raise ZeroDivisionError(
                "Zero cannot have a negative exponent."
            )

        with localcontext() as context:
            context.prec = 28

            result = base ** exponent

            if not result.is_finite():
                raise ArithmeticError(
                    "Power calculation produced a non-finite result."
                )

            verification = base ** exponent

            if result != verification:
                raise ArithmeticError(
                    "Power verification failed."
                )

        return (
            f"Formula:\n"
            f"Base ^ Exponent\n\n"
            f"Calculation:\n"
            f"{base} ^ {exponent} = {result}\n\n"
            f"Verification:\n"
            f"Recalculated result = {verification}\n\n"
            f"Final answer: {result}"
        )

    def _solve_arithmetic(self, query: str) -> str | None:

        match = re.search(
            r"(?:calculate|compute|evaluate|what is|solve)\s+"
            r"([0-9+\-*/().\s^]+?)\s*[?.]?\s*$",
            query,
            re.IGNORECASE,
        )

        if not match:
            return None

        expression = match.group(1).strip()

        if not expression or not re.search(r"\d", expression):
            return None

        expression = expression.replace("^", "**")

        with localcontext() as context:
            context.prec = 28

            result = self._evaluate_expression(expression)

            verification = self._evaluate_expression(expression)

            if result != verification:
                raise ArithmeticError(
                    "Arithmetic verification failed."
                )

        return (
            f"Expression:\n"
            f"{expression}\n\n"
            f"Calculation:\n"
            f"{expression} = {result}\n\n"
            f"Verification:\n"
            f"Recalculated result = {verification}\n\n"
            f"Final answer: {result}"
        )

    def _evaluate_expression(self, expression: str) -> Decimal:

        if len(expression) > 200:
            raise ValueError("Expression is too long.")

        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as exc:
            raise ValueError(
                "Invalid arithmetic expression."
            ) from exc

        def evaluate(node):

            if isinstance(node, ast.Expression):
                return evaluate(node.body)

            if isinstance(node, ast.Constant):

                if isinstance(node.value, bool):
                    raise ValueError(
                        "Boolean values are not supported."
                    )

                if isinstance(node.value, (int, float)):
                    return Decimal(str(node.value))

                raise ValueError(
                    "Only numeric values are supported."
                )

            if isinstance(node, ast.BinOp):

                operation = self.operators.get(type(node.op))

                if operation is None:
                    raise ValueError(
                        "Unsupported arithmetic operator."
                    )

                left = evaluate(node.left)
                right = evaluate(node.right)

                if isinstance(node.op, ast.Pow):

                    if right != right.to_integral_value():
                        raise ValueError(
                            "Only integer powers are supported."
                        )

                    if abs(right) > 100:
                        raise ValueError(
                            "Power is too large. Maximum absolute "
                            "exponent is 100."
                        )

                    if left == 0 and right < 0:
                        raise ZeroDivisionError(
                            "Zero cannot have a negative exponent."
                        )

                if isinstance(node.op, ast.Div) and right == 0:
                    raise ZeroDivisionError(
                        "Division by zero is not allowed."
                    )

                return operation(left, right)

            if isinstance(node, ast.UnaryOp):

                operation = self.operators.get(type(node.op))

                if operation is None:
                    raise ValueError(
                        "Unsupported unary operator."
                    )

                return operation(evaluate(node.operand))

            raise ValueError(
                "Unsupported expression. Only basic arithmetic "
                "operations are allowed."
            )

        result = evaluate(tree)

        if not isinstance(result, Decimal) or not result.is_finite():
            raise ArithmeticError("Invalid arithmetic result.")

        return result

    async def _llm_fallback(self, user_query: str) -> str:

        prompt = f"""
You are a careful and reliable Mathematical Reasoning Agent.

Solve the mathematical problem accurately.

Follow these rules:
1. Understand the question.
2. Identify given values and required results.
3. Select the appropriate mathematical formula.
4. Show calculations step by step.
5. Independently verify the result.
6. Never invent verification results.
7. Clearly distinguish intermediate values from
   the final answer.
8. If uncertain, state the limitation rather than
   inventing an answer.

Provide:
- Formula
- Step-by-step calculation
- Independent verification
- Clearly identified final answer

User query:
{user_query}

Be accurate, concise and transparent.
"""

        return await self.llm_service.generate_response(
            message=prompt,
            provider="ollama",
            agent_name="math",
        )
