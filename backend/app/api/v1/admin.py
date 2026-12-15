from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc

from app.db.database import get_db
from app.api.dependencies import verify_admin
from app.schemas.requests import AdminCreateUser
from app.repositories.user_repo import user_repo
from app.repositories.analytics_repo import incident_repo
from app.repositories.complaint_repo import complaint_repo
from app.core.auth import get_password_hash
from app.models.domain import User, Complaint, DumpingIncident

router = APIRouter()


@router.get("/overview")
async def get_overview(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """
    Admin overview endpoint. Returns stats used by admin.js:
    total_complaints, pending_complaints, collection_rate,
    active_incidents_count,
    recent_incidents.
    """
    # Count complaints
    total_result = await db.execute(select(func.count()).select_from(Complaint))
    total_complaints = total_result.scalar() or 0

    pending_result = await db.execute(
        select(func.count()).select_from(Complaint).filter(Complaint.status == "PENDING")
    )
    pending_complaints = pending_result.scalar() or 0

    resolved_result = await db.execute(
        select(func.count()).select_from(Complaint).filter(Complaint.status == "RESOLVED")
    )
    resolved_complaints = resolved_result.scalar() or 0

    collection_rate = round((resolved_complaints / total_complaints * 100), 1) if total_complaints > 0 else 0.0

    # Incidents
    incidents = await incident_repo.get_active(db)
    total_incidents = len(incidents)

    return {
        "total_complaints": total_complaints,
        "pending_complaints": pending_complaints,
        "resolved_complaints": resolved_complaints,
        "collection_rate": collection_rate,
        "active_incidents_count": total_incidents,
        "recent_incidents": [
            {
                "id": i.id,
                "zone": i.zone,
                "cluster_id": i.cluster_id,
                "description": i.description,
                "severity": i.severity,
                "lat": i.lat,
                "lng": i.lng,
                "status": i.status,
                "detected_at": i.detected_at.isoformat() if i.detected_at else None,
            }
            for i in incidents[:10]
        ],
    }


@router.get("/waste_heatmap")
async def get_waste_heatmap(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Returns complaint heatmap data for the admin map view."""
    result = await db.execute(
        select(Complaint).filter(Complaint.lat.isnot(None)).filter(Complaint.lng.isnot(None))
    )
    complaints = result.scalars().all()
    return {
        "heatmap_points": [
            {
                "id": c.id,
                "lat": c.lat,
                "lng": c.lng,
                "zone": c.zone,
                "waste_type": c.waste_type,
                "status": c.status,
                "proof_photo_url": c.proof_photo_url,
            }
            for c in complaints
        ],
        "total": len(complaints),
    }


@router.get("/illegal_dumping")
async def get_illegal_dumping(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """
    Returns high-priority complaints for the admin high-priority complaints / illegal dumping view.
    Filters Complaint records with high severity (HIGH/CRITICAL) excluding resolved complaints.
    """
    stmt = (
        select(Complaint)
        .filter(Complaint.severity_level.in_(["HIGH", "CRITICAL"]))
        .filter(Complaint.status != "RESOLVED")
        .order_by(desc(Complaint.created_at))
    )
    result = await db.execute(stmt)
    high_priority_complaints = result.scalars().all()

    items = []
    for c in high_priority_complaints:
        items.append({
            "id": c.id,
            "zone": c.zone or "General",
            "area": c.area or "Unknown Area",
            "description": c.description or f"High Priority {c.waste_type or 'General'} Waste Report",
            "severity": c.severity_level or "HIGH",
            "waste_type": c.waste_type or "General",
            "status": c.status,
            "lat": c.lat,
            "lng": c.lng,
            "detected_at": c.created_at.isoformat() if c.created_at else None,
        })

    high_risk_count = sum(1 for item in items if item["severity"] in ("HIGH", "CRITICAL"))

    return {
        "active_count": len(items),
        "active_incidents": len(items),
        "high_risk_count": high_risk_count,
        "incidents": items,
    }


@router.get("/complaints")
async def list_complaints(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """
    Returns all complaints (newest first) for the admin complaint management panel.
    Used by admin.js to display pending/in-progress complaints and enable driver assignment.
    """
    result = await db.execute(
        select(Complaint).order_by(desc(Complaint.created_at)).offset(skip).limit(limit)
    )
    complaints = result.scalars().all()
    return {
        "complaints": [
            {
                "id": c.id,
                "citizen_id": c.citizen_id,
                "zone": c.zone,
                "area": c.area,
                "waste_type": c.waste_type,
                "severity_level": c.severity_level,
                "status": c.status,
                "lat": c.lat,
                "lng": c.lng,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "proof_photo_url": c.proof_photo_url,
            }
            for c in complaints
        ]
    }


@router.get("/drivers")
async def list_drivers(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """
    Returns all registered driver accounts.
    Used by admin.js to populate the driver selection dropdown during task assignment.
    """
    result = await db.execute(
        select(User).filter(User.role == "DRIVER").order_by(User.name).offset(skip).limit(limit)
    )
    drivers = result.scalars().all()
    return {
        "drivers": [
            {
                "id": d.id,
                "name": d.name,
                "email": d.email,
            }
            for d in drivers
        ]
    }


@router.post("/create_user")
async def create_user(
    user_data: AdminCreateUser,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    existing = await user_repo.get_by_email(db, user_data.email)
    if existing:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="Email already registered")

    new_user_data = {
        "email": user_data.email,
        "name": user_data.name,
        "password_hash": get_password_hash(user_data.password),
        "role": user_data.role,  # already uppercased by validator
    }
    await user_repo.create(db, obj_in=new_user_data)
    return {"message": f"{user_data.role} account created successfully"}


from pydantic import BaseModel
from app.websocket.manager import manager
from app.repositories.driver_repo import driver_task_repo
from app.models.domain import DriverTask


class AssignTaskRequest(BaseModel):
    driver_id: int
    complaint_id: int
    waste_type: str = "General"
    address: str = "Unknown"


@router.post("/assign_task")
async def assign_task(
    req: AssignTaskRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    # 1. Validate driver
    driver = await user_repo.get(db, req.driver_id)

    if not driver:
        raise HTTPException(
            status_code=404,
            detail="Driver not found"
        )

    if driver.role != "DRIVER":
        raise HTTPException(
            status_code=400,
            detail="Selected user is not a driver"
        )

    # 2. Validate complaint
    complaint_result = await db.execute(
        select(Complaint)
        .where(Complaint.id == req.complaint_id)
        .with_for_update()
    )
    complaint = complaint_result.scalars().first()

    if not complaint:
        raise HTTPException(
            status_code=404,
            detail="Complaint not found"
        )

    if complaint.status != "PENDING":
        raise HTTPException(
            status_code=409,
            detail=f"Complaint cannot be assigned in state '{complaint.status}'"
        )

    # 3. Prevent duplicate active assignments
    existing_result = await db.execute(
        select(DriverTask).where(
            DriverTask.complaint_id == req.complaint_id,
            DriverTask.status == "ASSIGNED"
        )
    )
    existing_task = existing_result.scalars().first()

    if existing_task:
        raise HTTPException(
            status_code=409,
            detail="Complaint already has an assigned task"
        )

    # 4. Create task and update complaint atomically
    try:
        new_task = DriverTask(
            driver_id=req.driver_id,
            complaint_id=req.complaint_id,
            priority="HIGH",
            waste_type=req.waste_type,
            address=req.address,
            status="ASSIGNED"
        )

        db.add(new_task)
        complaint.status = "IN_PROGRESS"
        db.add(complaint)

        await db.commit()
        await db.refresh(new_task)

    except Exception:
        await db.rollback()
        raise

    # 5. Notify driver after successful commit
    await manager.notify_driver_new_task(
        req.driver_id,
        req.complaint_id
    )

    return {
        "message": "Task assigned successfully",
        "task_id": new_task.id
    }
