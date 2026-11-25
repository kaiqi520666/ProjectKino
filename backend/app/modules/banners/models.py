from sqlalchemy import BigInteger, Boolean, Identity, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class PromoBanner(TimestampMixin, Base):
    __tablename__ = "promo_banners"
    __table_args__ = (
        Index("ix_promo_banners_enabled_sort", "is_enabled", "sort_order", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    image_key: Mapped[str] = mapped_column(String(512), nullable=False)
    image_url: Mapped[str] = mapped_column(Text, nullable=False)
    link_url: Mapped[str] = mapped_column(String(512), nullable=False, server_default="")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="100")
