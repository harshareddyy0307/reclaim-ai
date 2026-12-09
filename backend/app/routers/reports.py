"""Report submission, browsing, detail view, and AI image analysis endpoints."""

from __future__ import annotations

import hashlib
import json
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse

from app.agents.intake import IntakeInput
from app.config import Settings
from app.dependencies import (
    assert_same_org,
    enforce_csrf,
    enforce_rate_limit,
    get_app_settings,
    get_current_user,
    get_optional_user,
    get_orchestrator,
    get_repo,
    to_public_report,
)
from app.models.schemas import (
    DetectiveAssistRequest,
    ImageAnalysisOut,
    PageOut,
    PublicReportOut,
    UserOut,
)
from app.services.detective import ConversationalDetectiveService
from app.services.orchestrator import WorkflowOrchestrator
from app.storage.base import Repository
from app.storage.media import (
    ImageValidationError,
    ProcessedImage,
    read_upload_bounded,
    validate_and_sanitize_image,
)

router = APIRouter(tags=["reports"])


def _safe_process_upload(
    raw_bytes: Optional[bytes],
    settings: Settings,
) -> Optional[ProcessedImage]:
    if raw_bytes is None:
        return None
    try:
        return validate_and_sanitize_image(
            raw_bytes,
            max_bytes=settings.max_upload_bytes,
            max_dimension=settings.max_image_dimension,
            normalized_max_dimension=settings.normalized_image_max_dimension,
        )
    except ImageValidationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.get("/reports", response_model=PageOut)
def list_reports(
    scope: str = Query(default="public", pattern="^(public|mine)$"),
    kind: str = Query(default=""),
    category: str = Query(default=""),
    orgId: str = Query(default=""),
    q: str = Query(default="", max_length=140),
    page: int = Query(default=1, ge=1, le=500),
    settings: Settings = Depends(get_app_settings),
    user: Optional[UserOut] = Depends(get_optional_user),
    repo: Repository = Depends(get_repo),
) -> PageOut:
    if scope == "mine" and user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "unauthenticated", "message": "Sign in required."},
        )
    if kind and kind not in ("lost", "found"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "validation_failed", "message": "Invalid report kind filter."},
        )
    # Signed-in users are strictly scoped to their own organization; signed-out public browse uses selected org or default
    target_org = user.orgId if user is not None else (orgId.strip() or settings.default_org_id)
    page_size = 12
    items, total = repo.list_reports(
        scope=scope,
        org_id=target_org,
        user_id=user.id if user else None,
        kind=kind,
        category=category,
        q=q,
        page=page,
        page_size=page_size,
    )
    return PageOut(
        items=[to_public_report(r).model_dump() for r in items],
        total=total,
        page=page,
        pageSize=page_size,
    )


@router.get("/reports/{report_id}", response_model=PublicReportOut)
def get_report(
    report_id: str,
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> PublicReportOut:
    report = repo.get_report(report_id)
    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Report not found."},
        )
    assert_same_org(report, user)

    authorized = report["user_id"] == user.id or user.role == "admin"
    if not authorized:
        # Also authorize if user participates in a match or notification referencing this report
        matches, _ = repo.list_matches(org_id=user.orgId, user_id=user.id, page=1, page_size=1000)
        if any(m["lost_id"] == report_id or m["found_id"] == report_id for m in matches):
            authorized = True
    if not authorized:
        notes, _ = repo.list_notifications(user_id=user.id, page=1, page_size=1000)
        if any(n["report_id"] == report_id for n in notes):
            authorized = True

    if not authorized:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Access to this report is restricted."},
        )
    return to_public_report(report)


async def _handle_create_report(
    *,
    kind: str,
    name: str,
    category: str,
    brand: str,
    colour: str,
    description: str,
    campus: str,
    building: str,
    location: str,
    date: str,
    time: str,
    features: str,
    marks: str,
    image: Optional[UploadFile],
    proof: Optional[UploadFile],
    idempotency_key: Optional[str],
    user: UserOut,
    settings: Settings,
    repo: Repository,
    orchestrator: WorkflowOrchestrator,
):
    try:
        image_bytes = await read_upload_bounded(image, settings.max_upload_bytes) if image is not None else None
        proof_bytes = await read_upload_bounded(proof, settings.max_upload_bytes) if proof is not None else None
    except ImageValidationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    processed_image = _safe_process_upload(image_bytes, settings)
    processed_proof = _safe_process_upload(proof_bytes, settings)

    endpoint_tag = f"/reports/{kind}"
    clean_idem = (idempotency_key or "").strip()[:128]
    payload_hash = hashlib.sha256(
        json.dumps(
            {
                "kind": kind,
                "name": name,
                "category": category,
                "brand": brand,
                "colour": colour,
                "description": description,
                "campus": campus,
                "building": building,
                "location": location,
                "date": date,
                "time": time,
                "features": features,
                "marks": marks,
                "img": processed_image.content_hash if processed_image else None,
                "prf": processed_proof.content_hash if processed_proof else None,
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    if clean_idem:
        existing_idem = repo.get_idempotency(user.id, endpoint_tag, clean_idem)
        if existing_idem:
            if existing_idem["payload_hash"] != payload_hash:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "idempotency_conflict",
                        "message": "Idempotency-Key was already used with different report data.",
                    },
                )
            return JSONResponse(
                content=json.loads(existing_idem["response_json"]),
                status_code=int(existing_idem["status_code"]),
            )

    intake_out, saved_report = await orchestrator.run_report_submission(
        org_id=user.orgId,
        user_id=user.id,
        intake_input=IntakeInput(
            org_id=user.orgId,
            user_id=user.id,
            kind=kind,
            name=name,
            category=category,
            brand=brand,
            colour=colour,
            description=description,
            campus=campus,
            building=building,
            location=location,
            date=date,
            time=time,
            features=features,
            marks=marks,
        ),
        processed_image=processed_image,
        processed_proof=processed_proof,
    )

    if not intake_out.valid or not saved_report:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "validation_failed",
                "message": " ".join(intake_out.errors) or "Invalid report fields.",
            },
        )

    out_payload = to_public_report(saved_report).model_dump()
    if clean_idem:
        repo.save_idempotency(
            user.id,
            endpoint_tag,
            clean_idem,
            payload_hash,
            json.dumps(out_payload),
            status.HTTP_201_CREATED,
        )
    return JSONResponse(content=out_payload, status_code=status.HTTP_201_CREATED)


@router.post(
    "/reports/lost",
    response_model=PublicReportOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("create_report", use_mutation_limit=True))],
)
async def create_lost_report(
    name: str = Form(...),
    category: str = Form(...),
    brand: str = Form(default=""),
    colour: str = Form(default=""),
    description: str = Form(...),
    campus: str = Form(...),
    building: str = Form(default=""),
    location: str = Form(default=""),
    date: str = Form(...),
    time: str = Form(default=""),
    features: str = Form(default=""),
    marks: str = Form(default=""),
    image: Optional[UploadFile] = File(default=None),
    proof: Optional[UploadFile] = File(default=None),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    user: UserOut = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
    orchestrator: WorkflowOrchestrator = Depends(get_orchestrator),
):
    return await _handle_create_report(
        kind="lost",
        name=name,
        category=category,
        brand=brand,
        colour=colour,
        description=description,
        campus=campus,
        building=building,
        location=location,
        date=date,
        time=time,
        features=features,
        marks=marks,
        image=image,
        proof=proof,
        idempotency_key=idempotency_key,
        user=user,
        settings=settings,
        repo=repo,
        orchestrator=orchestrator,
    )


@router.post(
    "/reports/found",
    response_model=PublicReportOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("create_report", use_mutation_limit=True))],
)
async def create_found_report(
    name: str = Form(...),
    category: str = Form(...),
    brand: str = Form(default=""),
    colour: str = Form(default=""),
    description: str = Form(...),
    campus: str = Form(...),
    building: str = Form(default=""),
    location: str = Form(default=""),
    date: str = Form(...),
    time: str = Form(default=""),
    features: str = Form(default=""),
    marks: str = Form(default=""),
    image: Optional[UploadFile] = File(default=None),
    proof: Optional[UploadFile] = File(default=None),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    user: UserOut = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
    orchestrator: WorkflowOrchestrator = Depends(get_orchestrator),
):
    return await _handle_create_report(
        kind="found",
        name=name,
        category=category,
        brand=brand,
        colour=colour,
        description=description,
        campus=campus,
        building=building,
        location=location,
        date=date,
        time=time,
        features=features,
        marks=marks,
        image=image,
        proof=proof,
        idempotency_key=idempotency_key,
        user=user,
        settings=settings,
        repo=repo,
        orchestrator=orchestrator,
    )


@router.post(
    "/images/analyze",
    response_model=ImageAnalysisOut,
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("image_analyze", 20))],
)
async def analyze_image(
    image: UploadFile = File(...),
    user: UserOut = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    orchestrator: WorkflowOrchestrator = Depends(get_orchestrator),
) -> ImageAnalysisOut:
    try:
        raw = await read_upload_bounded(image, settings.max_upload_bytes)
    except ImageValidationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    processed = _safe_process_upload(raw, settings)
    assert processed is not None
    result = await orchestrator.run_image_analysis(org_id=user.orgId, user_id=user.id, processed=processed)
    return ImageAnalysisOut(
        id=result["id"],
        status=result["status"],
        suggestions=result.get("suggestions"),
        message=result.get("message"),
    )


@router.get("/images/analyze/{analysis_id}", response_model=ImageAnalysisOut)
def get_image_analysis(
    analysis_id: str,
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> ImageAnalysisOut:
    rec = repo.get_analysis(analysis_id)
    if not rec:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Analysis job not found."},
        )
    assert_same_org(rec, user)
    if rec["user_id"] != user.id and user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Access denied."},
        )
    return ImageAnalysisOut(
        id=rec["id"],
        status=rec["status"],
        suggestions=rec.get("suggestions"),
        message=rec.get("message"),
    )


@router.post(
    "/reports/detective",
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("detective_assist", 30))],
)
async def conversational_detective(
    payload: DetectiveAssistRequest,
    user: UserOut = Depends(get_current_user),
    orchestrator: WorkflowOrchestrator = Depends(get_orchestrator),
) -> dict:
    """Conversational AI Detective extracting a draft report for explicit user confirmation."""
    service = ConversationalDetectiveService(orchestrator.gemini)
    return await service.extract_draft(
        user_id=user.id,
        kind=payload.kind,
        message=payload.message,
        language=payload.language,
        timezone_name=payload.timezone,
        timezone_confirmed=payload.timezoneConfirmed,
        current_draft=payload.currentDraft,
    )
