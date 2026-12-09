"""Offline paper ledger. No exchange clients or order submission."""
from decimal import Decimal, ROUND_DOWN
from dataclasses import dataclass, field

D = Decimal
ZERO = D("0")
STEP = D("0.01")

@dataclass
class Account:
    name: str
    cash: Decimal = D("250")
    positions: dict = field(default_factory=dict)
    journal: list = field(default_factory=list)

    def fill(self, *, ticker, side, action, qty, price, liquidity, fee,
             now, opens, closes, start, quote_time):
        qty, price, liquidity, fee = map(lambda x: D(str(x)), (qty, price, liquidity, fee))
        if not all(x.is_finite() for x in (qty, price, liquidity, fee)):
            raise ValueError("nonfinite")
        if not (start <= now < start + 25200 and opens + 15 <= now < closes):
            raise ValueError("session or opening lockout")
        if not 0 <= now - quote_time <= 2:
            raise ValueError("stale quote")
        if side not in ("yes", "no") or action not in ("buy", "sell"):
            raise ValueError("invalid action")
        if not (ZERO < qty <= liquidity and ZERO < price <= 1 and fee >= ZERO):
            raise ValueError("invalid fill")
        if qty != qty.quantize(STEP, rounding=ROUND_DOWN):
            raise ValueError("quantity precision")
        k = (ticker, side)
        held = self.positions.get(k, ZERO)
        gross = qty * price
        delta = -gross-fee if action == "buy" else gross-fee
        if action == "sell" and qty > held:
            raise ValueError("insufficient position")
        if self.cash + delta < ZERO:
            raise ValueError("insufficient cash")
        self.cash += delta
        self.positions[k] = held + qty if action == "buy" else held - qty
        self.journal.append(dict(ticker=ticker, side=side, action=action,
                                 quantity=str(qty), price=str(price), fee=str(fee),
                                 cash=str(self.cash), timestamp=now))

    def settle(self, ticker, result):
        if result not in ("yes", "no"):
            raise ValueError("unverified settlement")
        for side in ("yes", "no"):
            qty = self.positions.pop((ticker, side), ZERO)
            if side == result:
                self.cash += qty
        self.journal.append(dict(ticker=ticker, result=result, cash=str(self.cash)))

    def equity(self, bids):
        return self.cash + sum(qty * D(str(bids[k])) for k, qty in self.positions.items() if qty)
