
import asyncio
import re
import shutil
import subprocess
import tempfile

from pathlib import Path


class JavaValidator:

    def __init__(self, timeout_seconds: int = 10):
        self.timeout_seconds = timeout_seconds
        self.javac_path = shutil.which("javac")

    @staticmethod
    def extract_java_code(response: str) -> str | None:
        """
        Extract the first Java code block from an LLM response.
        """

        pattern = r"```java\s*(.*?)```"

        match = re.search(
            pattern,
            response,
            re.DOTALL | re.IGNORECASE,
        )

        if match:
            return match.group(1).strip()

        return None

    @staticmethod
    def detect_public_class_name(source_code: str) -> str:
        """
        Detect the public top-level Java type.

        Defaults to Main when no public type is declared.
        """

        pattern = (
            r"\bpublic\s+"
            r"(?:(?:abstract|final|sealed|non-sealed)\s+)*"
            r"(?:class|interface|enum|record)\s+"
            r"([A-Za-z_$][\w$]*)"
        )

        match = re.search(pattern, source_code)

        if match:
            return match.group(1)

        return "Main"

    async def validate(self, source_code: str) -> dict:
        """
        Compile Java source code using Java 17.

        Compilation runs in a worker thread to maintain
        compatibility with Windows asyncio event loops.
        """

        if not self.javac_path:
            return {
                "success": False,
                "stage": "environment",
                "error": "Java compiler (javac) was not found.",
                "retryable": False,
            }

        if not source_code or not source_code.strip():
            return {
                "success": False,
                "stage": "validation",
                "error": "Java source code is empty.",
                "retryable": False,
            }

        class_name = self.detect_public_class_name(
            source_code
        )

        with tempfile.TemporaryDirectory(
            prefix="agent_java_"
        ) as temp_dir:

            source_path = Path(temp_dir) / f"{class_name}.java"

            source_path.write_text(
                source_code,
                encoding="utf-8",
            )

            try:
                process = await asyncio.to_thread(
                    subprocess.run,
                    [
                        self.javac_path,
                        "--release",
                        "17",
                        str(source_path),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=temp_dir,
                    timeout=self.timeout_seconds,
                    check=False,
                )

                compiler_output = process.stdout or ""
                compiler_error = (
                    process.stderr or ""
                ).strip()

                if process.returncode == 0:
                    return {
                        "success": True,
                        "stage": "compilation",
                        "message": (
                            "Java 17 compilation successful."
                        ),
                        "class_name": class_name,
                        "compiler_output": compiler_output,
                        "retryable": False,
                    }

                return {
                    "success": False,
                    "stage": "compilation",
                    "error": compiler_error,
                    "class_name": class_name,
                    "retryable": True,
                }

            except subprocess.TimeoutExpired:
                return {
                    "success": False,
                    "stage": "compilation",
                    "error": "Java compilation timed out.",
                    "retryable": True,
                }

            except OSError as exc:
                return {
                    "success": False,
                    "stage": "environment",
                    "error": (
                        f"Java compiler execution failed: {exc}"
                    ),
                    "retryable": False,
                }
