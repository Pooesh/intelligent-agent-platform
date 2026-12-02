
from app.llm.llm_service import LLMService
from app.agents.java_validator import JavaValidator
from app.evaluation.metrics import check_java_filter_logic


class CodingAgent:

    def __init__(self):
        self.llm_service = LLMService()
        self.java_validator = JavaValidator()
        self.max_correction_attempts = 2
        self.max_logic_correction_attempts = 2

    async def process(self, user_query: str) -> str:

        prompt = f"""
You are a Senior Software Engineer and specialized Coding Agent.

Generate correct, executable, readable, maintainable code.

GENERAL RULES:
1. Understand the exact programming requirement.
2. Implement the requested behavior completely.
3. Follow language-specific best practices.
4. Never invent APIs, methods, classes, or library functions.
5. Verify variable names, methods, imports, syntax, and types.
6. Handle relevant edge cases.
7. Never claim code was compiled or tested unless it actually was.
8. Prefer simple, reliable implementations.

JAVA RULES:
1. Use Java 17 unless another version is requested.
2. Include every required import.
3. Use correct collections, Stream API, and functional interfaces.
4. Verify lambda parameter and return types.
5. Ensure all referenced methods exist on their object types.
6. Ensure all variables are declared before use.
7. Use a public class named Main for standalone programs unless
   another class name is requested.
8. Include a valid main method for executable programs.
9. Place declarations and executable statements in valid locations.

JAVA STRING OPERATIONS:
1. For reversing a String, prefer StringBuilder.reverse().
2. Do not use Collectors.joining() directly on an IntStream
   produced by String.chars().
3. Convert characters into Strings before joining if needed.

JAVA STREAM API:
1. Include java.util.stream.Collectors when using Collectors.
2. Include required collection and functional interface imports.
3. Filter the correct object type before mapping its properties.
4. Verify the element type at every stage of the pipeline.
5. Ensure the collector accepts the actual stream element type.

LOGICAL CORRECTNESS:
1. Trace the code using the exact input values in the question.
2. Calculate expected results before writing the explanation.
3. Check that code output and stated expected output match.
4. Never guess the output.
5. Check boundary values explicitly.
6. Distinguish strictly greater than (>) from greater than or
   equal to (>=).
7. Include only records satisfying the exact requested condition.
8. Verify the final collection contents and their order.
9. For multiple records, evaluate every record individually.

IMPORTANT SALARY FILTER EXAMPLE:
Given:
- Alice: 60000
- Bob: 50000
- Charlie: 40000

For salary > 50000:
- Alice is included.
- Bob is excluded because 50000 is equal to the threshold.
- Charlie is excluded.

The correct result is [Alice].

Do not include Bob when the condition is strictly greater than 50000.

RESPONSE RULES:
1. Answer the actual user query.
2. Include a complete example when requested.
3. Explain important implementation details when useful.
4. Use Markdown code blocks with correct language identifiers.
5. Avoid unrelated sections and repetitive examples.
6. For code-only requests, provide code without unnecessary prose.

FINAL SELF-CHECK:
- Does the code implement the requested behavior?
- Are all imports present?
- Are all referenced methods valid?
- Are syntax and types correct?
- Is the requested output logically correct?
- Does the explanation match the code output?
- Have boundary conditions been checked?

USER QUERY:
{user_query}

Provide one focused and complete response.
"""

        response = await self.llm_service.generate_response(
            message=prompt,
            provider="ollama",
            agent_name="coding",
        )

        java_code = self.java_validator.extract_java_code(response)

        if not java_code:
            return response

        compiler_correction_attempts = 0
        logic_correction_attempts = 0

        # Only run the output-logic metric when the user asks
        # for an output or expected output.
        check_output_logic = "output" in user_query.lower()

        while True:

            # Step 1: Compile the generated Java program.
            compilation = await self.java_validator.validate(
                java_code
            )

            if not compilation["success"]:

                if not compilation.get("retryable", False):
                    return (
                        response
                        + "\n\n---\n"
                        + "**Java 17 compilation:** Not completed.\n\n"
                        + f"Reason: {compilation['error']}"
                    )

                if (
                    compiler_correction_attempts
                    >= self.max_correction_attempts
                ):
                    return (
                        response
                        + "\n\n---\n"
                        + "**Java 17 compilation:** Failed after "
                        + f"{compiler_correction_attempts} "
                        + "correction attempts.\n\n"
                        + "Compiler errors:\n```text\n"
                        + compilation["error"]
                        + "\n```"
                    )

                compiler_correction_attempts += 1

                correction_prompt = f"""
You are a Java 17 compiler error correction specialist.

The following Java code failed compilation.

ORIGINAL USER REQUEST:
{user_query}

GENERATED RESPONSE:
{response}

JAVA SOURCE CODE:
```java
{java_code}
```

COMPILER ERRORS:
{compilation["error"]}

TASK:
1. Correct all compilation errors.
2. Preserve the original requested functionality.
3. Check imports, variable types, method calls, and syntax.
4. Check Stream API element types and collector compatibility.
5. Prefer simple Java 17 implementations.
6. Return the complete corrected Java program.
7. Do not provide unrelated examples.
8. Put the corrected program in a single ```java code block.
9. Do not claim compilation succeeded.

Return the corrected response.
"""

                response = await self.llm_service.generate_response(
                    message=correction_prompt,
                    provider="ollama",
                    agent_name="coding",
                )

                java_code = self.java_validator.extract_java_code(
                    response
                )

                if not java_code:
                    return (
                        response
                        + "\n\nJava validation could not continue "
                        "because no Java code block was returned."
                    )

                continue

            # Step 2: Check deterministic output logic when requested.
            if check_output_logic:

                logic_validation = check_java_filter_logic(
                    user_query,
                    response,
                )

                if (
                    logic_validation.get("applicable")
                    and logic_validation.get("passed") is False
                ):

                    if (
                        logic_correction_attempts
                        >= self.max_logic_correction_attempts
                    ):
                        return (
                            response
                            + "\n\n---\n"
                            + "**Java 17 compilation:** Passed.\n"
                            + "**Output logic validation:** Failed "
                            + f"after {logic_correction_attempts} "
                            + "correction attempts.\n\n"
                            + f"Reason: {logic_validation.get('reason')}\n"
                            + f"Expected names: "
                            + f"{logic_validation.get('expected_names')}\n"
                            + f"Stated names: "
                            + f"{logic_validation.get('actual_names')}"
                        )

                    logic_correction_attempts += 1

                    logic_correction_prompt = f"""
You are a Senior Java Engineer specializing in logical
correctness and Java Stream API implementations.

Your previous Java program compiled successfully, but its
stated output did not match the requested behavior.

ORIGINAL USER REQUEST:
{user_query}

PREVIOUS RESPONSE:
{response}

DETERMINISTIC VALIDATION RESULT:
Reason: {logic_validation.get("reason")}
Expected names: {logic_validation.get("expected_names")}
Stated names: {logic_validation.get("actual_names")}

TASK:
1. Re-read the original user request carefully.
2. Trace every input record against the exact filter condition.
3. Correct the Java implementation if its logic is incorrect.
4. Correct every stated expected-output comment or explanation.
5. Ensure the expected output matches the actual behavior.
6. Pay special attention to strict comparisons:
   - Greater than means >.
   - Greater than or equal to means >=.
7. Do not include records that do not satisfy the condition.
8. Preserve the requested Java 17 implementation.
9. Return the complete corrected response.
10. Put the complete Java program in one ```java code block.
11. Do not claim that the corrected program has been compiled.

Return only the corrected response and any brief relevant explanation.
"""

                    response = await self.llm_service.generate_response(
                        message=logic_correction_prompt,
                        provider="ollama",
                        agent_name="coding",
                    )

                    java_code = self.java_validator.extract_java_code(
                        response
                    )

                    if not java_code:
                        return (
                            response
                            + "\n\nOutput logic correction could not "
                            "continue because no Java code block "
                            "was returned."
                        )

                    # Re-enter the loop to compile and validate
                    # the corrected response.
                    continue

                if logic_validation.get("applicable"):
                    return (
                        response
                        + "\n\n---\n"
                        + "**Java 17 compilation:** Passed.\n"
                        + "**Output logic validation:** Passed."
                    )

            # Compilation passed and no applicable logic failure
            # was found.
            return (
                response
                + "\n\n---\n"
                + "**Java 17 compilation:** Passed."
            )
