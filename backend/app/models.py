"""ORM models."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base, Embedding
from .services import blocks


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))  # "!" = no password (Google-only account)
    preferences: Mapped[dict] = mapped_column(JSON, default=dict)
    google_sub: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # security: lockout + authenticator-app two-factor (the TOTP seed is encrypted at rest, backup codes are hashed)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    totp_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_last_step: Mapped[int] = mapped_column(BigInteger, default=0)
    backup_codes: Mapped[list] = mapped_column(JSON, default=list)
    # nullable: added after the table existed. None counts as "not verified" / zero.
    email_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    lockout_level: Mapped[int | None] = mapped_column(Integer, nullable=True)  # grows with repeated lockouts, resets on a good sign-in
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UserSession(Base):
    """One signed-in device. The refresh token is stored only as a hash; rotating it on every use lets a stolen copy be detected."""

    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    refresh_hash: Mapped[str] = mapped_column(String(64))
    prev_refresh_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ip: Mapped[str] = mapped_column(String(64), default="")
    agent: Mapped[str] = mapped_column(String(200), default="")
    method: Mapped[str] = mapped_column(String(20), default="password")


class EmailToken(Base):
    """A link sent by email. Only a hash of it is stored, it works once, and only for the address it was sent to."""

    __tablename__ = "email_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(20))  # reset | verify
    email: Mapped[str] = mapped_column(String(255))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Document(TimestampMixin, Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    author: Mapped[str] = mapped_column(String(200), default="Unknown author")
    doc_type: Mapped[str] = mapped_column(String(20), default="DOCUMENT")  # BOOK | PAPER | DOCUMENT
    file_format: Mapped[str] = mapped_column(String(10), default="TXT")
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)  # SHA-256 of the uploaded bytes / pasted text
    duplicate_of: Mapped[str | None] = mapped_column(String(32), nullable=True)  # id of an earlier document with identical content
    cover_path: Mapped[str | None] = mapped_column(String(500), nullable=True)  # custom or EPUB-embedded artwork
    description: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    color: Mapped[str] = mapped_column(String(20), default="coral")
    status: Mapped[str] = mapped_column(String(20), default="ready")  # processing | ready | failed
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    offline: Mapped[bool] = mapped_column(Boolean, default=False)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    current_chapter: Mapped[int] = mapped_column(Integer, default=0)
    scroll_ratio: Mapped[float] = mapped_column(Float, default=0.0)
    last_mode: Mapped[str] = mapped_column(String(20), default="Reader")
    last_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    progress_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # when the reading position was last set
    index_version: Mapped[str | None] = mapped_column(String(40), nullable=True)  # which search index its passages were built with; None = not indexed

    chapters: Mapped[list[Chapter]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="Chapter.position"
    )


class Chapter(Base):
    __tablename__ = "chapters"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)  # PDF page of the first paragraph (1-based)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paragraph_pages: Mapped[list | None] = mapped_column(JSON, nullable=True)  # PDF page per paragraph

    document: Mapped[Document] = relationship(back_populates="chapters")

    # `content` may hold pictures, tables and equations (services/blocks.py). Anything but the reader wants one of these:
    @property
    def flat(self) -> str:
        """Every paragraph as words, numbered as in `content`: for search, AI context and locators."""
        return blocks.flat(self.content)

    @property
    def prose(self) -> str:
        """Only the sentences: for summaries, quizzes, key phrases and graphs."""
        return blocks.prose(self.content)

    @property
    def spoken(self) -> str:
        """What narration reads."""
        return blocks.narration(self.content)


class Passage(Base):
    """A searchable slice of a chapter (about 120 words): the unit library search ranks and cites."""

    __tablename__ = "passages"
    __table_args__ = (UniqueConstraint("document_id", "position", name="uq_passage_position"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    chapter_index: Mapped[int] = mapped_column(Integer)
    paragraph_index: Mapped[int] = mapped_column(Integer)  # first paragraph of the passage within its chapter
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    language: Mapped[str] = mapped_column(String(5), default="en")
    text: Mapped[str] = mapped_column(Text)
    stems: Mapped[str] = mapped_column(Text, default="")  # the stemmed content words, each with its own space on both sides (" run  fast "): what word search counts
    terms: Mapped[int] = mapped_column(Integer, default=0)  # number of content words, for BM25 length normalisation
    embedding: Mapped[list | None] = mapped_column(Embedding, nullable=True)  # None: the text's language has no vector model


class DocumentAsset(Base):
    """A picture taken out of an uploaded book. Kept in the database, like the text it belongs to, so it survives a wiped disk."""

    __tablename__ = "document_assets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    media_type: Mapped[str] = mapped_column(String(40), default="image/webp")
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[bytes] = mapped_column(LargeBinary)


class Highlight(TimestampMixin, Base):
    __tablename__ = "highlights"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    chapter_index: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text)
    marks: Mapped[dict] = mapped_column(JSON, default=dict)  # stacked styles: {highlight, underline, outline} -> colour name
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    category: Mapped[str] = mapped_column(String(30), default="Important")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class Sketch(TimestampMixin, Base):
    """One pen / marker stroke drawn over a chapter page. Points are [x, y, pressure] with x, y in 0..1 of the page."""

    __tablename__ = "sketches"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    chapter_index: Mapped[int] = mapped_column(Integer, default=0)
    tool: Mapped[str] = mapped_column(String(10), default="pen")
    color: Mapped[str] = mapped_column(String(9), default="#ff3b6b")
    width: Mapped[float] = mapped_column(Float, default=3.0)
    points: Mapped[list] = mapped_column(JSON)


class Note(TimestampMixin, Base):
    __tablename__ = "notes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    chapter_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text, default="")
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(30), default="Note")
    # note | highlight | ai_insight | summary | mindmap | diagram | quiz | explanation
    note_type: Mapped[str] = mapped_column(String(20), default="note")
    ai_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)


class Bookmark(TimestampMixin, Base):
    __tablename__ = "bookmarks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    chapter_index: Mapped[int] = mapped_column(Integer, default=0)
    scroll_ratio: Mapped[float] = mapped_column(Float, default=0.0)
    label: Mapped[str] = mapped_column(String(300), default="Bookmark")


class ReadingSession(Base):
    __tablename__ = "reading_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    kind: Mapped[str] = mapped_column(String(20), default="reading")  # reading | focus | listening
    mode: Mapped[str] = mapped_column(String(20), default="Reader")
    seconds: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Job(TimestampMixin, Base):
    """Background job (document processing, audiobook generation, ...)."""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | processing | completed | failed
    stage: Mapped[str] = mapped_column(String(160), default="Queued")
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    ref_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    seen: Mapped[bool] = mapped_column(Boolean, default=False)
    config: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # what is needed to run it again (retry / restart recovery)
    attempts: Mapped[int] = mapped_column(Integer, default=1)


class Audiobook(TimestampMixin, Base):
    __tablename__ = "audiobooks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    tone: Mapped[str] = mapped_column(String(20), default="Regular")
    voice: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    # [{index, title, segments: [{text, pause_ms}], seconds}] — the whole narration, so it is only loaded when asked for
    script: Mapped[list] = mapped_column(JSON, default=list, deferred=True)
    # [{title, seconds, segments}] — enough to list chapters and compute progress without loading the script
    outline: Mapped[list | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    rate: Mapped[float] = mapped_column(Float, default=1.0)
    pitch: Mapped[float] = mapped_column(Float, default=1.0)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    position_chapter: Mapped[int] = mapped_column(Integer, default=0)
    position_segment: Mapped[int] = mapped_column(Integer, default=0)
    listened_seconds: Mapped[int] = mapped_column(Integer, default=0)
    bookmarks: Mapped[list] = mapped_column(JSON, default=list)


class CollabProject(TimestampMixin, Base):
    __tablename__ = "collab_projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    collaborators: Mapped[list] = mapped_column(JSON, default=list)  # [{id, name, email, role}]
    # [{id, chapter_index, title, collaborator_id, status, recording_id}]
    assignments: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="recording")


class Recording(TimestampMixin, Base):
    __tablename__ = "recordings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("collab_projects.id", ondelete="CASCADE"), index=True)
    assignment_id: Mapped[str] = mapped_column(String(32))
    file_path: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str] = mapped_column(String(80), default="audio/webm")
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)


class ResearchProject(TimestampMixin, Base):
    __tablename__ = "research_projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    topic: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="exploring")  # exploring | drafting | review | complete
    citation_style: Mapped[str] = mapped_column(String(10), default="APA")
    tone: Mapped[str] = mapped_column(String(30), default="academic")
    depth: Mapped[str] = mapped_column(String(20), default="standard")
    source_document_ids: Mapped[list] = mapped_column(JSON, default=list)
    outline: Mapped[list] = mapped_column(JSON, default=list)
    # key -> {content, status, versions: [{content, created_at, action}]}
    sections: Mapped[dict] = mapped_column(JSON, default=dict)
    # captured web pages, idea-lab output, integrity history, venue and checklist ticks (nullable: added after the table existed)
    workspace: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    references: Mapped[list[Reference]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="Reference.relevance.desc()"
    )


class Reference(Base):
    __tablename__ = "references"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("research_projects.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(Text)
    authors: Mapped[list] = mapped_column(JSON, default=list)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    venue: Mapped[str | None] = mapped_column(String(300), nullable=True)
    abstract: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(String(800), nullable=True)
    doi: Mapped[str | None] = mapped_column(String(200), nullable=True)
    citations: Mapped[int] = mapped_column(Integer, default=0)
    relevance: Mapped[float] = mapped_column(Float, default=0.0)
    provider: Mapped[str] = mapped_column(String(40), default="Manual")
    publication_type: Mapped[str] = mapped_column(String(40), default="Article")
    open_access: Mapped[bool] = mapped_column(Boolean, default=False)
    included: Mapped[bool] = mapped_column(Boolean, default=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    project: Mapped[ResearchProject] = relationship(back_populates="references")


class Deck(TimestampMixin, Base):
    """A generated presentation. `slides` is a list of layout-tagged slide dicts (see services/deck.py)."""

    __tablename__ = "decks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(300))
    subtitle: Mapped[str] = mapped_column(String(400), default="")
    theme: Mapped[str] = mapped_column(String(20), default="aurora")
    status: Mapped[str] = mapped_column(String(20), default="queued")
    slides: Mapped[list] = mapped_column(JSON, default=list)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class AgentMemory(TimestampMixin, Base):
    """Something the reading agent learned about the user (a goal, a preference, a struggle). Always visible and deletable."""

    __tablename__ = "agent_memories"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="fact")  # goal | preference | interest | struggle | fact
    text: Mapped[str] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(12), default="inferred")  # user | agent | inferred


class AgentEvent(Base):
    """A small behavioural signal for personalisation: quiz result, mood check-in, answer feedback, detected tone.

    Never holds the user's message text — only a label and numbers.
    """

    __tablename__ = "agent_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # quiz | feedback | checkin | affect | chat
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class ExtractionReport(TimestampMixin, Base):
    """A reader flagging text that was extracted wrongly (typo, missing, garbled), for quality follow-up."""

    __tablename__ = "extraction_reports"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    chapter_index: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(20), default="other")
    comment: Mapped[str] = mapped_column(Text, default="")


class PlaybackState(TimestampMixin, Base):
    """A listener's play queue and playlists, kept on the server so they follow the account across devices.

    Stored as one row per user: the queue is tiny, always read and written whole, and `client_updated_at`
    (epoch ms from the device that last changed it) gives a deterministic last-writer-wins merge.
    """

    __tablename__ = "playback_states"

    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    queue: Mapped[dict] = mapped_column(JSON, default=dict)  # {queue: [...], history: [...], shuffle, repeat}
    playlists: Mapped[list] = mapped_column(JSON, default=list)
    client_updated_at: Mapped[int] = mapped_column(BigInteger, default=0)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    event: Mapped[str] = mapped_column(String(40), index=True)
    ip: Mapped[str] = mapped_column(String(64), default="")
    agent: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class IdempotencyRecord(Base):
    """The stored response for an Idempotency-Key, so a retried request replays instead of repeating."""

    __tablename__ = "idempotency_records"

    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Card(TimestampMixin, Base):
    """A spaced-repetition flashcard (SM-2 scheduling state lives on the card)."""

    __tablename__ = "cards"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True)
    front: Mapped[str] = mapped_column(Text)
    back: Mapped[str] = mapped_column(Text)
    source: Mapped[dict] = mapped_column(JSON, default=dict)  # {highlight_id | chapter_index ...}: where the card came from
    ease: Mapped[float] = mapped_column(Float, default=2.5)
    interval_days: Mapped[int] = mapped_column(Integer, default=0)
    reps: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    last_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended: Mapped[bool] = mapped_column(Boolean, default=False)


class Quiz(TimestampMixin, Base):
    """A saved quiz: written by the AI from a document, by prompting, or by hand. Questions are a JSON list."""

    __tablename__ = "quizzes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    questions: Mapped[list] = mapped_column(JSON, default=list)
    source: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {kind: ai|manual|lesson, prompt, engine}
    attempts: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [{score, total, at}]


class QuizAnswer(Base):
    """One answered question and the paragraph it is about: what the study coach learns from."""

    __tablename__ = "quiz_answers"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    quiz_id: Mapped[str | None] = mapped_column(ForeignKey("quizzes.id", ondelete="SET NULL"), nullable=True, index=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=True, index=True)
    question: Mapped[str] = mapped_column(Text)
    score: Mapped[float] = mapped_column(Float)  # 0 wrong .. 1 right
    chapter_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paragraph_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class StudyPlan(TimestampMixin, Base):
    """A reader's plan up to an exam. Each day's tasks are fixed when that day starts, so ticking one off never reshuffles the rest."""

    __tablename__ = "study_plans"

    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    exam_date: Mapped[str] = mapped_column(String(10))  # YYYY-MM-DD, in the reader's own time zone
    document_ids: Mapped[list] = mapped_column(JSON, default=list)
    minutes_per_day: Mapped[int] = mapped_column(Integer, default=45)
    days: Mapped[dict] = mapped_column(JSON, default=dict)  # {"YYYY-MM-DD": [{id, kind, ..., done}]}


class ReviewLog(Base):
    __tablename__ = "review_logs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.id", ondelete="CASCADE"), index=True)
    grade: Mapped[str] = mapped_column(String(8))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


def aware(dt: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes and PostgreSQL aware ones; normalise both to UTC-aware before comparing."""
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class Collection(TimestampMixin, Base):
    __tablename__ = "collections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(String(300), default="")
    color: Mapped[str] = mapped_column(String(20), default="coral")


class CollectionItem(Base):
    __tablename__ = "collection_items"

    collection_id: Mapped[str] = mapped_column(ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, default=0)


class ShareLink(TimestampMixin, Base):
    """A public read-only link to a document's highlights. Only the token's hash is stored."""

    __tablename__ = "share_links"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    include_notes: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    views: Mapped[int] = mapped_column(Integer, default=0)
