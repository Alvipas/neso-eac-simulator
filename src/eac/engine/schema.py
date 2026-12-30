"""The JSON contract: what `clear` takes and returns. Documented in docs/protocol.md."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "1.1"

Product = Literal["DCL", "DCH", "DML", "DMH", "DRL", "DRH", "PQR", "NQR", "PBR", "NBR", "PSR", "NSR"]
Service = Literal["Response", "Quick Reserve", "Balancing Reserve", "Slow Reserve"]

SERVICE_OF: dict[str, str] = {
    **dict.fromkeys(("DCL", "DCH", "DML", "DMH", "DRL", "DRH"), "Response"),
    **dict.fromkeys(("PQR", "NQR"), "Quick Reserve"),
    **dict.fromkeys(("PBR", "NBR"), "Balancing Reserve"),
    **dict.fromkeys(("PSR", "NSR"), "Slow Reserve"),
}

# Lowest and highest clearing price, GBP/MW/h.
DEFAULT_LIMITS: dict[str, tuple[float, float]] = {
    "Response": (-20.0, 999.99),
    "Quick Reserve": (0.0, 999.99),
    "Balancing Reserve": (0.0, 10000.0),
    "Slow Reserve": (0.0, 999.99),
}

SLOT = timedelta(minutes=30)


def _utc(t: datetime) -> datetime:
    t = t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)
    if t.minute % 30 or t.second or t.microsecond:
        raise ValueError("windows start and end on the hour or half hour")
    return t


Time = Annotated[datetime, AfterValidator(_utc)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Window(_Model):
    start: Time
    end: Time

    @model_validator(mode="after")
    def _ordered(self):
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self

    @property
    def hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600


class BuyOrder(_Window):
    id: str
    product: Product
    mw: Annotated[float, Field(ge=0)]
    price: float
    paradoxical_acceptance: bool = True
    substitutability_family: str | None = None
    joined_family: str | None = None


class Leg(_Model):
    product: Product
    mw: Annotated[float, Field(ge=0)]
    price: float


class SellOrder(_Model):
    id: str
    type: Literal["PARENT", "CHILD", "SUBSTITUTABLECHILD"]
    legs: Annotated[list[Leg], Field(min_length=1)]


class Basket(_Window):
    id: str
    unit: str
    service: Service
    participant: str | None = None
    loop_family: str | None = None
    flexible_group: str | None = None
    min_windows: int | None = None
    orders: Annotated[list[SellOrder], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        if sum(o.type == "PARENT" for o in self.orders) != 1:
            raise ValueError(f"basket {self.id}: exactly one PARENT order is needed")
        for o in self.orders:
            for leg in o.legs:
                if SERVICE_OF[leg.product] != self.service:
                    raise ValueError(f"basket {self.id}: {leg.product} is not a {self.service} product")
        if self.flexible_group is not None and self.min_windows is None:
            raise ValueError(f"basket {self.id}: a flexible group needs min_windows")
        if self.service == "Slow Reserve" and self.flexible_group is None:
            raise ValueError(f"basket {self.id}: Slow Reserve is offered in flexible groups of consecutive windows")
        return self


class LinkedWindow(_Model):
    """Windows of one product that clear as a block: same volumes, one price."""

    id: str
    product: Product
    starts: Annotated[list[Time], Field(min_length=1)]


class Request(_Model):
    schema_version: Literal["1", "1.1"] = SCHEMA_VERSION
    auction_id: str | None = None
    buy_orders: Annotated[list[BuyOrder], Field(min_length=1)]
    baskets: list[Basket]
    linked_windows: list[LinkedWindow] = []
    price_limits: dict[Service, tuple[float, float]] = {}
    notes: list[str] = []

    @model_validator(mode="after")
    def _check(self):
        for what, ids in (("basket", [b.id for b in self.baskets]),
                          ("buy order", [b.id for b in self.buy_orders]),
                          ("sell order", [o.id for b in self.baskets for o in b.orders])):
            seen: set[str] = set()
            for i in ids:
                if i in seen:
                    raise ValueError(f"{what} id {i} appears more than once")
                seen.add(i)
        length: dict[tuple, float] = {}
        for b in self.buy_orders:
            if length.setdefault((b.product, b.start), b.hours) != b.hours:
                raise ValueError(f"{b.product} {b.start}: buy orders disagree on the window's end")
        for b in self.baskets:
            for p in {leg.product for o in b.orders for leg in o.legs}:
                if length.setdefault((p, b.start), b.hours) != b.hours:
                    raise ValueError(f"basket {b.id}: its window does not match the {p} window at {b.start}")
        return self


class Options(_Model):
    time_limit: Annotated[float, Field(gt=0)] = 120.0
    gap: Annotated[float, Field(ge=0)] = 0.0
    threads: Annotated[int, Field(ge=0)] = 0
    max_price_cuts: Annotated[int, Field(ge=0)] = 20


class PriceResult(_Model):
    product: Product
    start: datetime
    end: datetime
    price: float
    cleared_mw: float


class OrderResult(_Model):
    order_id: str
    basket_id: str
    unit: str
    ratio: float
    mw: dict[str, float]
    reason: int | None = None


class BuyResult(_Model):
    order_id: str
    ratio: float
    mw: float


class SolverInfo(_Model):
    status: Literal["optimal", "gap", "time_limit"]
    welfare: float
    bound: float
    gap: float
    procurement_cost: float
    price_cuts: int = 0
    seconds: float


class Response(_Model):
    schema_version: Literal["1.1"] = SCHEMA_VERSION
    auction_id: str | None = None
    prices: list[PriceResult]
    accepted: list[OrderResult]
    rejected: list[OrderResult]
    buy_orders: list[BuyResult]
    solver: SolverInfo
    notes: list[str] = []
