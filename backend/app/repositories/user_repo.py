from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from app.models.domain import User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    async def get_by_email(self, db: AsyncSession, email: str) -> Optional[User]:
        result = await db.execute(select(User).filter(User.email == email))
        return result.scalars().first()

    async def add_eco_points(self, db: AsyncSession, user_id: int, points: int) -> Optional[User]:
        await db.execute(
            update(User)
            .where(User.id == user_id)
            .values(eco_points=User.eco_points + points)
        )
        await db.commit()
        return await self.get(db, user_id)


user_repo = UserRepository(User)
