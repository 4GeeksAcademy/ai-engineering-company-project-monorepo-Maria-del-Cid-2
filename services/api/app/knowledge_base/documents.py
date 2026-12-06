import re
import uuid
from dataclasses import dataclass
from pathlib import Path


KNOWLEDGE_BASE_DIR = (
    Path(__file__).resolve().parents[4] / "docs" / "company" / "knowledge-base"
)
MIN_CHUNKS_PER_SOURCE = 3
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_LIST_ITEM = re.compile(r"^\s*(?:\d+[.)]|[-*])\s+")


@dataclass(frozen=True)
class KnowledgeChunk:
    point_id: str
    source_document: str
    section: str
    text: str


def _split_blocks(content: str) -> list[str]:
    paragraphs = re.split(r"\n\s*\n", content.strip())
    blocks: list[str] = []

    for paragraph in paragraphs:
        current_lines: list[str] = []
        for line in paragraph.splitlines():
            if _HEADING.match(line):
                if current_lines:
                    blocks.append("\n".join(current_lines).strip())
                    current_lines = []
                blocks.append(line.strip())
            elif _LIST_ITEM.match(line):
                if current_lines:
                    blocks.append("\n".join(current_lines).strip())
                current_lines = [line.strip()]
            else:
                current_lines.append(line.strip())

        if current_lines:
            blocks.append("\n".join(current_lines).strip())

    return [block for block in blocks if block]


def _clean_heading(line: str) -> str:
    match = _HEADING.match(line)
    return match.group(2).strip() if match else line.strip()


def _infer_section(block: str, document_title: str) -> str:
    first_line = block.splitlines()[0].strip()
    first_line = _LIST_ITEM.sub("", first_line).strip()

    quoted_text = re.match(r'^[\"“](.+?)[\"”]', first_line)
    if quoted_text:
        return quoted_text.group(1).strip()

    if ":" in first_line:
        section = first_line.split(":", maxsplit=1)[0].strip()
        if section:
            return section

    first_sentence = re.split(r"(?<=[.!?])\s+", first_line, maxsplit=1)[0]
    return first_sentence.rstrip(".!?").strip() or document_title


def load_chunks(source_dir: Path = KNOWLEDGE_BASE_DIR) -> list[KnowledgeChunk]:
    if not source_dir.is_dir():
        raise FileNotFoundError(f"Knowledge source directory not found: {source_dir}")

    source_files = sorted(source_dir.glob("*.md"))
    if not source_files:
        raise FileNotFoundError(f"No Markdown knowledge sources found in {source_dir}")

    chunks: list[KnowledgeChunk] = []
    for source_file in source_files:
        blocks = _split_blocks(source_file.read_text(encoding="utf-8"))
        if not blocks:
            raise ValueError(f"Knowledge source is empty: {source_file.name}")

        document_title = _clean_heading(blocks.pop(0))
        current_section = document_title
        source_chunks: list[KnowledgeChunk] = []

        for block in blocks:
            if _HEADING.match(block):
                current_section = _clean_heading(block)
                continue

            section = (
                _infer_section(block, document_title)
                if current_section == document_title
                else current_section
            )
            text = f"{document_title}\n{section}\n{block}".strip()
            point_id = str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"{source_file.name}:{len(source_chunks)}:{text}",
                )
            )
            source_chunks.append(
                KnowledgeChunk(
                    point_id=point_id,
                    source_document=source_file.name,
                    section=section,
                    text=text,
                )
            )

        if len(source_chunks) < MIN_CHUNKS_PER_SOURCE:
            raise ValueError(
                f"{source_file.name} produced {len(source_chunks)} chunks; "
                f"at least {MIN_CHUNKS_PER_SOURCE} are required."
            )
        chunks.extend(source_chunks)

    return chunks
