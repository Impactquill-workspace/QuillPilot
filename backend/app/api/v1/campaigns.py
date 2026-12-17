"""Campaign lifecycle, scheduling, control, and retry API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.campaigns.models import Campaign
from app.campaigns.schemas import (
    CampaignActionResponse,
    CampaignCreateRequest,
    CampaignDetailResponse,
    CampaignSummary,
    FollowupSequenceSummary,
    FollowupStepInput,
    RetryFailedRequest,
)
from app.campaigns.service import (
    CampaignDomainError,
    add_followup_step,
    cancel_campaign,
    create_campaign,
    get_campaign_detail,
    get_owned_campaign,
    pause_campaign,
    resume_campaign,
    retry_failed_jobs,
    serialize_campaign,
    serialize_followup,
    start_campaign,
)
from app.database.session import get_db
from app.email_engine.queue.dispatcher import enqueue_campaign_jobs
from app.templates.renderer import TemplateRenderError

router = APIRouter(prefix="/campaigns", tags=["campaigns"])


@router.get("", response_model=list[CampaignSummary])
def list_campaigns(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CampaignSummary]:
    """List campaigns owned by the authenticated user."""
    campaigns = (
        db.query(Campaign)
        .filter(Campaign.user_id == current_user.id)
        .order_by(Campaign.created_at.desc())
        .all()
    )
    return [serialize_campaign(db, camp) for camp in campaigns]


@router.post("", response_model=CampaignSummary, status_code=status.HTTP_201_CREATED)
def create_new_campaign(
    payload: CampaignCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CampaignSummary:
    """Create a campaign (draft, scheduled, or immediately running)."""
    try:
        campaign = create_campaign(db=db, user=current_user, payload=payload)
    except CampaignDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except TemplateRenderError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    if campaign.status == "running":
        job_ids = [job.id for job in campaign.jobs if job.status == "queued"]
        enqueue_campaign_jobs(
            job_ids=job_ids,
            delay_min_seconds=campaign.delay_min_seconds,
            delay_max_seconds=campaign.delay_max_seconds,
        )

    return serialize_campaign(db, campaign)


@router.get("/{campaign_id}", response_model=CampaignDetailResponse)
def get_campaign(
    campaign_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CampaignDetailResponse:
    """Retrieve campaign details, recipient statuses, and failed job errors."""
    try:
        return get_campaign_detail(db=db, user=current_user, campaign_id=campaign_id)
    except CampaignDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/{campaign_id}/start", response_model=CampaignActionResponse)
def start_existing_campaign(
    campaign_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CampaignActionResponse:
    """Start a draft or scheduled campaign immediately."""
    try:
        campaign, job_ids = start_campaign(db=db, user=current_user, campaign_id=campaign_id)
    except CampaignDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    enqueue_campaign_jobs(
        job_ids=job_ids,
        delay_min_seconds=campaign.delay_min_seconds,
        delay_max_seconds=campaign.delay_max_seconds,
    )
    return CampaignActionResponse(
        campaign=serialize_campaign(db, campaign),
        affected_jobs=len(job_ids),
        message=f"Campaign started ({len(job_ids)} job(s) queued).",
    )


@router.post("/{campaign_id}/pause", response_model=CampaignActionResponse)
def pause_existing_campaign(
    campaign_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CampaignActionResponse:
    """Pause a running or scheduled campaign."""
    try:
        campaign = pause_campaign(db=db, user=current_user, campaign_id=campaign_id)
    except CampaignDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return CampaignActionResponse(
        campaign=serialize_campaign(db, campaign),
        affected_jobs=0,
        message="Campaign paused.",
    )


@router.post("/{campaign_id}/resume", response_model=CampaignActionResponse)
def resume_existing_campaign(
    campaign_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CampaignActionResponse:
    """Resume a paused campaign."""
    try:
        campaign, job_ids = resume_campaign(db=db, user=current_user, campaign_id=campaign_id)
    except CampaignDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    enqueue_campaign_jobs(
        job_ids=job_ids,
        delay_min_seconds=campaign.delay_min_seconds,
        delay_max_seconds=campaign.delay_max_seconds,
    )
    return CampaignActionResponse(
        campaign=serialize_campaign(db, campaign),
        affected_jobs=len(job_ids),
        message=f"Campaign resumed ({len(job_ids)} job(s) re-queued).",
    )


@router.post("/{campaign_id}/cancel", response_model=CampaignActionResponse)
def cancel_existing_campaign(
    campaign_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CampaignActionResponse:
    """Cancel a campaign and stop all pending jobs."""
    try:
        campaign, cancelled_count = cancel_campaign(db=db, user=current_user, campaign_id=campaign_id)
    except CampaignDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return CampaignActionResponse(
        campaign=serialize_campaign(db, campaign),
        affected_jobs=cancelled_count,
        message=f"Campaign cancelled ({cancelled_count} pending job(s) stopped).",
    )


@router.post("/{campaign_id}/retry-failed", response_model=CampaignActionResponse)
def retry_campaign_failed_jobs(
    campaign_id: str,
    payload: RetryFailedRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CampaignActionResponse:
    """Re-queue failed jobs for safe retry."""
    include_ambiguous = bool(payload.include_ambiguous) if payload else False
    try:
        campaign, job_ids = retry_failed_jobs(
            db=db,
            user=current_user,
            campaign_id=campaign_id,
            include_ambiguous=include_ambiguous,
        )
    except CampaignDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    enqueue_campaign_jobs(
        job_ids=job_ids,
        delay_min_seconds=campaign.delay_min_seconds,
        delay_max_seconds=campaign.delay_max_seconds,
    )
    return CampaignActionResponse(
        campaign=serialize_campaign(db, campaign),
        affected_jobs=len(job_ids),
        message=f"Re-queued {len(job_ids)} failed job(s).",
    )


@router.get("/{campaign_id}/followups", response_model=list[FollowupSequenceSummary])
def list_campaign_followups(
    campaign_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[FollowupSequenceSummary]:
    """List automated follow-up steps configured on a campaign."""
    try:
        campaign = get_owned_campaign(db, current_user.id, campaign_id)
    except CampaignDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return [serialize_followup(seq) for seq in campaign.followup_sequences]


@router.post(
    "/{campaign_id}/followups",
    response_model=FollowupSequenceSummary,
    status_code=status.HTTP_201_CREATED,
)
def add_campaign_followup(
    campaign_id: str,
    payload: FollowupStepInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FollowupSequenceSummary:
    """Add an automated follow-up step to a campaign."""
    try:
        seq = add_followup_step(db=db, user=current_user, campaign_id=campaign_id, step=payload)
    except CampaignDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return serialize_followup(seq)
