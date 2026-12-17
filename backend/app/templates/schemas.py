"""Pydantic schemas for reusable templates and mail-merge recipient previews."""

from datetime import datetime

from pydantic import BaseModel, Field


class EmailTemplateCreateRequest(BaseModel):
    """Create a reusable Jinja2 email template."""

    name: str = Field(min_length=1, max_length=255)
    subject_template: str = Field(min_length=1, max_length=998)
    html_body_template: str = Field(min_length=1)
    text_body_template: str | None = None


class EmailTemplateUpdateRequest(BaseModel):
    """Update an existing email template."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    subject_template: str | None = Field(default=None, min_length=1, max_length=998)
    html_body_template: str | None = Field(default=None, min_length=1)
    text_body_template: str | None = None


class EmailTemplateSummary(BaseModel):
    """Serialized email template record."""

    id: str
    name: str
    subject_template: str
    html_body_template: str
    text_body_template: str | None = None
    variables: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class MailMergePreviewRequest(BaseModel):
    """Render preview for a saved template or inline template against a contact list."""

    contact_list_id: str
    contact_ids: list[str] | None = None
    template_id: str | None = None
    subject_template: str | None = Field(default=None, max_length=998)
    html_body_template: str | None = None
    text_body_template: str | None = None
    limit: int = Field(default=10, ge=1, le=50)


class RecipientPreviewItem(BaseModel):
    """Personalized preview output for one recipient."""

    contact_id: str
    email: str
    rendered_subject: str
    rendered_html: str
    rendered_text: str | None = None
    missing_variables: list[str] = Field(default_factory=list)


class MailMergePreviewResponse(BaseModel):
    """Batch of rendered per-recipient previews."""

    contact_list_id: str
    total_previewed: int
    variables_detected: list[str] = Field(default_factory=list)
    previews: list[RecipientPreviewItem]


class TemplateAnalyzeRequest(BaseModel):
    """Request payload for QuillPilot Spam Solver / Link Checker / Analyzer checks."""

    subject_template: str = Field(default="", max_length=998)
    html_body_template: str = Field(default="")


class AnalyzedLinkItem(BaseModel):
    """Link inspection result for Link Checker."""

    url: str
    valid: bool
    note: str


class TemplateAnalyzeResponse(BaseModel):
    """Deliverability, spam heuristic, link checker, and merge-tag audit."""

    spam_score: int
    grade: str
    warnings: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    links: list[AnalyzedLinkItem] = Field(default_factory=list)
    has_unsubscribe_tag: bool
    image_count: int
    word_count: int
    variables_detected: list[str] = Field(default_factory=list)
