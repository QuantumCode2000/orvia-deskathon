from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    JSON, BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Integer,
    String, UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_id() -> str:
    return uuid4().hex


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Company(Base):
    __tablename__ = 'companies'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    modules: Mapped[list] = mapped_column(JSON)
    receipt_sequence: Mapped[int] = mapped_column(Integer, default=0)


class User(Base):
    __tablename__ = 'users'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))


class Membership(Base):
    __tablename__ = 'memberships'
    __table_args__ = (CheckConstraint("role IN ('owner', 'viewer')"),)
    company_id: Mapped[str] = mapped_column(ForeignKey('companies.id'), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'), primary_key=True)
    role: Mapped[str] = mapped_column(String(16))


class Product(Base):
    __tablename__ = 'products'
    __table_args__ = (
        UniqueConstraint('company_id', 'sku'), UniqueConstraint('company_id', 'id'),
        CheckConstraint('stock >= 0 AND min_stock >= 0'),
        CheckConstraint('unit_price >= 0 AND unit_cost >= 0'),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(ForeignKey('companies.id'), index=True)
    name: Mapped[str] = mapped_column(String(120))
    sku: Mapped[str] = mapped_column(String(48))
    category: Mapped[str] = mapped_column(String(80))
    stock: Mapped[int] = mapped_column(Integer)
    min_stock: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[int] = mapped_column(Integer)  # centavos de BOB
    unit_cost: Mapped[int] = mapped_column(Integer)


class Sale(Base):
    __tablename__ = 'sales'
    __table_args__ = (
        ForeignKeyConstraint(['company_id', 'product_id'], ['products.company_id', 'products.id']),
        UniqueConstraint('company_id', 'number'), UniqueConstraint('company_id', 'id'),
        CheckConstraint('quantity > 0'),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(ForeignKey('companies.id'), index=True)
    product_id: Mapped[str] = mapped_column(String(64))
    product_name: Mapped[str] = mapped_column(String(120))
    number: Mapped[str] = mapped_column(String(32))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class StockMovement(Base):
    __tablename__ = 'stock_movements'
    __table_args__ = (
        ForeignKeyConstraint(['company_id', 'product_id'], ['products.company_id', 'products.id']),
        ForeignKeyConstraint(['company_id', 'sale_id'], ['sales.company_id', 'sales.id']),
        UniqueConstraint('company_id', 'sale_id'), CheckConstraint('quantity <> 0'),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(ForeignKey('companies.id'), index=True)
    product_id: Mapped[str] = mapped_column(String(64))
    sale_id: Mapped[str | None] = mapped_column(String(64))
    quantity: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(240))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FinanceEntry(Base):
    __tablename__ = 'finance_entries'
    __table_args__ = (
        ForeignKeyConstraint(['company_id', 'sale_id'], ['sales.company_id', 'sales.id']),
        UniqueConstraint('company_id', 'sale_id'),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(ForeignKey('companies.id'), index=True)
    sale_id: Mapped[str] = mapped_column(String(64))
    revenue: Mapped[int] = mapped_column(BigInteger)  # centavos
    cost: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    __tablename__ = 'audit_events'
    __table_args__ = (
        ForeignKeyConstraint(['company_id', 'sale_id'], ['sales.company_id', 'sales.id']),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(ForeignKey('companies.id'), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    sale_id: Mapped[str | None] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(160))
    detail: Mapped[str] = mapped_column(String(800))
    kind: Mapped[str] = mapped_column(String(24))
    agent: Mapped[str] = mapped_column(String(80))
    steps: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CommandResult(Base):
    __tablename__ = 'command_results'
    company_id: Mapped[str] = mapped_column(ForeignKey('companies.id'), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSON)


class ChatTurn(Base):
    __tablename__ = 'chat_turns'
    company_id: Mapped[str] = mapped_column(ForeignKey('companies.id'), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    sent_ms: Mapped[int] = mapped_column(BigInteger, index=True)
    answered_ms: Mapped[int | None] = mapped_column(BigInteger)
    text: Mapped[str] = mapped_column(String(500))
    arguments: Mapped[dict] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(600))
