"""Reusable email template CRUD and mail-merge recipient preview endpoints."""

import html
import re
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.contacts.models import Contact, ContactList
from app.database.session import get_db
from app.templates.models import EmailTemplate
from app.templates.renderer import (
    TemplateRenderError,
    extract_template_variables,
    render_for_contact,
    validate_template_syntax,
)
from app.templates.schemas import (
    AnalyzedLinkItem,
    EmailTemplateCreateRequest,
    EmailTemplateSummary,
    EmailTemplateUpdateRequest,
    MailMergePreviewRequest,
    MailMergePreviewResponse,
    RecipientPreviewItem,
    TemplateAnalyzeRequest,
    TemplateAnalyzeResponse,
)

SPAM_TRIGGER_WORDS = (
    "act now",
    "free money",
    "guaranteed",
    "urgent",
    "100% free",
    "click below",
    "winner",
    "risk-free",
    "no obligation",
    "buy direct",
)
HREF_RE = re.compile(r'href\s*=\s*(["\'])(.*?)\1', re.IGNORECASE)
IMG_RE = re.compile(r"<img\b", re.IGNORECASE)

router = APIRouter(prefix="/templates", tags=["templates"])


def _serialize_template(tpl: EmailTemplate) -> EmailTemplateSummary:
    variables = sorted(
        extract_template_variables(
            tpl.subject_template,
            tpl.html_body_template,
            tpl.text_body_template,
        )
    )
    return EmailTemplateSummary(
        id=tpl.id,
        name=tpl.name,
        subject_template=tpl.subject_template,
        html_body_template=tpl.html_body_template,
        text_body_template=tpl.text_body_template,
        variables=variables,
        created_at=tpl.created_at,
        updated_at=tpl.updated_at,
    )


def _get_owned_template(db: Session, user_id: str, template_id: str) -> EmailTemplate:
    tpl = (
        db.query(EmailTemplate)
        .filter(EmailTemplate.id == template_id, EmailTemplate.user_id == user_id)
        .first()
    )
    if not tpl:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found.")
    return tpl


@router.get("", response_model=list[EmailTemplateSummary])
def list_templates(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[EmailTemplateSummary]:
    """List saved email templates owned by the user."""
    items = (
        db.query(EmailTemplate)
        .filter(EmailTemplate.user_id == current_user.id)
        .order_by(EmailTemplate.updated_at.desc())
        .all()
    )
    return [_serialize_template(item) for item in items]


@router.post("", response_model=EmailTemplateSummary, status_code=status.HTTP_201_CREATED)
def create_template(
    payload: EmailTemplateCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EmailTemplateSummary:
    """Validate and save a reusable Jinja2 email template."""
    try:
        validate_template_syntax(
            payload.subject_template,
            payload.html_body_template,
            payload.text_body_template,
        )
    except TemplateRenderError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    tpl = EmailTemplate(
        user_id=current_user.id,
        name=payload.name.strip(),
        subject_template=payload.subject_template,
        html_body_template=payload.html_body_template,
        text_body_template=payload.text_body_template,
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return _serialize_template(tpl)


@router.get("/{template_id}", response_model=EmailTemplateSummary)
def get_template(
    template_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EmailTemplateSummary:
    """Retrieve a single saved template."""
    tpl = _get_owned_template(db, current_user.id, template_id)
    return _serialize_template(tpl)


@router.put("/{template_id}", response_model=EmailTemplateSummary)
def update_template(
    template_id: str,
    payload: EmailTemplateUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EmailTemplateSummary:
    """Update and re-validate an existing email template."""
    tpl = _get_owned_template(db, current_user.id, template_id)
    next_subject = payload.subject_template if payload.subject_template is not None else tpl.subject_template
    next_html = payload.html_body_template if payload.html_body_template is not None else tpl.html_body_template
    next_text = payload.text_body_template if payload.text_body_template is not None else tpl.text_body_template

    try:
        validate_template_syntax(next_subject, next_html, next_text)
    except TemplateRenderError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    if payload.name is not None:
        tpl.name = payload.name.strip()
    tpl.subject_template = next_subject
    tpl.html_body_template = next_html
    tpl.text_body_template = next_text

    db.commit()
    db.refresh(tpl)
    return _serialize_template(tpl)


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_template(
    template_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete a saved template."""
    tpl = _get_owned_template(db, current_user.id, template_id)
    db.delete(tpl)
    db.commit()


@router.post("/preview", response_model=MailMergePreviewResponse)
def preview_mail_merge(
    payload: MailMergePreviewRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MailMergePreviewResponse:
    """Render personalized previews for selected contacts in a list."""
    contact_list = (
        db.query(ContactList)
        .filter(
            ContactList.id == payload.contact_list_id,
            ContactList.user_id == current_user.id,
        )
        .first()
    )
    if not contact_list:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact list not found.")

    subject_tpl = payload.subject_template
    html_tpl = payload.html_body_template
    text_tpl = payload.text_body_template

    if payload.template_id:
        saved = _get_owned_template(db, current_user.id, payload.template_id)
        subject_tpl = subject_tpl or saved.subject_template
        html_tpl = html_tpl or saved.html_body_template
        text_tpl = text_tpl if text_tpl is not None else saved.text_body_template

    if not subject_tpl or not html_tpl:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide template_id or both subject_template and html_body_template.",
        )

    try:
        validate_template_syntax(subject_tpl, html_tpl, text_tpl)
    except TemplateRenderError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    query = db.query(Contact).filter(Contact.contact_list_id == contact_list.id)
    if payload.contact_ids:
        query = query.filter(Contact.id.in_(payload.contact_ids))

    contacts = query.order_by(Contact.created_at.asc()).limit(payload.limit).all()
    variables_detected = sorted(extract_template_variables(subject_tpl, html_tpl, text_tpl))

    previews: list[RecipientPreviewItem] = []
    for contact in contacts:
        rendered = render_for_contact(
            subject_template=subject_tpl,
            html_body_template=html_tpl,
            text_body_template=text_tpl,
            contact=contact,
        )
        previews.append(
            RecipientPreviewItem(
                contact_id=contact.id,
                email=contact.email,
                rendered_subject=rendered.subject,
                rendered_html=rendered.html_body,
                rendered_text=rendered.text_body,
                missing_variables=rendered.missing_variables,
            )
        )

    return MailMergePreviewResponse(
        contact_list_id=contact_list.id,
        total_previewed=len(previews),
        variables_detected=variables_detected,
        previews=previews,
    )


@router.post("/analyze", response_model=TemplateAnalyzeResponse)
def analyze_template(
    payload: TemplateAnalyzeRequest,
    current_user: User = Depends(get_current_user),
) -> TemplateAnalyzeResponse:
    """Run QuillPilot Spam Solver, Link Checker, and merge-tag audit."""
    _ = current_user
    subject = payload.subject_template.strip()
    body = payload.html_body_template
    plain = html.unescape(re.sub(r"<[^>]+>", " ", body)).strip()
    words = [w for w in plain.split() if w]
    combined = f"{subject} {plain}".lower()

    warnings: list[str] = []
    recommendations: list[str] = []
    penalty = 0

    if not subject:
        warnings.append("Subject line is empty.")
        penalty += 25
    elif len(subject) > 75:
        recommendations.append("Keep subject line under ~65 characters for better mobile inbox preview.")
        penalty += 5

    if subject and subject == subject.upper() and any(ch.isalpha() for ch in subject):
        warnings.append("ALL-CAPS subject line can trigger spam filters.")
        penalty += 15
    if subject.count("!") >= 2 or "$$" in combined:
        warnings.append("Excessive exclamation marks or currency symbols detected.")
        penalty += 10

    matched_triggers = [phrase for phrase in SPAM_TRIGGER_WORDS if phrase in combined]
    if matched_triggers:
        warnings.append(f"Potential spam trigger phrases: {', '.join(matched_triggers)}")
        penalty += min(25, len(matched_triggers) * 8)

    links: list[AnalyzedLinkItem] = []
    for match in HREF_RE.finditer(body):
        raw_url = html.unescape(match.group(2)).strip()
        if "unsubscribe" in raw_url.lower():
            links.append(AnalyzedLinkItem(url=raw_url, valid=True, note="Unsubscribe placeholder"))
            continue
        parsed = urlparse(raw_url)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            links.append(AnalyzedLinkItem(url=raw_url, valid=True, note="Valid URL"))
        else:
            links.append(AnalyzedLinkItem(url=raw_url, valid=False, note="Invalid or non-HTTP link"))
            warnings.append(f"Broken or non-HTTP link found: {raw_url}")
            penalty += 10

    image_count = len(IMG_RE.findall(body))
    if image_count > 3 and len(words) < 40:
        warnings.append("High image-to-text ratio may increase Promotions/Spam placement.")
        penalty += 10

    has_unsub = "{unsubscribe_url}" in body or "{{unsubscribe_url}}" in body or "{unsubscribe}" in body
    if not has_unsub:
        recommendations.append("Auto unsubscribe footer will be added on send (or insert Unsubscribe Link manually).")

    try:
        variables = sorted(extract_template_variables(subject, body))
    except TemplateRenderError as exc:
        warnings.append(f"Template syntax issue: {exc}")
        variables = []
        penalty += 20

    spam_score = min(100, penalty)
    grade = "A" if spam_score <= 15 else "B" if spam_score <= 35 else "C" if spam_score <= 60 else "D"
    return TemplateAnalyzeResponse(
        spam_score=spam_score,
        grade=grade,
        warnings=warnings,
        recommendations=recommendations,
        links=links,
        has_unsubscribe_tag=has_unsub,
        image_count=image_count,
        word_count=len(words),
        variables_detected=variables,
    )
