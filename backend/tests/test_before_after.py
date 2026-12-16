import io
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from main import app
from app.db.database import Base, get_db
from app.core.auth import get_password_hash
from app.models.domain import User
from app.services.storage_service import LocalStorageService, get_storage_service

TEST_DATABASE_URL = "sqlite+aiosqlite:///./test_before_after.db"
engine = create_async_engine(TEST_DATABASE_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, autocommit=False, autoflush=False, expire_on_commit=False)

VALID_JPEG_BEFORE = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00\xff\xdb\x00C\x00before\xff\xd9"
VALID_JPEG_AFTER = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00\xff\xdb\x00C\x00after\xff\xd9"


async def override_get_db():
    async with TestingSessionLocal() as session:
        yield session


@pytest_asyncio.fixture(autouse=True)
async def setup_db_and_storage(tmp_path):
    prev_db_override = app.dependency_overrides.get(get_db)
    prev_storage_override = app.dependency_overrides.get(get_storage_service)
    app.dependency_overrides[get_db] = override_get_db
    storage = LocalStorageService(storage_root=tmp_path / "uploads")
    app.dependency_overrides[get_storage_service] = lambda: storage

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with TestingSessionLocal() as db:
        db.add_all([
            User(name="Citizen One", email="cit1@test.com", password_hash=get_password_hash("pass1234"), role="CITIZEN", eco_points=0),
            User(name="Citizen Two", email="cit2@test.com", password_hash=get_password_hash("pass1234"), role="CITIZEN", eco_points=0),
            User(name="Driver One", email="drv1@test.com", password_hash=get_password_hash("pass1234"), role="DRIVER", eco_points=0),
            User(name="Admin One", email="adm1@test.com", password_hash=get_password_hash("pass1234"), role="ADMIN", eco_points=0),
        ])
        await db.commit()

    yield

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    if prev_db_override is not None:
        app.dependency_overrides[get_db] = prev_db_override
    else:
        app.dependency_overrides.pop(get_db, None)
    if prev_storage_override is not None:
        app.dependency_overrides[get_storage_service] = prev_storage_override
    else:
        app.dependency_overrides.pop(get_storage_service, None)


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


async def _login(client: AsyncClient, email: str) -> str:
    res = await client.post("/api/auth/login", data={"username": email, "password": "pass1234"})
    assert res.status_code == 200
    return res.json()["access_token"]


@pytest.mark.asyncio
async def test_json_report_backward_compatible(client: AsyncClient):
    token = await _login(client, "cit1@test.com")
    res = await client.post(
        "/api/citizen/report_issue",
        json={"zone": "Zone A", "area": "Park Road", "waste_type": "General", "severity_level": "MEDIUM"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["before_photo_url"] is None
    assert data["points"] == 10


@pytest.mark.asyncio
async def test_invalid_waste_photo_rejected(client: AsyncClient):
    token = await _login(client, "cit1@test.com")
    res = await client.post(
        "/api/citizen/report_issue",
        data={"zone": "Zone A", "area": "Park Road", "waste_type": "Plastic", "severity_level": "HIGH"},
        files={"waste_photo": ("malware.exe", io.BytesIO(b"MZ_NOT_AN_IMAGE"), "application/octet-stream")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 400


@pytest.mark.asyncio
async def test_before_and_after_workflow_in_neighborhood_wellness(client: AsyncClient):
    cit1_token = await _login(client, "cit1@test.com")
    cit2_token = await _login(client, "cit2@test.com")
    drv_token = await _login(client, "drv1@test.com")
    adm_token = await _login(client, "adm1@test.com")

    # 1. Citizen 1 uploads waste photo ("Before")
    rep = await client.post(
        "/api/citizen/report_issue",
        data={"zone": "Ward 12", "area": "Market Square", "waste_type": "Plastic", "severity_level": "HIGH", "description": "Overflowing bin"},
        files={"waste_photo": ("waste.jpg", io.BytesIO(VALID_JPEG_BEFORE), "image/jpeg")},
        headers={"Authorization": f"Bearer {cit1_token}"},
    )
    assert rep.status_code == 200
    complaint_id = rep.json()["id"]
    before_url = rep.json()["before_photo_url"]
    assert before_url == f"/api/citizen/complaint_photo/{complaint_id}"

    # Citizen 1 can view their own before photo
    own_before = await client.get(before_url, headers={"Authorization": f"Bearer {cit1_token}"})
    assert own_before.status_code == 200
    assert own_before.content == VALID_JPEG_BEFORE

    # Citizen 2 cannot view unresolved before photo (IDOR protection)
    other_before = await client.get(before_url, headers={"Authorization": f"Bearer {cit2_token}"})
    assert other_before.status_code == 403

    # 2. Admin assigns task to Driver (user id 3)
    assign = await client.post(
        "/api/admin/assign_task",
        json={"driver_id": 3, "complaint_id": complaint_id, "waste_type": "Plastic", "address": "Market Square"},
        headers={"Authorization": f"Bearer {adm_token}"},
    )
    assert assign.status_code == 200

    # 3. Driver completes pickup with clean proof photo ("After")
    comp = await client.post(
        "/api/driver/complete_pickup",
        data={"complaint_id": complaint_id},
        files={"proof_photo": ("clean.jpg", io.BytesIO(VALID_JPEG_AFTER), "image/jpeg")},
        headers={"Authorization": f"Bearer {drv_token}"},
    )
    assert comp.status_code == 200

    # 4. Any authenticated citizen can check Neighborhood Wellness side-by-side Before & After
    wellness = await client.get("/api/citizen/neighborhood_wellness", headers={"Authorization": f"Bearer {cit2_token}"})
    assert wellness.status_code == 200
    wdata = wellness.json()
    assert wdata["summary"]["resolved_reports"] == 1
    assert wdata["summary"]["verified_cleanups"] == 1
    assert wdata["summary"]["before_after_count"] == 1
    item = wdata["cleanups"][0]
    assert item["has_before_after"] is True
    assert item["before_photo_url"] == f"/api/citizen/wellness_photo/{complaint_id}/before"
    assert item["after_photo_url"] == f"/api/citizen/wellness_photo/{complaint_id}/after"

    # Both Before and After photos load cleanly for Citizen 2
    b_res = await client.get(item["before_photo_url"], headers={"Authorization": f"Bearer {cit2_token}"})
    a_res = await client.get(item["after_photo_url"], headers={"Authorization": f"Bearer {cit2_token}"})
    assert b_res.status_code == 200 and b_res.content == VALID_JPEG_BEFORE
    assert a_res.status_code == 200 and a_res.content == VALID_JPEG_AFTER

    # Unauthenticated access is blocked
    unauth = await client.get("/api/citizen/neighborhood_wellness")
    assert unauth.status_code == 401


@pytest.mark.asyncio
async def test_live_waste_photo_reality_check(client: AsyncClient):
    from PIL import Image
    import numpy as np

    token = await _login(client, "cit1@test.com")

    # 1. Blank solid-color image -> rejected as low-detail/unclear
    blank_buf = io.BytesIO()
    Image.new("RGB", (300, 300), color=(240, 240, 240)).save(blank_buf, format="JPEG")
    blank_res = await client.post(
        "/api/citizen/analyze_waste_photo",
        files={"waste_photo": ("blank.jpg", io.BytesIO(blank_buf.getvalue()), "image/jpeg")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert blank_res.status_code == 200
    assert blank_res.json()["waste_detected"] is False

    # 2. Real waste photo -> verified by AI Vision Agent / CV analyzer
    from pathlib import Path
    waste_path = Path(__file__).resolve().parent.parent.parent / "waste.jpg"
    if waste_path.exists():
        scene_bytes = waste_path.read_bytes()
    else:
        rng = np.random.default_rng(42)
        noisy = rng.integers(0, 255, size=(300, 300, 3), dtype=np.uint8)
        scene_buf = io.BytesIO()
        Image.fromarray(noisy, mode="RGB").save(scene_buf, format="JPEG")
        scene_bytes = scene_buf.getvalue()

    scene_res = await client.post(
        "/api/citizen/analyze_waste_photo",
        files={"waste_photo": ("waste.jpg", io.BytesIO(scene_bytes), "image/jpeg")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert scene_res.status_code == 200
    sdata = scene_res.json()
    if waste_path.exists():
        assert sdata["waste_detected"] is True
        assert sdata["confidence"] > 0.5
    assert "reality_summary" in sdata
    assert "model" in sdata
