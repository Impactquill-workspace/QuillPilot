"""Sandboxed Jinja2 & QuillPilot single-brace merge-tag validation and rendering."""

from dataclasses import dataclass
import json
import re
from typing import Any

from jinja2 import TemplateSyntaxError, Undefined, meta
from jinja2.sandbox import SandboxedEnvironment

from app.contacts.models import Contact


class _SoftUndefined(Undefined):
    """Render undefined merge tags as empty string even under HTML autoescape."""

    def __str__(self) -> str:
        return ""

    def __html__(self) -> str:
        return ""


_HTML_ENV = SandboxedEnvironment(autoescape=True, undefined=_SoftUndefined)
_TEXT_ENV = SandboxedEnvironment(autoescape=False, undefined=_SoftUndefined)

# Match QuillPilot single-brace tags like {first_name}, { FirstName }, or {first_name|there},
# ignoring Jinja2 {{ ... }}, {% ... %}, {# ... #}, and CSS blocks containing ':' or ';'.
QUILLPILOT_TAG_PATTERN = re.compile(
    r"(?<!\{)\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:\|([^{}\n:;]*))?\}(?!\})"
)
DOUBLE_BRACE_VAR_PATTERN = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")


class TemplateRenderError(ValueError):
    """Raised when template syntax is invalid or rendering fails."""


@dataclass(frozen=True)
class RenderedEmailContent:
    """Personalized subject and body rendered for a single contact."""

    subject: str
    html_body: str
    text_body: str | None
    missing_variables: list[str]


def normalize_quillpilot_syntax(template_text: str) -> str:
    """Convert QuillPilot single-brace tags ({first_name|there}) and normalize {{Var}} casing."""

    def _replace_single(match: re.Match[str]) -> str:
        var_name = match.group(1).strip().lower()
        fallback = match.group(2)
        if fallback is not None:
            escaped_default = json.dumps(fallback)
            return f"{{{{ {var_name} | default({escaped_default}, true) }}}}"
        return f"{{{{ {var_name} }}}}"

    converted = QUILLPILOT_TAG_PATTERN.sub(_replace_single, template_text)
    return DOUBLE_BRACE_VAR_PATTERN.sub(lambda m: f"{{{{ {m.group(1).lower()} }}}}", converted)


def validate_template_syntax(*templates: str | None) -> None:
    """Validate Jinja2/QuillPilot merge syntax across subject, HTML body, and optional text body."""
    for tpl in templates:
        if not tpl:
            continue
        normalized = normalize_quillpilot_syntax(tpl)
        try:
            _TEXT_ENV.parse(normalized)
        except TemplateSyntaxError as exc:
            raise TemplateRenderError(
                f"Template syntax error at line {exc.lineno}: {exc.message}"
            ) from exc


def extract_template_variables(*templates: str | None) -> set[str]:
    """Return set of undeclared template variables used across Jinja2 and QuillPilot tags."""
    variables: set[str] = set()
    for tpl in templates:
        if not tpl:
            continue
        normalized = normalize_quillpilot_syntax(tpl)
        parsed = _TEXT_ENV.parse(normalized)
        variables.update(meta.find_undeclared_variables(parsed))
    return variables


def build_contact_context(contact: Contact) -> dict[str, Any]:
    """Build merge context dictionary for a Contact record."""
    first = (contact.first_name or "").strip()
    last = (contact.last_name or "").strip()
    full_name = " ".join(part for part in (first, last) if part)

    context: dict[str, Any] = {}
    if isinstance(contact.custom_fields, dict):
        for k, v in contact.custom_fields.items():
            raw_key = str(k)
            context[raw_key] = v
            context[raw_key.lower()] = v
            context[re.sub(r"[^a-zA-Z0-9_]+", "_", raw_key.lower()).strip("_")] = v

    company_val = (contact.company or "").strip()
    core_fields = {
        "email": contact.email,
        "Email": contact.email,
        "email_address": contact.email,
        "emailaddress": contact.email,
        "EmailAddress": contact.email,
        "first_name": first,
        "firstname": first,
        "FirstName": first,
        "firstName": first,
        "last_name": last,
        "lastname": last,
        "LastName": last,
        "lastName": last,
        "full_name": full_name,
        "fullname": full_name,
        "FullName": full_name,
        "company": company_val,
        "Company": company_val,
        "company_name": company_val,
        "unsubscribe_url": "{{unsubscribe_url}}",
        "unsubscribe": "{{unsubscribe_url}}",
    }
    context.update(core_fields)
    return context


def render_for_contact(
    subject_template: str,
    html_body_template: str,
    contact: Contact,
    text_body_template: str | None = None,
) -> RenderedEmailContent:
    """Render personalized email content for a single contact."""
    validate_template_syntax(subject_template, html_body_template, text_body_template)
    context = build_contact_context(contact)

    norm_subject = normalize_quillpilot_syntax(subject_template)
    norm_html = normalize_quillpilot_syntax(html_body_template)
    norm_text = normalize_quillpilot_syntax(text_body_template) if text_body_template else None

    referenced_vars = extract_template_variables(norm_subject, norm_html, norm_text)
    reserved_vars = {"unsubscribe_url", "unsubscribe"}
    missing_variables = sorted(
        var
        for var in referenced_vars
        if var not in reserved_vars and not str(context.get(var) or "").strip()
    )

    try:
        rendered_subject = _TEXT_ENV.from_string(norm_subject).render(**context).strip()
        rendered_html = _HTML_ENV.from_string(norm_html).render(**context)
        rendered_text = _TEXT_ENV.from_string(norm_text).render(**context) if norm_text else None
    except Exception as exc:
        raise TemplateRenderError(f"Failed to render template: {exc}") from exc

    return RenderedEmailContent(
        subject=rendered_subject,
        html_body=rendered_html,
        text_body=rendered_text,
        missing_variables=missing_variables,
    )
