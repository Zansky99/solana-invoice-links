"""Invoice persistence (JSON file) and the create/check service layer."""

import json
import os
import threading
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .core import (FIAT_CURRENCIES, Invoice, classify_status,
                   convert_fiat_to_usdc, depeg_warning, is_valid_pubkey,
                   make_invoice_id, new_reference, sol_equivalent)
from .solana_rpc import verify_invoice

DEFAULT_DB = os.environ.get("SOLINVOICE_DB", "data/invoices.json")


class InvoiceStore:
    def __init__(self, path=DEFAULT_DB):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._invoices = {}
        if self.path.exists():
            try:
                for item in json.loads(self.path.read_text()):
                    invoice = Invoice.from_dict(item)
                    self._invoices[invoice.id] = invoice
            except (ValueError, KeyError, TypeError):
                self._invoices = {}

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(
            [inv.to_dict() for inv in self.list()], indent=2))
        tmp.replace(self.path)

    def list(self):
        return sorted(self._invoices.values(),
                      key=lambda inv: inv.created_at, reverse=True)

    def get(self, invoice_id):
        return self._invoices.get(invoice_id)

    def add(self, invoice):
        with self._lock:
            self._invoices[invoice.id] = invoice
            self._save()
        return invoice

    def update(self, invoice):
        with self._lock:
            self._invoices[invoice.id] = invoice
            self._save()
        return invoice


def create_invoice(store, coingecko, *, merchant_wallet, merchant_name,
                   customer_name, description, fiat_currency, fiat_amount,
                   expiry_days=7, demo=False, now=None):
    """Price an invoice in fiat, lock the USDC amount at the live
    CoinGecko rate, and persist it. Returns (invoice, warnings)."""
    now = int(time.time()) if now is None else now
    fiat_currency = (fiat_currency or "").lower()
    if fiat_currency not in FIAT_CURRENCIES:
        raise ValueError(f"unsupported currency {fiat_currency!r}; "
                         f"choose one of {', '.join(FIAT_CURRENCIES)}")
    if not is_valid_pubkey(merchant_wallet or ""):
        raise ValueError("merchant wallet is not a valid Solana address")
    try:
        amount = Decimal(str(fiat_amount).replace(",", "").strip())
    except InvalidOperation:
        raise ValueError("amount is not a number") from None
    if amount <= 0:
        raise ValueError("amount must be greater than zero")

    rates = coingecko.rates()
    usdc_rate = rates["usd-coin"][fiat_currency]
    usdc_amount = convert_fiat_to_usdc(amount, usdc_rate)
    if usdc_amount <= 0:
        raise ValueError("amount is too small (converts to 0 USDC)")
    sol_eq = sol_equivalent(usdc_amount, rates["solana"]["usd"],
                            rates["usd-coin"]["usd"])

    warnings = []
    try:
        onchain_price = coingecko.usdc_onchain_price_usd()
        warning = depeg_warning(onchain_price)
        if warning:
            warnings.append(warning)
    except Exception:
        pass  # depeg guard is best-effort; conversion already succeeded

    invoice = Invoice(
        id=make_invoice_id(now),
        merchant_wallet=merchant_wallet.strip(),
        merchant_name=(merchant_name or "SolInvoice").strip()[:40],
        customer_name=(customer_name or "").strip()[:60],
        description=(description or "").strip()[:200],
        fiat_currency=fiat_currency,
        fiat_amount=str(amount),
        usdc_amount=str(usdc_amount),
        usdc_rate_in_fiat=str(usdc_rate),
        sol_equivalent=str(sol_eq),
        reference=new_reference(),
        created_at=now,
        expires_at=now + int(expiry_days) * 86400,
        demo=demo,
    )
    store.add(invoice)
    return invoice, warnings


def check_invoice(store, rpc, invoice, now=None):
    """Verify payment on-chain and persist the resulting status."""
    now = int(time.time()) if now is None else now
    received, receipts = verify_invoice(rpc, invoice)
    invoice.received_micro = received
    invoice.receipts = receipts
    invoice.last_checked_at = now
    invoice.status = classify_status(invoice, received, now)
    store.update(invoice)
    return invoice
