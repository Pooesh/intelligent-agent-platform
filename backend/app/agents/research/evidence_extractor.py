
import re
import unicodedata
from collections import defaultdict
from urllib.parse import urlparse

from app.core.logging import get_logger


logger = get_logger(__name__)


class EvidenceExtractor:
    """Deterministic evidence extractor for official framework documentation."""

    MAX_SENTENCES_PER_SOURCE = 100
    MAX_CANDIDATES_PER_FRAMEWORK = 80
    MAX_EVIDENCE_PER_SOURCE = 2
    MAX_EVIDENCE_PER_FRAMEWORK = 9
    MAX_EVIDENCE_PER_FEATURE = 2
    MIN_SENTENCE_WORDS = 8
    MAX_SENTENCE_LENGTH = 650
    NEAR_DUPLICATE_THRESHOLD = 0.78

    FRAMEWORKS = ("LangGraph", "CrewAI", "AutoGen")

    FEATURE_KEYWORDS = {
        "Architecture": (
            "architecture", "architectural", "graph-based", "graph structure",
            "framework design", "runtime architecture",
            "event-driven architecture", "event-driven programming framework",
            "system design",
        ),
        "Agents": (
            "agent", "agents", "specialized agent", "specialized agents",
            "agent definition", "agent configuration",
        ),
        "StateGraph": (
            "stategraph", "state graph",
        ),
        "State management": (
            "shared state", "graph state", "state schema", "state management",
            "state object", "state transition", "state transitions",
        ),
        "Nodes": ("node", "nodes", "conditional node", "conditional nodes"),
        "Edges": ("edge", "edges", "conditional edge", "conditional edges"),
        "Workflow execution": (
            "workflow", "workflows", "workflow execution",
            "workflow orchestration", "execution flow", "orchestration",
            "entrypoint", "event-driven workflow",
        ),
        "Persistence": (
            "persistence", "checkpoint", "checkpointer", "durable execution",
            "persist state", "persisted state", "resume execution",
            "long-running execution",
        ),
        "Memory": (
            "memory", "long-term memory", "short-term memory", "shared memory",
            "conversation memory",
        ),
        "Tool integration": (
            "tool integration", "tool calling", "tool calls", "tool execution",
            "tools", "custom tool", "custom tools",
        ),
        "Multi-agent collaboration": (
            "multi-agent", "multi agent", "agent collaboration",
            "agent communication", "multiple agents", "agents communicate",
            "agent teams", "agent team",
        ),
        "Streaming": (
            "streaming", "stream", "event stream", "stream tokens",
            "streaming tokens", "stream events", "streaming events",
        ),
        "Human-in-the-loop": (
            "human-in-the-loop", "human in the loop", "human approval",
            "human review", "human feedback", "human intervention",
            "manual approval", "pause for human", "resume after human",
        ),
        "Communication": (
            "message passing", "messages between agents", "agent communication",
            "communication between agents", "conversation history",
            "message history",
        ),
        "Use cases": (
            "use case", "use cases", "when to use", "designed for",
            "suitable for", "ideal for", "customer support", "research assistant",
            "code generation", "data analysis", "document processing",
            "content generation", "automated research", "question answering",
            "recommendation system", "recommendation systems", "customer service",
            "financial analysis", "report generation", "conversational assistant",
            "conversational assistants", "exploratory data analysis",
            "structured content generation", "multi-stage document processing",
        ),
    }

    ARCHITECTURE_FEATURES = {
        "Architecture", "StateGraph", "Agents", "State management", "Nodes",
        "Edges", "Workflow execution", "Multi-agent collaboration",
        "Communication",
    }

    CAPABILITY_FEATURES = {
        "Persistence", "Memory", "Tool integration", "Streaming",
        "Human-in-the-loop",
    }

    FEATURE_PRIORITY = {
        "Architecture": 12, "StateGraph": 12, "State management": 12,
        "Multi-agent collaboration": 11, "Workflow execution": 11,
        "Persistence": 10, "Memory": 10, "Tool integration": 10,
        "Human-in-the-loop": 10, "Agents": 9, "Nodes": 9, "Edges": 9,
        "Streaming": 9, "Communication": 9, "Use cases": 12,
    }

    ACTION_TERMS = (
        "provides", "provide", "supports", "support", "enables", "enable",
        "allows", "allow", "uses", "use", "creates", "defines", "executes",
        "runs", "manages", "stores", "saves", "resumes", "coordinates",
        "connects", "invokes", "routes", "combines", "integrates", "maintains",
        "builds", "implements", "exposes", "handles", "persists", "streams",
        "delegates", "communicates", "orchestrates", "inherits", "retrieves",
        "recalls", "transfers", "updates", "sends", "receives", "starts",
        "triggers", "interrupts",
    )

    TECHNICAL_TERMS = (
        "agent", "agents", "graph", "stategraph", "node", "nodes", "edge",
        "edges", "state", "workflow", "workflows", "tool", "tools", "memory",
        "checkpoint", "checkpointer", "persistence", "streaming", "execution",
        "orchestration", "message", "messages", "task", "tasks", "model",
        "models", "api", "runtime", "crew", "crews", "flow", "flows", "team",
        "teams", "entrypoint", "subgraph", "subgraphs", "event-driven",
    )

    GENERIC_OPENINGS = (
        "introduction", "overview", "in this guide", "this guide", "this page",
        "this section", "this documentation", "this document",
        "what you can build", "learn how to", "get started", "welcome to",
        "in this tutorial", "the following sections", "this article",
    )

    REJECT_PHRASES = (
        "repository has been archived", "this repository is archived",
        "no longer maintained", "encouraged to migrate", "recommended to migrate",
        "migrate to microsoft agent framework", "new users should start with",
        "contributing to", "how to contribute", "report a bug", "open an issue",
        "submit a pull request", "sign in to github", "sign up for github",
        "copilot ai coding agent", "github copilot", "trusted by companies",
        "shaping the future", "get started today", "join our community",
        "star us on github", "deploy at your own risk", "use at your own risk",
        "not intended for production", "security warning",
        "security considerations", "production security",
        "baseline practices are encouraged", "for security reasons",
        "we recommend using docker",
    )

    REJECT_PREFIXES = (
        "fix:", "solution:", "note:", "warning:", "important:", "tip:",
        "example:", "for example:", "introduction:", "overview:",
        "multiple calls", "troubleshooting:", "migration:",
    )

    INSTALLATION_SIGNALS = (
        "install the", "installation instructions", "run the following command",
        "execute the following command", "npm install", "pip install", "npx ",
        "git clone", "create an account", "sign up for",
        "configure your environment", "set up your environment",
        "coding-agent skills", "coding agent skills", "first install",
        "before installing",
    )

    USE_CASE_SIGNALS = (
        "customer support", "customer service", "research assistant",
        "automated research", "code generation", "software development",
        "data analysis", "exploratory data analysis", "document processing",
        "multi-stage document processing", "content generation",
        "structured content generation", "question answering",
        "recommendation system", "recommendation systems",
        "financial analysis", "report generation", "conversational assistant",
        "conversational assistants", "planning and execution",
        "exploratory analysis", "market research", "data extraction",
        "document summarization",
    )

    INCOMPLETE_ENDINGS = (
        "which enables", "which allows", "which supports", "which provides",
        "that enables", "that allows", "that supports", "that provides",
        "including", "such as", "for example", "because", "therefore", "and",
        "or", "but", "with", "by", "to", "of", "for", "from", "in", "on",
        "at", "the", "a", "an", "is", "are", "was", "were",
    )

    INCOMPLETE_OPENINGS = (
        "which ", "that ", "and ", "or ", "but ", "because ", "therefore ",
        "including ", "such as ", "for example ",
    )

    GENERIC_CLAIM_PHRASES = (
        "provide the scaffolding", "provides the scaffolding", "work within",
        "building blocks for your ai", "powerful tools for building",
        "everything you need to build", "make it easy to build",
    )

    SERIALIZED_CODE_MARKERS = (
        "_jsxs(", "_jsx(", "_components.", "className=", "children:",
        "useState(", "useEffect(", "createElement(", "React.createElement",
        "export default", "function ", "=> {", "=>{",
    )

    def __init__(self):
        pass

    @staticmethod
    def _normalize_text(text: str) -> str:
        if not isinstance(text, str):
            return ""
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def _canonicalize_for_match(text: str) -> str:
        """Remove Markdown presentation syntax without paraphrasing wording."""
        if not isinstance(text, str):
            return ""
        text = (
            text
            .replace("\\r\\n", " ")
            .replace("\\n", " ")
            .replace("\\r", " ")
            .replace("\\t", " ")
        )
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
        text = re.sub(
            r"\[([^\]]+)\]\((?:https?://|/|#)[^)]*\)",
            r"\1",
            text,
        )
        text = re.sub(r"`+", "", text)
        text = re.sub(r"\*\*|__", "", text)
        text = re.sub(r"(?<!\w)[*_](?!\w)", "", text)
        text = re.sub(r"~~", "", text)
        return re.sub(r"\s+", " ", text).strip().lower()

    @staticmethod
    def _normalize_url(url: str) -> str | None:
        if not isinstance(url, str) or not url.strip():
            return None
        try:
            parsed = urlparse(url.strip())
            if parsed.scheme.lower() != "https" or not parsed.hostname:
                return None
            hostname = parsed.hostname.lower()
            path = re.sub(r"/{2,}", "/", parsed.path)
            path = path.rstrip("/") or "/"
            return f"https://{hostname}{path}"
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _canonical_source_key(url: str) -> str | None:
        normalized = EvidenceExtractor._normalize_url(url)
        if not normalized:
            return None
        parsed = urlparse(normalized)
        path = re.sub(
            r"^/v\d+(?:\.\d+){0,2}(?=/)",
            "",
            parsed.path,
            flags=re.IGNORECASE,
        )
        return f"{parsed.hostname.lower()}{path.rstrip('/') or '/'}"

    OFFICIAL_REPOSITORIES = {
        ("langchain-ai", "langgraph"): "LangGraph",
        ("crewaiinc", "crewai"): "CrewAI",
        ("microsoft", "autogen"): "AutoGen",
    }

    ARCHIVE_INDICATORS = (
        "this repository has been archived",
        "repository is archived",
        "autogen is now archived",
        "no longer maintained by microsoft",
    )

    @classmethod
    def resolve_official_framework(cls, url: str) -> str | None:
        """
        Resolve the framework for an official documentation or GitHub source URL.

        Single canonical validation rule shared by ResearchAgent and EvidenceExtractor:
        - Requires HTTPS with a valid hostname.
        - LangGraph: docs.langchain.com/oss/(python|javascript)/langgraph/...
        - CrewAI: docs.crewai.com/...
        - AutoGen: microsoft.github.io/autogen/... (excluding legacy 0.2)
        - Rejects migration pages on official doc hosts.
        - GitHub: exact official repo root or top-level README blob
          (/owner/repo or /owner/repo/blob/<ref>/readme[.md|.rst|.txt]).
        """
        if not isinstance(url, str) or not url.strip():
            return None

        try:
            parsed = urlparse(url.strip())
            if parsed.scheme.lower() != "https" or not parsed.hostname:
                return None

            hostname = parsed.hostname.lower()
            path_segments = [
                segment.lower()
                for segment in parsed.path.split("/")
                if segment
            ]

            def has_migration_segment(segments: list[str]) -> bool:
                return any(
                    seg in {"migration", "migrations", "migrating-from"}
                    or seg.startswith("migrating-from-")
                    for seg in segments
                )

            if hostname == "github.com":
                if len(path_segments) < 2:
                    return None

                framework = cls.OFFICIAL_REPOSITORIES.get(
                    (path_segments[0], path_segments[1])
                )
                if not framework:
                    return None

                if len(path_segments) == 2:
                    return framework

                if (
                    len(path_segments) == 5
                    and path_segments[2] == "blob"
                    and re.fullmatch(
                        r"readme(?:\.(?:md|rst|txt))?",
                        path_segments[4],
                    )
                ):
                    return framework

                return None

            if hostname == "docs.langchain.com":
                if has_migration_segment(path_segments):
                    return None

                valid_prefixes = (
                    ("oss", "python", "langgraph"),
                    ("oss", "javascript", "langgraph"),
                )
                if any(
                    tuple(path_segments[:len(prefix)]) == prefix
                    for prefix in valid_prefixes
                ):
                    return "LangGraph"
                return None

            if hostname == "docs.crewai.com":
                if has_migration_segment(path_segments):
                    return None
                return "CrewAI"

            if (
                hostname == "microsoft.github.io"
                and path_segments
                and path_segments[0] == "autogen"
            ):
                if "0.2" in path_segments or has_migration_segment(path_segments):
                    return None
                return "AutoGen"

            return None
        except (TypeError, ValueError):
            return None

    @classmethod
    def _get_framework(cls, result: dict) -> str | None:
        if not isinstance(result, dict):
            return None

        resolved = cls.resolve_official_framework(result.get("url", ""))
        declared = result.get("framework")
        if declared in cls.FRAMEWORKS and resolved and declared != resolved:
            return None
        return resolved

    @classmethod
    def _remove_markdown_noise(cls, content: str) -> str:
        if not isinstance(content, str):
            return ""
        content = (
            content
            .replace("\\r\\n", "\n")
            .replace("\\n", "\n")
            .replace("\\r", "\n")
            .replace("\\t", " ")
        )
        content = content.replace("\r\n", "\n").replace("\r", "\n")

        # Remove fenced code blocks.
        content = re.sub(
            r"(?ms)^[ \t]*(?P<fence>`{3,}|~{3,})[^\n]*\n.*?^[ \t]*(?P=fence)[ \t]*$",
            " ",
            content,
        )

        # Remove HTML code, script, style and media blocks.
        content = re.sub(
            r"<(?:pre|code|script|style)\b[^>]*>.*?</(?:pre|code|script|style)>",
            " ",
            content,
            flags=re.IGNORECASE | re.DOTALL,
        )
        content = re.sub(
            r"<(?:img|video|audio)\b[^>]*>",
            " ",
            content,
            flags=re.IGNORECASE,
        )
        content = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", content)
        content = re.sub(
            r"\[([^\]]+)\]\((?:https?://|/|#)[^)]*\)",
            r"\1",
            content,
        )

        cleaned_lines = []
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith(("```", "~~~")):
                continue
            if re.match(r"^#{1,6}\s+", stripped):
                continue
            if stripped.startswith(("import ", "from ", "export ")):
                continue
            if re.match(r"^\|?[\s:|-]+\|?$", stripped):
                continue
            if stripped.startswith(("<", "{", "}", "</")):
                continue

            # Reject contaminated crawler lines rather than reconstructing prose.
            if any(marker in stripped for marker in cls.SERIALIZED_CODE_MARKERS):
                continue
            if re.search(r"\b(?:_jsxs|_jsx)\s*\(", stripped):
                continue
            if re.search(r"\b(?:const|let|var)\s+\w+\s*=", stripped):
                continue

            stripped = re.sub(r"^[>*\-\s]+", "", stripped)
            stripped = re.sub(r"^\d+[.)]\s+", "", stripped)
            stripped = re.sub(r"`+", "", stripped)
            stripped = re.sub(r"\*\*|__", "", stripped)
            stripped = re.sub(r"~~", "", stripped)
            cleaned_lines.append(stripped)

        return "\n".join(cleaned_lines)

    ABBREVIATIONS = frozenset({
        "vs", "v", "cf", "fig", "figs", "eq", "eqs", "sec", "secs", "ch",
        "vol", "vols", "no", "nos", "ref", "refs", "dr", "mr", "mrs", "ms",
        "prof", "sr", "jr", "inc", "ltd", "corp", "co", "st", "approx", "ca",
        "est", "jan", "feb", "mar", "apr", "aug", "sep", "sept", "oct",
        "nov", "dec", "dept", "esp", "viz", "eg", "ie",
    })

    STRONG_FOREIGN_WORDS = frozenset({
        # French
        "avec", "dans", "cette", "sont", "nous", "vous", "leur", "leurs",
        "donc", "alors", "aussi", "très", "être", "avoir", "peut", "peuvent",
        "permet", "permettent", "chaque", "plusieurs", "système", "systèmes",
        "données", "tâches", "outils", "fonctionnalités", "utilisation",
        # Spanish
        "desde", "hacia", "porque", "también", "además", "cuando", "donde",
        "tiene", "tienen", "puede", "pueden", "permite", "permiten",
        "mediante", "través", "múltiples", "agentes", "flujos", "trabajo",
        "estado", "herramientas", "ejecución", "aplicaciones", "arquitectura",
        # German
        "und", "oder", "nicht", "auch", "aber", "wenn", "weil", "dass",
        "eine", "einen", "einem", "einer", "eines", "für", "über", "unter",
        "durch", "zwischen", "wird", "werden", "wurde", "wurden", "sind",
        "kann", "können", "ermöglicht", "unterstützt", "bereitstellt",
        "mehrere", "zustandsbehaftete", "werkzeuge", "anwendungen", "architektur",
        # Portuguese
        "não", "são", "está", "estão", "pelo", "pela", "pelos", "pelas",
        "através", "suporta", "fluxos", "ferramentas", "aplicações",
        # Italian
        "questa", "questo", "questi", "queste", "attraverso", "anche",
        "perché", "può", "possono", "strumenti", "flussi", "lavoro",
        # Dutch
        "voor", "door", "naar", "zijn", "wordt", "worden", "kunnen",
        "ondersteunt", "meerdere", "tussen", "omdat", "wanneer",
        # Indonesian / Malay
        "untuk", "dengan", "adalah", "dapat", "mendukung", "menggunakan",
        "sebagai", "dalam", "pada", "atau", "alur", "kerja",
    })

    AMBIGUOUS_FOREIGN_WORDS = frozenset({
        "pour", "para", "pero", "les", "des", "une", "los", "las", "una",
        "del", "con", "sur", "mais", "como", "sono", "van", "het", "een",
        "yang", "agen", "mit", "von", "der", "die", "das", "che", "per",
    })

    ENGLISH_STOPWORDS = frozenset({
        "a", "an", "the", "and", "or", "but", "if", "because", "as", "while",
        "is", "are", "was", "were", "be", "been", "being", "have", "has",
        "had", "do", "does", "did", "will", "would", "can", "could", "may",
        "might", "should", "must", "to", "of", "in", "on", "at", "by", "from",
        "for", "with", "about", "into", "through", "across", "within",
        "without", "during", "between", "using", "via", "that", "this",
        "these", "those", "which", "who", "what", "when", "where", "how",
        "it", "its", "they", "their", "them", "we", "our", "you", "your",
    })

    @classmethod
    def is_english_text(cls, text: str) -> bool:
        """Return True only when text is English without mixed-language segments."""
        if not isinstance(text, str) or not text.strip():
            return False

        cleaned = re.sub(r"https?://\S+", " ", text).strip()
        if not cleaned:
            return False

        ascii_letters = 0
        non_ascii_latin = 0
        non_latin_letters = 0

        for ch in cleaned:
            if not ch.isalpha():
                continue
            if ("a" <= ch <= "z") or ("A" <= ch <= "Z"):
                ascii_letters += 1
                continue
            if ch == "\u00b5":  # MICRO SIGN in units like µs
                continue

            name = unicodedata.name(ch, "")
            if "LATIN" in name:
                non_ascii_latin += 1
            else:
                non_latin_letters += 1

        if non_latin_letters > 0 or ascii_letters == 0:
            return False

        if non_ascii_latin >= 2:
            return False

        lowered = cleaned.lower()
        if re.search(
            r"(?:^|[\s(\[\"'])(?:l|d|qu|n|c|j)'[a-z\u00e0-\u00ff]{2,}",
            lowered,
        ):
            return False

        words = re.findall(
            r"(?<![a-zA-Z\u00c0-\u00ff0-9_-])[a-zA-Z\u00c0-\u00ff]+"
            r"(?:-[a-zA-Z\u00c0-\u00ff]+)*(?![a-zA-Z\u00c0-\u00ff0-9_-])",
            lowered,
        )
        if not words:
            return False

        strong_hits = sum(1 for word in words if word in cls.STRONG_FOREIGN_WORDS)
        if strong_hits >= 1:
            return False

        ambiguous_hits = sum(
            1 for word in words if word in cls.AMBIGUOUS_FOREIGN_WORDS
        )
        if ambiguous_hits >= 2:
            return False

        if non_ascii_latin >= 1 and ambiguous_hits >= 1:
            return False

        if len(words) >= 8:
            english_anchor_hits = sum(
                1 for word in words if word in cls.ENGLISH_STOPWORDS
            )
            if english_anchor_hits == 0 and not cls._has_action(cleaned):
                return False

        return True

    @classmethod
    def _is_sentence_boundary(
        cls,
        line: str,
        segment_start: int,
        punct_start: int,
        punct_and_closers: str,
        next_start: int,
    ) -> bool:
        """Determine whether punctuation followed by whitespace ends a sentence."""
        if punct_and_closers[0] in ("!", "?"):
            return True

        # Treat ellipses ("...") as a break between truncated fragments.
        if punct_and_closers.startswith(".."):
            return True

        # Period followed by closing quotes or brackets (e.g., '." ' or '.) ')
        # ends the quoted/parenthetical sentence unless it was an abbreviation.
        has_closers = len(punct_and_closers) > 1
        current_prefix = line[segment_start:punct_start]

        if not has_closers:
            # Numbered list marker at start of current segment, e.g. "1. LangGraph..."
            if re.fullmatch(r"[>*\-\s]*\d{1,2}", current_prefix):
                return False

            prefix_with_dot = line[segment_start:punct_start + 1]
            # Multi-dot abbreviations / initialisms such as e.g., i.e., U.S., Ph.D.
            if re.search(
                r"(?:^|[\s(\[\"'])(?:[A-Za-z]\.){2,}$",
                prefix_with_dot,
            ):
                return False

            # Consecutive single-letter initials such as "J. R. Smith".
            if (
                re.search(r"(?:^|[\s(\[\"'])[A-Z]$", current_prefix)
                and re.match(r"^[A-Z]\.", line[next_start:])
            ):
                return False

            # "et al."
            if re.search(
                r"(?:^|[\s(\[\"'])et\s+al$",
                current_prefix,
                re.IGNORECASE,
            ):
                return False

            abbr_match = re.search(
                r"(?:^|[\s(\[\"'/])([A-Za-z]+)$",
                current_prefix,
            )
            if abbr_match and abbr_match.group(1).lower() in cls.ABBREVIATIONS:
                return False

        return True

    @classmethod
    def _split_sentences(cls, content: str) -> list[str]:
        if not isinstance(content, str) or not content.strip():
            return []

        sentences = []
        boundary_pattern = re.compile(
            r'([.!?]+["\'\)\]]*)(\s+)(?=["\'\(\[]?[A-Z0-9])'
        )

        for line in content.splitlines():
            line = line.strip()
            if not line:
                continue

            parts = []
            segment_start = 0

            for match in boundary_pattern.finditer(line):
                punct_start = match.start(1)
                punct_and_closers = match.group(1)
                split_pos = match.end(1)
                next_start = match.end(2)

                if cls._is_sentence_boundary(
                    line=line,
                    segment_start=segment_start,
                    punct_start=punct_start,
                    punct_and_closers=punct_and_closers,
                    next_start=next_start,
                ):
                    parts.append(line[segment_start:split_pos])
                    segment_start = next_start

            parts.append(line[segment_start:])

            for part in parts:
                sentence = re.sub(r"^[>*\-\s]+", "", part.strip())
                sentence = re.sub(r"^\d{1,2}[.)]\s+", "", sentence)
                sentence = re.sub(r"\s+", " ", sentence).strip()
                if sentence:
                    sentences.append(sentence)

        return sentences

    @staticmethod
    def _contains_phrase(text: str, phrases: tuple) -> bool:
        text = text.lower()
        for phrase in phrases:
            pattern = (
                r"(?<![a-z0-9])"
                + re.escape(phrase.lower()).replace(r"\ ", r"\s+")
                + r"(?![a-z0-9])"
            )
            if re.search(pattern, text):
                return True
        return False

    @classmethod
    def _has_suspicious_concatenation(cls, sentence: str) -> bool:
        """Detect crawler joins such as 'automaticallyWhen'."""
        text = sentence
        for known_name in (
            "LangGraph",
            "AutoGen",
            "CrewAI",
            "JavaScript",
            "TypeScript",
            "StateGraph",
            "MessageGraph",
            "AgentChat",
            "LangChain",
            "LangSmith",
            "GitHub",
            "FastAPI",
        ):
            text = text.replace(known_name, " ")
        return bool(re.search(r"(?<=[a-z])(?=[A-Z][a-z]{2,}\b)", text))

    @classmethod
    def _is_incomplete_sentence(cls, sentence: str) -> bool:
        lowered = sentence.strip().lower()
        if not lowered or lowered.endswith((":", ";", ",", "—", "-", "...")):
            return True
        if any(
            lowered.endswith(" " + ending) or lowered == ending
            for ending in cls.INCOMPLETE_ENDINGS
        ):
            return True
        if lowered.startswith(cls.INCOMPLETE_OPENINGS):
            return True
        if re.search(
            r"\b(?:which|that)\s+(?:enables|allows|supports|provides|helps|lets)$",
            lowered,
        ):
            return True
        return False

    @classmethod
    def _is_generic_or_noise(
        cls, sentence: str, allow_short_use_case: bool = False
    ) -> bool:
        text = sentence.strip()
        lowered = text.lower()
        if len(text) > cls.MAX_SENTENCE_LENGTH:
            return True

        words = re.findall(r"\b[\w'-]+\b", text)
        if len(words) < cls.MIN_SENTENCE_WORDS:
            if not (
                allow_short_use_case and cls._is_concrete_use_case(text)
            ):
                return True

        if (
            cls._is_incomplete_sentence(text)
            or cls._has_suspicious_concatenation(text)
        ):
            return True

        if any(marker in text for marker in cls.SERIALIZED_CODE_MARKERS):
            return True
        if any(lowered.startswith(prefix) for prefix in cls.REJECT_PREFIXES):
            return True
        if cls._contains_phrase(lowered, cls.REJECT_PHRASES):
            return True
        if cls._contains_phrase(lowered, cls.GENERIC_OPENINGS):
            return True
        if cls._contains_phrase(lowered, cls.INSTALLATION_SIGNALS):
            return True
        if cls._contains_phrase(lowered, cls.GENERIC_CLAIM_PHRASES):
            return True
        if re.search(
            r"\b(?:click here|read more|learn more|see below)\b",
            lowered,
        ):
            return True
        if re.search(
            r"\b(?:copyright|all rights reserved|last updated)\b",
            lowered,
        ):
            return True
        if re.search(
            r"\b(?:npm install|pip install|git clone|curl https?://)\b",
            lowered,
        ):
            return True
        if re.search(r"\b(?:localhost|127\.0\.0\.1):\d+\b", lowered):
            return True
        if re.search(r"</?[A-Z][A-Za-z0-9]*\s", text):
            return True
        if re.match(r"^(?:chapter|section|part)\s+\d+\b", lowered):
            return True
        if re.match(r"^[A-Z][A-Za-z0-9 /_\-]{1,28}:\s+[A-Z]", text):
            return True
        if re.search(
            r"\b(?:introduces|introduction to|overview of)\b",
            lowered,
        ) and not re.search(
            r"\b(?:architecture|runtime|state|agent|workflow|tool|memory)\b",
            lowered,
        ):
            return True
        if re.search(
            r"\b(?:should|must|recommended|encouraged)\b",
            lowered,
        ) and re.search(
            r"\b(?:docker|production deployment|security practices|security measures|container environment)\b",
            lowered,
        ):
            return True
        if "autogen studio" in lowered and re.search(
            r"\b(?:user interface|low-code interface|configuration of all core components|visual interface)\b",
            lowered,
        ):
            return True

        return False

    @classmethod
    def _has_technical_content(cls, sentence: str) -> bool:
        return cls._contains_phrase(sentence, cls.TECHNICAL_TERMS)

    @classmethod
    def _has_action(cls, sentence: str) -> bool:
        return cls._contains_phrase(sentence, cls.ACTION_TERMS)

    @classmethod
    def _is_concrete_use_case(cls, sentence: str) -> bool:
        lowered = sentence.lower().strip()
        return (
            cls._contains_phrase(lowered, cls.USE_CASE_SIGNALS)
            and len(re.findall(r"\b[a-z0-9]+\b", lowered)) >= 2
        )

    @staticmethod
    def _is_keyword_negated(text: str, match_start: int) -> bool:
        """Return True if a matched keyword is directly negated in its clause."""
        prefix = text[:match_start]
        clause = re.split(r"[.;,:()\[\]]", prefix)[-1]
        return bool(
            re.search(
                r"\b(?:not(?!\s+only)|no|never|without|cannot|can't|cant|"
                r"doesn't|doesnt|does\s+not|don't|dont|do\s+not|"
                r"isn't|isnt|is\s+not|aren't|arent|are\s+not|"
                r"won't|wont|will\s+not|lacks?|missing|omits?)\b"
                r"(?:\s+[\w'-]+){0,4}\s*$",
                clause,
            )
        )

    @classmethod
    def _contains_unnegated_phrase(cls, text: str, phrases: tuple) -> bool:
        lowered = text.lower()
        for phrase in phrases:
            pattern = (
                r"(?<![a-z0-9])"
                + re.escape(phrase.lower()).replace(r"\ ", r"\s+")
                + r"(?![a-z0-9])"
            )
            for match in re.finditer(pattern, lowered):
                if not cls._is_keyword_negated(lowered, match.start()):
                    return True
        return False

    @classmethod
    def _infer_features(cls, sentence: str) -> list[str]:
        """Return all features legitimately supported by a sentence."""
        lowered = sentence.lower()
        matches: list[tuple[int, str]] = []

        has_use_case = cls._contains_unnegated_phrase(
            lowered, cls.USE_CASE_SIGNALS
        ) and len(re.findall(r"\b[a-z0-9]+\b", lowered)) >= 2

        hitl_phrases = (
            "human-in-the-loop", "human in the loop", "human approval",
            "human review", "human feedback", "human intervention",
            "manual approval", "pause for human", "resume after human",
        )
        has_hitl = cls._contains_unnegated_phrase(lowered, hitl_phrases)

        for feature, keywords in cls.FEATURE_KEYWORDS.items():
            if feature == "Use cases":
                continue
            matching = [
                keyword for keyword in keywords
                if cls._contains_unnegated_phrase(lowered, (keyword,))
            ]
            if matching:
                specificity = max(len(keyword.split()) for keyword in matching)
                score = specificity * 3 + cls.FEATURE_PRIORITY.get(feature, 1)
                matches.append((score, feature))

        matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
        ordered = [feature for _, feature in matches]

        if has_hitl:
            if "Human-in-the-loop" in ordered:
                ordered.remove("Human-in-the-loop")
            ordered.insert(0, "Human-in-the-loop")

        if has_use_case:
            ordered.insert(0, "Use cases")

        return ordered

    @classmethod
    def _infer_feature(cls, sentence: str) -> str | None:
        features = cls._infer_features(sentence)
        return features[0] if features else None

    REQUESTED_FEATURE_KEYWORDS = {
        "Architecture": (
            "architecture", "architectures", "architectural", "graph-based",
            "graph structure", "components", "building blocks",
        ),
        "StateGraph": ("stategraph", "state graph"),
        "Nodes": ("node", "nodes"),
        "Edges": ("edge", "edges", "conditional edge"),
        "State management": (
            "shared state", "graph state", "state schema", "state management",
            "state object",
        ),
        "Persistence": (
            "persistence", "checkpoint", "checkpointer", "durable execution",
            "save and resume",
        ),
        "Memory": ("memory", "long-term memory", "short-term memory"),
        "Tool integration": (
            "tool", "tools", "tool calling", "tool integration",
        ),
        "Multi-agent collaboration": (
            "multi-agent", "multi agent", "agent collaboration",
            "agent communication",
        ),
        "Streaming": ("streaming", "stream", "event stream"),
        "Human-in-the-loop": (
            "human-in-the-loop", "human in the loop", "human intervention",
            "human review", "human approval",
        ),
        "Workflow execution": (
            "workflow", "workflows", "execution flow", "orchestration",
        ),
        "Use cases": (
            "use case", "use cases", "applications", "application",
            "when to use",
        ),
    }

    @classmethod
    def _query_requested_features(cls, user_query: str) -> list[str]:
        """Extract specific requested features/topics from the user query."""
        if not isinstance(user_query, str) or not user_query.strip():
            return []
        query = user_query.lower()
        return [
            feature
            for feature, keywords in cls.REQUESTED_FEATURE_KEYWORDS.items()
            if cls._contains_phrase(query, keywords)
        ]

    @staticmethod
    def _query_topic_groups(user_query: str) -> list[str]:
        query = user_query.lower()
        groups = []

        if EvidenceExtractor._contains_phrase(
            query,
            (
                "architecture", "architectures", "architectural", "components",
                "building blocks", "graph structure",
            ),
        ):
            groups.append("architecture")

        if EvidenceExtractor._contains_phrase(
            query,
            ("features", "feature", "capabilities", "functionality"),
        ):
            groups.append("features")

        if EvidenceExtractor._contains_phrase(
            query,
            ("use case", "use cases", "applications", "application", "when to use"),
        ):
            groups.append("use_cases")

        return groups or ["architecture", "features", "use_cases"]

    @classmethod
    def _feature_group(cls, feature: str) -> str:
        if feature == "Use cases":
            return "use_cases"
        if feature in cls.ARCHITECTURE_FEATURES:
            return "architecture"
        if feature in cls.CAPABILITY_FEATURES:
            return "features"
        return "features"

    @classmethod
    def _is_useful_candidate(
        cls, sentence: str, feature: str | None
    ) -> bool:
        if not feature:
            return False

        if not cls.is_english_text(sentence):
            return False

        if cls._is_generic_or_noise(
            sentence,
            allow_short_use_case=(feature == "Use cases"),
        ):
            return False

        if feature == "Use cases":
            return cls._is_concrete_use_case(sentence)

        if (
            not cls._has_technical_content(sentence)
            or not cls._has_action(sentence)
        ):
            return False

        if re.search(
            r"\b(?:powerful|revolutionary|seamless|cutting-edge|best-in-class|next-generation|easy-to-use)\b",
            sentence.lower(),
        ):
            return False

        return True

    @staticmethod
    def _query_terms(user_query: str) -> set[str]:
        ignored = {
            "compare", "comparison", "framework", "frameworks", "architecture",
            "architectures", "features", "feature", "use", "uses", "using",
            "cases", "case", "between", "and", "the", "for", "with", "from",
            "about", "what", "how", "why", "which", "their", "its",
            "langgraph", "crewai", "autogen",
        }
        terms = re.findall(r"\b[a-z][a-z0-9_-]{2,}\b", user_query.lower())
        return {term for term in terms if term not in ignored}

    @classmethod
    def _candidate_score(
        cls,
        sentence: str,
        feature: str,
        user_query: str,
        requested_features: set[str] | None = None,
        matched_features: list[str] | None = None,
    ) -> int:
        lowered = sentence.lower()
        score = cls.FEATURE_PRIORITY.get(feature, 1) * 2
        all_features = matched_features or [feature]

        if requested_features:
            if feature in requested_features:
                score += 12
            elif any(f in requested_features for f in all_features):
                score += 10
            extra_requested = sum(
                1 for f in all_features if f != feature and f in requested_features
            )
            score += min(extra_requested, 3) * 3

        if cls._has_action(sentence):
            score += 5
        if cls._has_technical_content(sentence):
            score += 4

        words = re.findall(r"\b[a-z0-9_-]+\b", lowered)
        if 14 <= len(words) <= 42:
            score += 4
        elif len(words) > 55:
            score -= 3

        if feature == "Use cases" and 2 <= len(words) <= 8:
            score += 3

        for term in cls._query_terms(user_query):
            if re.search(
                r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])",
                lowered,
            ):
                score += 2

        if re.search(r"\b(?:for example|such as|including)\b", lowered):
            score += 2

        return score

    STOPWORDS = {
        "a", "an", "the", "and", "or", "for", "to", "of", "in", "on", "at",
        "by", "from", "as", "is", "are", "was", "were", "be", "been", "being",
        "that", "this", "these", "those", "it", "its", "can", "could", "may",
        "might", "will", "would", "should", "into", "across", "through",
        "during", "between", "with", "using", "via",
    }

    NEGATION_TERMS = {
        "not", "no", "never", "without", "cannot", "cant", "doesn", "doesnt",
        "don", "dont", "isn", "isnt", "aren", "arent", "won", "wont",
    }

    @classmethod
    def _content_tokens(cls, text: str) -> list[str]:
        tokens = re.findall(
            r"\b[a-z0-9]+(?:-[a-z0-9]+)*\b",
            text.lower(),
        )
        return [token for token in tokens if token not in cls.STOPWORDS]

    @staticmethod
    def _token_stem(token: str) -> str:
        if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
            return token[:-1]
        return token

    @classmethod
    def _similarity(cls, first: str, second: str) -> float:
        first_words = set(cls._content_tokens(first))
        second_words = set(cls._content_tokens(second))

        if not first_words or not second_words:
            return 0.0

        return len(first_words & second_words) / len(first_words | second_words)

    @classmethod
    def _has_substantive_difference(cls, first: str, second: str) -> bool:
        """
        Return True when two sentences differ on polarity, numeric values,
        or distinct technical qualifiers on both sides.
        """
        first_all = set(
            re.findall(r"\b[a-z0-9]+(?:-[a-z0-9]+)*\b", first.lower())
        )
        second_all = set(
            re.findall(r"\b[a-z0-9]+(?:-[a-z0-9]+)*\b", second.lower())
        )

        if (first_all & cls.NEGATION_TERMS) != (second_all & cls.NEGATION_TERMS):
            return True

        first_nums = {t for t in first_all if any(ch.isdigit() for ch in t)}
        second_nums = {t for t in second_all if any(ch.isdigit() for ch in t)}
        if first_nums != second_nums:
            return True

        action_stems = {cls._token_stem(term) for term in cls.ACTION_TERMS}
        first_stems = {
            cls._token_stem(token) for token in cls._content_tokens(first)
        }
        second_stems = {
            cls._token_stem(token) for token in cls._content_tokens(second)
        }

        only_first = (first_stems - second_stems) - action_stems
        only_second = (second_stems - first_stems) - action_stems

        return bool(only_first and only_second)

    @classmethod
    def _shares_identical_technical_core(cls, first: str, second: str) -> bool:
        """Return True when two sentences differ only in generic action verbs."""
        action_stems = {cls._token_stem(term) for term in cls.ACTION_TERMS}
        first_core = {
            cls._token_stem(token) for token in cls._content_tokens(first)
        } - action_stems
        second_core = {
            cls._token_stem(token) for token in cls._content_tokens(second)
        } - action_stems

        return len(first_core) >= 4 and first_core == second_core

    @classmethod
    def _is_near_duplicate(
        cls,
        sentence: str,
        selected_items: list,
        feature: str | None = None,
    ) -> bool:
        normalized = cls._canonicalize_for_match(sentence)

        for entry in selected_items:
            if isinstance(entry, dict):
                selected_sentence = entry.get("supporting_evidence", "")
                selected_feature = entry.get("feature")
            elif isinstance(entry, tuple) and len(entry) == 2:
                selected_sentence, selected_feature = entry
            else:
                selected_sentence = str(entry)
                selected_feature = None

            if normalized == cls._canonicalize_for_match(selected_sentence):
                return True

            if (
                feature is not None
                and selected_feature is not None
                and feature != selected_feature
            ):
                continue

            if cls._has_substantive_difference(sentence, selected_sentence):
                continue

            if cls._shares_identical_technical_core(sentence, selected_sentence):
                return True

            if (
                cls._similarity(sentence, selected_sentence)
                >= cls.NEAR_DUPLICATE_THRESHOLD
            ):
                return True

        return False

    @classmethod
    def _extract_source_candidates(
        cls, result: dict, framework: str, source_index: int, user_query: str
    ) -> list[dict]:
        content = result.get("content", "")
        if not isinstance(content, str) or not content.strip():
            return []

        cleaned_content = cls._remove_markdown_noise(content)
        sentences = cls._split_sentences(cleaned_content)
        candidates = []
        seen = set()

        requested_features = set(cls._query_requested_features(user_query))

        for sentence in sentences[:cls.MAX_SENTENCES_PER_SOURCE]:
            sentence_key = cls._canonicalize_for_match(sentence)

            if sentence_key in seen:
                continue
            seen.add(sentence_key)

            matched_features = cls._infer_features(sentence)
            feature = matched_features[0] if matched_features else None
            if not cls._is_useful_candidate(sentence, feature):
                continue

            candidates.append({
                "framework": framework,
                "feature": feature,
                "supporting_evidence": sentence,
                "source_title": result.get("title", "Untitled source"),
                "source_url": result.get("url", ""),
                "_source_index": source_index,
                "_matched_features": matched_features,
                "_score": cls._candidate_score(
                    sentence,
                    feature,
                    user_query,
                    requested_features=requested_features,
                    matched_features=matched_features,
                ),
                "_group": cls._feature_group(feature),
            })

        candidates.sort(key=lambda item: item["_score"], reverse=True)
        return candidates

    @classmethod
    def _select_candidates(
        cls,
        candidates: list[dict],
        requested_groups: list[str],
        requested_features: list[str] | None = None,
    ) -> list[dict]:
        selected = []
        source_counts = defaultdict(int)
        feature_counts = defaultdict(int)
        remaining = list(candidates)
        requested_features = list(requested_features or [])
        max_evidence = max(
            cls.MAX_EVIDENCE_PER_FRAMEWORK,
            len(requested_features),
        )

        def can_select(
            candidate: dict,
            enforce_source_cap: bool = True,
        ) -> bool:
            source_index = candidate["_source_index"]
            feature = candidate["feature"]
            sentence = candidate["supporting_evidence"]

            if (
                enforce_source_cap
                and source_counts[source_index] >= cls.MAX_EVIDENCE_PER_SOURCE
            ):
                return False
            if feature_counts[feature] >= cls.MAX_EVIDENCE_PER_FEATURE:
                return False
            if cls._is_near_duplicate(
                sentence,
                selected,
                feature=feature,
            ):
                return False
            return True

        def add_candidate(candidate: dict) -> None:
            selected.append(candidate)
            source_counts[candidate["_source_index"]] += 1
            feature_counts[candidate["feature"]] += 1
            remaining.remove(candidate)

        # Pass 1: Ensure coverage of each explicitly requested topic/feature.
        for req_feature in requested_features:
            if len(selected) >= max_evidence:
                break

            exact_matches = sorted(
                (item for item in remaining if item["feature"] == req_feature),
                key=lambda item: item["_score"],
                reverse=True,
            )

            picked = False
            for enforce_cap in (True, False):
                for candidate in exact_matches:
                    if can_select(candidate, enforce_source_cap=enforce_cap):
                        add_candidate(candidate)
                        picked = True
                        break
                if picked:
                    break

            if picked:
                continue

            req_keywords = cls.FEATURE_KEYWORDS.get(req_feature, ())
            keyword_matches = sorted(
                (
                    item for item in remaining
                    if req_feature in item.get("_matched_features", ())
                    or (
                        req_keywords
                        and cls._contains_unnegated_phrase(
                            item["supporting_evidence"].lower(),
                            req_keywords,
                        )
                    )
                ),
                key=lambda item: item["_score"],
                reverse=True,
            )
            for enforce_cap in (True, False):
                for candidate in keyword_matches:
                    if can_select(candidate, enforce_source_cap=enforce_cap):
                        add_candidate(candidate)
                        picked = True
                        break
                if picked:
                    break

        # Pass 2: Cover any remaining requested broad topic groups.
        covered_groups = {item["_group"] for item in selected}
        for group in requested_groups:
            if len(selected) >= max_evidence:
                break
            if group in covered_groups:
                continue

            group_candidates = sorted(
                (item for item in remaining if item["_group"] == group),
                key=lambda item: item["_score"],
                reverse=True,
            )

            for candidate in group_candidates:
                if can_select(candidate, enforce_source_cap=True):
                    add_candidate(candidate)
                    covered_groups.add(group)
                    break

        # Pass 3: Fill remaining quota with highest-scoring candidates.
        for candidate in sorted(
            list(remaining),
            key=lambda item: item["_score"],
            reverse=True,
        ):
            if len(selected) >= max_evidence:
                break
            if can_select(candidate, enforce_source_cap=True):
                add_candidate(candidate)

        return selected

    @classmethod
    def _source_is_official(cls, result: dict, framework: str) -> bool:
        if not isinstance(result, dict) or framework not in cls.FRAMEWORKS:
            return False
        return cls.resolve_official_framework(result.get("url", "")) == framework

    @classmethod
    def _is_archived_autogen(cls, result: dict) -> bool:
        if not isinstance(result, dict):
            return False

        url = result.get("url", "")
        if not isinstance(url, str) or not url.strip():
            return False

        try:
            parsed = urlparse(url.strip())
            hostname = (parsed.hostname or "").lower()
            path_segments = [
                segment.lower()
                for segment in parsed.path.split("/")
                if segment
            ]
        except (TypeError, ValueError):
            return False

        if (
            hostname == "microsoft.github.io"
            and path_segments
            and path_segments[0] == "autogen"
            and "0.2" in path_segments
        ):
            return True

        if (
            hostname != "github.com"
            or path_segments[:2] != ["microsoft", "autogen"]
        ):
            return False

        combined = (
            f"{result.get('title', '')} {result.get('content', '')}"
        ).lower()

        return cls._contains_phrase(combined, cls.ARCHIVE_INDICATORS)

    @staticmethod
    def _requested_frameworks(search_results: list[dict]) -> list[str]:
        found = []

        for result in search_results:
            if not isinstance(result, dict):
                continue

            framework = EvidenceExtractor._get_framework(result)
            if framework and framework not in found:
                found.append(framework)

        return [
            framework
            for framework in EvidenceExtractor.FRAMEWORKS
            if framework in found
        ]

    @classmethod
    def _clean_output_item(cls, candidate: dict) -> dict:
        return {
            "framework": candidate["framework"],
            "feature": candidate["feature"],
            "description": candidate["supporting_evidence"],
            "source_title": candidate["source_title"],
            "source_url": candidate["source_url"],
            "supporting_evidence": candidate["supporting_evidence"],
            "verification_status": "Exact source wording validated",
        }

    @classmethod
    def validate_evidence(cls, evidence: list, search_results: list) -> list:
        """Validate official-source evidence and remove duplicate findings."""
        if not isinstance(evidence, list):
            return []

        source_lookup = {}

        for result in search_results:
            if not isinstance(result, dict):
                continue

            normalized_url = cls._normalize_url(result.get("url", ""))
            if normalized_url:
                source_lookup[normalized_url] = result

        validated = []
        validated_sentences = defaultdict(list)

        for item in evidence:
            if not isinstance(item, dict):
                continue

            source_url = cls._normalize_url(item.get("source_url", ""))
            if not source_url:
                continue

            source = source_lookup.get(source_url)
            if not source:
                continue

            framework = cls._get_framework(source)
            if not framework or framework != item.get("framework"):
                continue

            if framework == "AutoGen" and cls._is_archived_autogen(source):
                continue

            if not cls._source_is_official(source, framework):
                continue

            sentence = item.get("supporting_evidence", "")
            if not isinstance(sentence, str) or not sentence.strip():
                continue

            raw_source_content = source.get("content", "")
            cleaned_source_content = cls._remove_markdown_noise(
                raw_source_content
            )
            source_content = cls._canonicalize_for_match(
                cleaned_source_content
            )
            raw_canonical_content = cls._canonicalize_for_match(
                raw_source_content
            )
            normalized_sentence = cls._canonicalize_for_match(sentence)

            if (
                not normalized_sentence
                or (
                    normalized_sentence not in source_content
                    and normalized_sentence not in raw_canonical_content
                )
            ):
                continue

            feature = item.get("feature", "")
            if feature not in cls.FEATURE_KEYWORDS:
                continue

            if feature not in cls._infer_features(sentence):
                continue

            if not cls._is_useful_candidate(sentence, feature):
                continue

            # Remove exact and near duplicates within the same framework.
            if cls._is_near_duplicate(
                sentence,
                validated_sentences[framework],
                feature=feature,
            ):
                continue

            validated.append(item)
            validated_sentences[framework].append((sentence, feature))

        return validated

    async def verify_semantic_support(self, evidence: list) -> list:
        """Compatibility method; no LLM judge is invoked."""
        return evidence if isinstance(evidence, list) else []

    async def _extract_framework(
        self, framework: str, framework_results: list, user_query: str
    ) -> list:
        candidates = []

        for source_index, result in enumerate(framework_results):
            candidates.extend(
                self._extract_source_candidates(
                    result=result,
                    framework=framework,
                    source_index=source_index,
                    user_query=user_query,
                )
            )

        logger.info(
            "Extracted quality-filtered evidence candidates",
            extra={
                "event": "evidence_candidates_extracted",
                "framework": framework,
                "candidate_count": len(candidates),
                "source_count": len(framework_results),
            },
        )

        requested_features = self._query_requested_features(user_query)
        requested_groups = self._query_topic_groups(user_query)

        candidates.sort(key=lambda item: item["_score"], reverse=True)
        top_candidates = candidates[:self.MAX_CANDIDATES_PER_FRAMEWORK]
        if requested_features:
            seen_ids = {id(item) for item in top_candidates}
            for req_feature in requested_features:
                for candidate in candidates[self.MAX_CANDIDATES_PER_FRAMEWORK:]:
                    candidate_features = candidate.get(
                        "_matched_features", (candidate["feature"],)
                    )
                    if (
                        req_feature in candidate_features
                        and id(candidate) not in seen_ids
                    ):
                        top_candidates.append(candidate)
                        seen_ids.add(id(candidate))
                        break
        candidates = top_candidates

        selected = self._select_candidates(
            candidates,
            requested_groups,
            requested_features=requested_features,
        )

        logger.debug(
            "Selected evidence candidates for framework",
            extra={
                "event": "evidence_candidates_selected",
                "framework": framework,
                "selected_count": len(selected),
            },
        )

        output = [
            self._clean_output_item(candidate)
            for candidate in selected
        ]

        validated = self.validate_evidence(output, framework_results)
        logger.info(
            "Validated evidence items for framework",
            extra={
                "event": "evidence_validated",
                "framework": framework,
                "validated_count": len(validated),
            },
        )

        established_groups = {
            self._feature_group(item["feature"])
            for item in validated
        }

        gaps = [
            group
            for group in requested_groups
            if group not in established_groups
        ]

        if gaps:
            logger.info(
                "Identified framework evidence gaps",
                extra={
                    "event": "evidence_gaps",
                    "framework": framework,
                    "gaps": gaps,
                },
            )

        return validated

    async def extract(self, search_results: list, user_query: str = "") -> list:
        """
        Extract evidence independently for each framework.

        Example:
            await EvidenceExtractor().extract(
                search_results,
                user_query="Compare framework architectures and features",
            )
        """
        if not isinstance(search_results, list) or not search_results:
            return []

        user_query = user_query.strip() if isinstance(user_query, str) else ""
        target_frameworks = self._requested_frameworks(search_results)

        if not target_frameworks:
            logger.warning(
                "No supported framework sources found during extraction",
                extra={"event": "no_supported_framework_sources"},
            )
            return []

        logger.info(
            "Starting deterministic evidence extraction",
            extra={
                "event": "evidence_extraction_started",
                "frameworks": target_frameworks,
            },
        )

        all_evidence = []

        for framework in target_frameworks:
            framework_results_by_key = {}

            for result in search_results:
                if not isinstance(result, dict):
                    continue

                if self._get_framework(result) != framework:
                    continue

                if not self._source_is_official(result, framework):
                    continue

                if framework == "AutoGen" and self._is_archived_autogen(result):
                    logger.info(
                        "Rejected archived AutoGen source",
                        extra={
                            "event": "archived_autogen_rejected",
                            "url": result.get("url"),
                        },
                    )
                    continue

                source_key = self._canonical_source_key(
                    result.get("url", "")
                )

                if not source_key:
                    continue

                existing = framework_results_by_key.get(source_key)

                if existing is None or len(
                    str(result.get("content", ""))
                ) > len(str(existing.get("content", ""))):
                    framework_results_by_key[source_key] = result

            framework_results = list(framework_results_by_key.values())

            if not framework_results:
                continue

            logger.info(
                "Processing unique official sources for framework",
                extra={
                    "event": "framework_sources_ready",
                    "framework": framework,
                    "source_count": len(framework_results),
                },
            )

            framework_evidence = await self._extract_framework(
                framework=framework,
                framework_results=framework_results,
                user_query=user_query,
            )

            all_evidence.extend(framework_evidence)

        per_framework_counts = {
            framework: sum(
                1
                for item in all_evidence
                if item.get("framework") == framework
            )
            for framework in target_frameworks
        }
        logger.info(
            "Completed deterministic evidence extraction",
            extra={
                "event": "evidence_extraction_completed",
                "total_evidence": len(all_evidence),
                "per_framework_counts": per_framework_counts,
            },
        )

        return all_evidence
