"""Structured receipt parsing result."""
from dataclasses import dataclass


@dataclass
class ReceiptResult:
    merchant: str
    category: str
    total: float
    date: str | None


@dataclass
class ReceiptContext:
    language: str | None = None
    country: str | None = None
