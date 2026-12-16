import logging
from typing import Optional
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, func, update
from pydantic import BaseModel, ValidationError

from app.db.database import get_db
from app.api.dependencies import get_current_user, verify_citizen
from app.schemas.requests import ReportIssueValidation
from app.services.complaint_service import complaint_service
from app.services.reward_service import reward_service
from app.services.storage_service import BaseStorageService, StorageError, get_storage_service
from app.services.waste_vision_service import analyze_waste_image
from app.api.v1.drivers import validate_proof_image
from app.core.limiter import limiter
from app.models.domain import Complaint, DriverTask, User

logger = logging.getLogger(__name__)
router = APIRouter()


def _resolve_storage(request: Request) -> BaseStorageService:
    provider = request.app.dependency_overrides.get(get_storage_service, get_storage_service)
    return provider()


async def _load_stored_image(storage: BaseStorageService, prefix: str) -> Optional[object]:
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        key = f"{prefix}{ext}"
        if await storage.exists(key):
            return await storage.get_file(key)
    return None


@router.post("/report_issue")
async def report_issue(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(verify_citizen),
):
    storage = _resolve_storage(request)
    content_type = (request.headers.get("content-type") or "").lower()
    file_bytes: Optional[bytes] = None
    verified_ext: Optional[str] = None
    photo_mime: Optional[str] = None

    if "multipart/form-data" in content_type:
        form = await request.form()
        raw_lat = form.get("lat")
        raw_lng = form.get("lng")
        try:
            report_data = ReportIssueValidation(
                zone=str(form.get("zone") or ""),
                area=str(form.get("area") or ""),
                lat=float(raw_lat) if raw_lat not in (None, "", "null") else None,
                lng=float(raw_lng) if raw_lng not in (None, "", "null") else None,
                waste_type=str(form.get("waste_type") or "General"),
                severity_level=str(form.get("severity_level") or "MEDIUM"),
                description=str(form.get("description")) if form.get("description") not in (None, "") else None,
            )
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))

        waste_photo = form.get("waste_photo")
        if waste_photo is not None and hasattr(waste_photo, "read") and getattr(waste_photo, "filename", None):
            file_bytes = await waste_photo.read()
            verified_ext = validate_proof_image(
                file_bytes=file_bytes,
                filename=waste_photo.filename,
                content_type=getattr(waste_photo, "content_type", None),
            )
            photo_mime = getattr(waste_photo, "content_type", None) or (
                "image/jpeg" if verified_ext in (".jpg", ".jpeg")
                else "image/png" if verified_ext == ".png"
                else "image/webp"
            )
    else:
        try:
            body = await request.json()
            report_data = ReportIssueValidation.model_validate(body)
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    # create_complaint returns {"id": ..., "points": ...} — no ORM object to expire
    result = await complaint_service.create_complaint(
        db=db,
        citizen_id=current_user.id,
        data=report_data.model_dump()
    )
    complaint_id = result["id"]
    before_photo_url: Optional[str] = None

    if file_bytes is not None and verified_ext is not None:
        storage_key = f"complaints/complaint_{complaint_id}{verified_ext}"
        try:
            await storage.save_file(
                key=storage_key,
                content=file_bytes,
                content_type=photo_mime,
            )
            before_photo_url = f"/api/citizen/complaint_photo/{complaint_id}"
            await db.execute(
                update(Complaint)
                .where(Complaint.id == complaint_id)
                .values(before_photo_url=before_photo_url)
            )
            await db.commit()
        except StorageError:
            logger.exception("Failed to save citizen waste photo for complaint %s", complaint_id)
            raise HTTPException(status_code=500, detail="Failed to persist waste photo")
        except Exception:
            await db.rollback()
            try:
                await storage.delete_file(storage_key)
            except Exception:
                pass
            logger.exception("Failed to link waste photo for complaint %s", complaint_id)
            raise HTTPException(status_code=500, detail="Failed to link waste photo")

    return {
        "message": "Issue reported successfully. Awaiting municipal review.",
        "id": complaint_id,
        "points": result["points"],
        "before_photo_url": before_photo_url,
    }


@router.post("/analyze_waste_photo")
@limiter.limit("20/minute")
async def analyze_waste_photo_endpoint(
    request: Request,
    waste_photo: UploadFile = File(...),
    current_user: User = Depends(verify_citizen),
):
    """
    Live reality check for a citizen's Before waste photo.
    Validates image format/size and runs Gemini Vision (if configured) or local CV analysis.
    """
    file_bytes = await waste_photo.read()
    verified_ext = validate_proof_image(
        file_bytes=file_bytes,
        filename=waste_photo.filename or "upload.jpg",
        content_type=waste_photo.content_type,
    )
    mime = waste_photo.content_type or (
        "image/jpeg" if verified_ext in (".jpg", ".jpeg")
        else "image/png" if verified_ext == ".png"
        else "image/webp"
    )
    analysis = await analyze_waste_image(file_bytes, mime)
    return analysis



@router.get("/my_reports")
async def get_my_reports(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(verify_citizen)
):
    complaints = await complaint_service.get_citizen_complaints(db, current_user.id)
    # Serialize ORM objects to dicts
    result = []
    for c in complaints:
        result.append({
            "id": c.id,
            "zone": c.zone,
            "area": c.area,
            "description": c.description,
            "waste_type": c.waste_type,
            "severity_level": c.severity_level,
            "status": c.status,
            "lat": c.lat,
            "lng": c.lng,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "before_photo_url": c.before_photo_url,
            "proof_photo_url": c.proof_photo_url,
        })
    return {"reports": result}


@router.get("/complaint_photo/{complaint_id}")
async def get_complaint_photo(
    complaint_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    storage = _resolve_storage(request)
    """Retrieve citizen-uploaded waste ('before') photo for authorized viewers or resolved wellness feed."""
    res = await db.execute(select(Complaint).where(Complaint.id == complaint_id))
    complaint = res.scalars().first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found")

    allowed = (
        current_user.role == "ADMIN"
        or complaint.citizen_id == current_user.id
        or complaint.status == "RESOLVED"
    )
    if not allowed and current_user.role == "DRIVER":
        task_res = await db.execute(
            select(DriverTask).where(
                DriverTask.complaint_id == complaint_id,
                DriverTask.driver_id == current_user.id,
            )
        )
        allowed = task_res.scalars().first() is not None

    if not allowed:
        raise HTTPException(status_code=403, detail="Forbidden: Not authorized to view this photo")

    if not complaint.before_photo_url:
        raise HTTPException(status_code=404, detail="No waste photo uploaded for this complaint")

    stored = await _load_stored_image(storage, f"complaints/complaint_{complaint_id}")
    if not stored:
        raise HTTPException(status_code=404, detail="Waste photo file not found")

    return Response(
        content=stored.content,
        media_type=stored.content_type or "image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.get("/neighborhood_wellness")
async def get_neighborhood_wellness(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Returns city/neighborhood cleanliness metrics and side-by-side Before & After
    cleanup comparisons for resolved complaints.
    """
    total_count = await db.scalar(select(func.count(Complaint.id))) or 0
    resolved_count = await db.scalar(
        select(func.count(Complaint.id)).where(Complaint.status == "RESOLVED")
    ) or 0
    verified_cleanups = await db.scalar(
        select(func.count(Complaint.id)).where(
            Complaint.status == "RESOLVED",
            Complaint.proof_photo_url.isnot(None),
        )
    ) or 0

    resolved_res = await db.execute(
        select(Complaint)
        .where(Complaint.status == "RESOLVED")
        .order_by(desc(Complaint.id))
        .limit(20)
    )
    resolved_items = resolved_res.scalars().all()

    cleanups = []
    for c in resolved_items:
        has_before = bool(c.before_photo_url)
        has_after = bool(c.proof_photo_url)
        cleanups.append({
            "id": c.id,
            "zone": c.zone,
            "area": c.area,
            "waste_type": c.waste_type,
            "description": c.description,
            "status": c.status,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "before_photo_url": f"/api/citizen/wellness_photo/{c.id}/before" if has_before else None,
            "after_photo_url": f"/api/citizen/wellness_photo/{c.id}/after" if has_after else None,
            "has_before_after": has_before and has_after,
        })

    resolution_rate = (resolved_count / total_count * 100) if total_count > 0 else 75.0
    cleanliness_score = round(min(100, 50 + resolution_rate / 2), 1)

    return {
        "summary": {
            "cleanliness_score": cleanliness_score,
            "total_reports": total_count,
            "resolved_reports": resolved_count,
            "verified_cleanups": verified_cleanups,
            "before_after_count": sum(1 for item in cleanups if item["has_before_after"]),
        },
        "cleanups": cleanups,
    }


@router.get("/wellness_photo/{complaint_id}/{kind}")
async def get_wellness_photo(
    complaint_id: int,
    kind: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    storage = _resolve_storage(request)
    """Serve Before (citizen waste) or After (driver cleanup proof) photo for RESOLVED complaints."""
    if kind not in ("before", "after"):
        raise HTTPException(status_code=400, detail="Photo kind must be 'before' or 'after'")

    res = await db.execute(select(Complaint).where(Complaint.id == complaint_id))
    complaint = res.scalars().first()
    if not complaint or complaint.status != "RESOLVED":
        raise HTTPException(status_code=404, detail="Resolved cleanup not found")

    if kind == "before":
        if not complaint.before_photo_url:
            raise HTTPException(status_code=404, detail="Before photo not available")
        stored = await _load_stored_image(storage, f"complaints/complaint_{complaint_id}")
    else:
        if not complaint.proof_photo_url:
            raise HTTPException(status_code=404, detail="After photo not available")
        task_id_str = complaint.proof_photo_url.rstrip("/").split("/")[-1]
        if not task_id_str.isdigit():
            raise HTTPException(status_code=404, detail="After photo reference invalid")
        stored = await _load_stored_image(storage, f"proofs/tasks/task_{int(task_id_str)}")

    if not stored:
        raise HTTPException(status_code=404, detail="Photo file not found")

    return Response(
        content=stored.content,
        media_type=stored.content_type or "image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.get("/leaderboard")
async def get_citizen_leaderboard(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(verify_citizen)
):
    """
    Returns authentic community leaderboard ranked by eco_points.
    Only includes users with role == 'CITIZEN'. Excludes ADMIN and DRIVER.
    """
    stmt = (
        select(User)
        .where(User.role == "CITIZEN")
        .order_by(desc(User.eco_points), User.name)
        .limit(20)
    )
    result = await db.execute(stmt)
    citizens = result.scalars().all()

    leaderboard = []
    user_rank = None
    for rank, citizen in enumerate(citizens, start=1):
        is_me = (citizen.id == current_user.id)
        if is_me:
            user_rank = rank
        leaderboard.append({
            "rank": rank,
            "id": citizen.id,
            "name": citizen.name or "Citizen",
            "eco_points": citizen.eco_points or 0,
            "is_current_user": is_me,
        })

    # If current user is not in top 20, calculate user's real ranking
    if user_rank is None:
        count_higher = await db.scalar(
            select(func.count(User.id)).where(
                User.role == "CITIZEN",
                User.eco_points > (current_user.eco_points or 0)
            )
        )
        user_rank = (count_higher or 0) + 1

    return {
        "leaderboard": leaderboard,
        "user_rank": user_rank,
        "user_points": current_user.eco_points or 0,
        "user_name": current_user.name or "Citizen"
    }


@router.get("/dashboard")
async def get_citizen_dashboard(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(verify_citizen)
):
    """Returns stats for the citizen dashboard."""
    complaints = await complaint_service.get_citizen_complaints(db, current_user.id)
    total = len(complaints)
    resolved = sum(1 for c in complaints if c.status == "RESOLVED")
    pending = sum(1 for c in complaints if c.status == "PENDING")

    # Simulated cleanliness score based on resolution rate
    resolution_rate = (resolved / total * 100) if total > 0 else 75.0
    cleanliness_score = round(min(100, 50 + resolution_rate / 2), 1)

    return {
        "eco_points": current_user.eco_points,
        "total_reports": total,
        "resolved_reports": resolved,
        "pending_reports": pending,
        "cleanliness_score": cleanliness_score,
        "user_name": current_user.name,
    }


@router.get("/rewards")
async def get_rewards(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(verify_citizen)
):
    rewards = await reward_service.get_available_rewards(db)
    rewards_list = [
        {
            "id": r.id,
            "title": r.title,
            "provider": r.provider,
            "category": r.category,
            "points_cost": r.points_cost,
            "image_url": r.image_url,
        }
        for r in rewards
    ]
    return {
        "eco_points": current_user.eco_points,
        "available_rewards": rewards_list
    }


class RedeemRequest(BaseModel):
    reward_id: int


@router.post("/redeem_reward")
async def redeem_reward(
    req: RedeemRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(verify_citizen)
):
    result = await reward_service.redeem_reward(db, current_user.id, req.reward_id)
    # reward_service already returns remaining_points; no second DB fetch needed
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("message", "Redemption failed"))
    return result

