"""Capture session data structure."""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..capture import Citation
from ..utils.platform import config_dir

logger = logging.getLogger(__name__)

# Characters invalid in filenames or that break Obsidian [[wikilinks]].
_UNSAFE_FILENAME = re.compile(r'[<>:"/\\|?*\n\r#^\[\]]')


@dataclass
class CaptureSession:
    """Represents a capture session with all captured content.

    Attributes:
        timestamp: Timestamp string for the capture.
        text: Captured text from selection.
        screenshot_path: Path to screenshot file if captured.
        ocr_text: OCR text extracted from screenshot.
        citation: Citation information if captured.
        screenshot_success: Whether screenshot was successfully uploaded.
    """

    timestamp: str = field(
        default_factory=lambda: datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )
    text: str = ""
    screenshot_path: Path | None = None
    ocr_text: str = ""
    citation: Citation | None = None
    screenshot_success: bool = False
    img_filename: str | None = None
    tags: list[str] = field(default_factory=list)
    template: str | None = None

    def get_note_filename(self, directory: str = "") -> str:
        """Generate a filename for the note.

        Args:
            directory: Target directory (e.g., "00-Inbox/").

        Returns:
            Note path like "00-Inbox/Capture_abc123.md"
        """
        preview = self.get_preview(40)
        safe_preview = _UNSAFE_FILENAME.sub("", preview)
        safe_preview = re.sub(r"\s+", " ", safe_preview).strip().lstrip(".")

        # Short hash of content + timestamp: capturing the same text twice
        # creates a second note instead of overwriting the first.
        content_hash = hashlib.blake2b(
            f"{self.timestamp}\0{self.text or self.ocr_text}".encode(), digest_size=3
        ).hexdigest()
        filename = f"{safe_preview}_{content_hash}.md"

        if directory:
            directory = directory.rstrip("/") + "/"
            return f"{directory}{filename}"
        return filename

    def title_for_filename(self, max_length: int = 100) -> str:
        """A filename-safe title: the source's title, else a text preview."""
        raw = (self.citation.title if self.citation else "") or self.get_preview(60)
        raw = raw.removesuffix("...")
        safe = _UNSAFE_FILENAME.sub(" ", raw)
        safe = re.sub(r"\s+", " ", safe).strip(". ")
        return safe[:max_length].rstrip() or "Clip"

    def expand_target(self, target: str) -> str:
        """Fill ``{title}`` and ``{date}`` placeholders in a target path."""
        return target.replace("{title}", self.title_for_filename()).replace(
            "{date}", self.timestamp[:10]
        )

    def has_content(self) -> bool:
        """Check if any content was captured."""
        return bool(
            self.text
            or self.screenshot_path
            or self.screenshot_success
            or self.ocr_text
        )

    def _resolve_template(self) -> str:
        """Resolve template from file path or named template.

        Resolution order:
        1. If template starts with '@': read file at path after '@'
        2. If template has no '{{' and exists in config templates dir: load it
        3. Otherwise: use template as-is (inline string)
        """
        raw = self.template or ""
        if not raw:
            return ""

        # '@' prefix: load from file path
        if raw.startswith("@"):
            path = Path(raw[1:].strip())
            try:
                return path.read_text(encoding="utf-8")
            except OSError as e:
                logger.warning("Template file not found: %s", e)
                return ""

        # Named template: check config templates dir
        if "{{" not in raw:
            named_path = config_dir() / "templates" / f"{raw}.md"
            if named_path.exists():
                try:
                    return named_path.read_text(encoding="utf-8")
                except OSError:
                    pass

        return raw

    def _render_template(self) -> str:
        """Render template with placeholders and conditionals.

        Supported placeholders: {{text}}, {{ocr}}, {{citation}}, {{timestamp}},
        {{tags}}, {{source}}, {{source_type}}, {{date}}, {{time}}.

        Supported conditionals:
        - {{#if field}}...{{/if}} — content when field is truthy
        - {{#unless field}}...{{/unless}} — content when field is falsy
        - {{#each tags}}..{{this}}..{{/each}} — iterate over tag list
        """
        content = self._resolve_template()
        if not content:
            return ""

        # Build substitution map
        ts_parts = self.timestamp.split(" ")
        subs: dict[str, str] = {
            "text": self.text or "",
            "ocr": self.ocr_text or "",
            "citation": self.citation.format_markdown() if self.citation else "",
            "timestamp": self.timestamp,
            "tags": ", ".join(self.tags) if self.tags else "",
            "source": (
                self.citation.source if self.citation and self.citation.source else ""
            ),
            "source_type": (self.citation.source_type.value if self.citation else ""),
            "date": ts_parts[0] if ts_parts else "",
            "time": ts_parts[1] if len(ts_parts) > 1 else "",
        }

        # Process {{#each field}}...{{this}}...{{/each}} loops
        def _eval_each(match: re.Match[str]) -> str:
            field = match.group(1).strip()
            body = match.group(2)
            items: list[str]
            if field == "tags":
                items = self.tags
            else:
                return ""
            return "".join(body.replace("{{this}}", item) for item in items)

        content = re.sub(
            r"\{\{#each\s+(\w+)\}\}(.*?)\{\{/each\}\}",
            _eval_each,
            content,
            flags=re.DOTALL,
        )

        # Process {{#if field}}...{{/if}}
        def _eval_if(match: re.Match[str]) -> str:
            field = match.group(1).strip()
            body = match.group(2)
            value = subs.get(field, "")
            return body if value else ""

        content = re.sub(
            r"\{\{#if\s+(\w+)\}\}(.*?)\{\{/if\}\}", _eval_if, content, flags=re.DOTALL
        )

        # Process {{#unless field}}...{{/unless}}
        def _eval_unless(match: re.Match[str]) -> str:
            field = match.group(1).strip()
            body = match.group(2)
            value = subs.get(field, "")
            return body if not value else ""

        content = re.sub(
            r"\{\{#unless\s+(\w+)\}\}(.*?)\{\{/unless\}\}",
            _eval_unless,
            content,
            flags=re.DOTALL,
        )

        # Replace placeholders in a single pass so captured text that itself
        # contains "{{...}}" is never re-substituted. Unknown keys are kept.
        return re.sub(
            r"\{\{(\w+)\}\}", lambda m: subs.get(m.group(1), m.group(0)), content
        )

    def _url(self) -> str:
        return (self.citation.url or "").strip() if self.citation else ""

    def _render_frontmatter(self, tags: list[str]) -> str:
        lines = []
        if tags:
            lines.append("tags:")
            lines.extend(f"  - {t.strip().lstrip('#')}" for t in tags if t.strip())
        if self._url():
            lines.append(
                f"source: {json.dumps(self._url())}"
            )  # JSON string = valid YAML
        return "---\n" + "\n".join(lines) + "\n---\n\n" if lines else ""

    def _render_source_label(self) -> str:
        """Render source label for callout title."""
        if not self.citation:
            return ""
        title = self.citation.title or ""
        source = self.citation.source or ""
        page = self.citation.page
        # These are internal labels, not meaningful to the user
        if source in ("PDF Reader", "Browser", "Unknown", "Window"):
            source = ""
        parts = []
        if title:
            display = title
            if self._url():
                safe = title.replace("[", "\\[").replace("]", "\\]")
                display = f"[{safe}](<{self._url()}>)"
            if page:
                display += f", p.{page}"
            parts.append(display)
        if source:
            parts.append(source)
        return " — " + " · ".join(parts) if parts else ""

    def _render_callout(self, callout_type: str, body_lines: list[str]) -> str:
        """Render an Obsidian callout block.

        Args:
            callout_type: Callout type (e.g., "quote", "image").
            body_lines: Lines to render inside the callout body.
        """
        source_label = self._render_source_label()
        lines = [f"> [!{callout_type}]{source_label}", ">"]
        for body_line in body_lines:
            lines.append(f"> {body_line}")
        if body_lines:
            lines.append(">")
        if self.ocr_text:
            for line in self._reflow_ocr(self.ocr_text).split("\n"):
                lines.append(f"> {line}")
            lines.append(">")
        return "\n".join(lines) + "\n"

    @staticmethod
    def _reflow_ocr(text: str) -> str:
        """Neaten raw OCR text: collapse wraps, keep paragraphs and list items.

        ponytail: heuristic join — a wrapped line reattaches when it starts
        lowercase (or the prior line hyphen-breaks a word), even across blank
        lines, which tesseract emits as spacing noise rather than paragraph
        breaks. Wraps at capital starts stay split; columnar screenshots
        (terminal tables) are handled upstream by the PSM-confidence pick.
        """
        out: list[str] = []
        gap = False
        for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            line = re.sub(r"\s+", " ", raw).strip()
            if not line:
                gap = bool(out)
                continue
            prev = out[-1] if out else ""
            if prev and re.search(r"[a-z]-$", prev) and re.match(r"[a-z]", line):
                out[-1] = prev[:-1] + line  # dehyphenate a split word
                gap = False
            elif (
                prev
                and not re.match(r"([-*•·]|\d+[.)]|#+)\s", line)
                and re.match(r"[a-z(]", line)
                and not re.search(r'[.!?:;"]$', prev)
            ):
                out[-1] = prev + " " + line  # hard wrap mid-sentence
                gap = False
            else:
                if gap:
                    out.append("")
                out.append(line)
                gap = False
        return "\n".join(out)

    def to_markdown(self, include_frontmatter: bool = True) -> str:
        """Convert captured content to markdown string."""
        all_tags = list(self.tags)
        if self.citation:
            for tag in self.citation.get_auto_tags():
                if tag not in all_tags:
                    all_tags.append(tag)

        parts: list[str] = []

        if include_frontmatter:
            parts.append(self._render_frontmatter(all_tags))

        date = self.timestamp.split(" ")[0] if " " in self.timestamp else self.timestamp
        parts.append(f"### {date}\n\n")

        rendered_template = self._render_template() if self.template else ""
        if rendered_template:
            parts.append(rendered_template)
            parts.append("\n")
        elif self.screenshot_success and self.img_filename:
            body = [f"![[{self.img_filename}]]"]
            if self.text:
                body.append("")
                body.extend(self.text.split("\n"))
            parts.append(self._render_callout("image", body))
        else:
            body = self.text.split("\n") if self.text else []
            parts.append(self._render_callout("quote", body))

        parts.append(self._render_works_cited())

        return "".join(parts)

    def _render_works_cited(self) -> str:
        """Render the citation line required at the bottom of every note.

        Always renders — when no source metadata was captured the line keeps
        just the retrieved date rather than vanishing.
        """
        try:
            retrieved = datetime.datetime.strptime(
                self.timestamp, "%Y-%m-%d %H:%M:%S"
            ).strftime("%B %-d, %Y")
        except ValueError:
            retrieved = self.timestamp.split(" ")[0]
        cite = self.citation.format_apa() if self.citation else ""
        body = f"{cite} " if cite else ""
        url = self._url()
        source = f", from <{url}>" if url else ""
        return f"\n---\n\n*Citation*: {body}Retrieved {retrieved}{source}.\n"

    def get_preview(self, max_length: int = 50) -> str:
        """Get a short preview of captured content."""
        if self.text:
            preview = self.text[:max_length]
            return preview + "..." if len(self.text) > max_length else preview
        if self.ocr_text:
            preview = self.ocr_text[:max_length]
            return preview + "..." if len(self.ocr_text) > max_length else preview
        return "Screenshot"
