"""Metadata-aware chunking.

Each extracted segment (a PDF page, a document section, a block of CSV rows) is split on its
own, so no chunk straddles a page or section boundary and every chunk keeps accurate
page_number / section_name. Within a segment we use recursive character splitting with
overlap, preferring paragraph, then line, then sentence, then word boundaries.
"""

from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.ingestion.extractors import Segment


@dataclass(frozen=True)
class ChunkDraft:
    chunk_index: int
    content: str
    page_number: int | None
    section_name: str | None

    @property
    def embedding_text(self) -> str:
        """What gets embedded: the section title adds context a bare passage may lack."""
        return f"{self.section_name}\n{self.content}" if self.section_name else self.content


def chunk_segments(segments: list[Segment], *, chunk_size: int, chunk_overlap: int) -> list[ChunkDraft]:
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
        length_function=len,
    )
    drafts: list[ChunkDraft] = []
    for segment in segments:
        for piece in splitter.split_text(segment.text):
            content = piece.strip()
            if not any(ch.isalnum() for ch in content):
                continue
            drafts.append(
                ChunkDraft(
                    chunk_index=len(drafts),
                    content=content,
                    page_number=segment.page_number,
                    section_name=segment.section_name,
                )
            )
    return drafts
