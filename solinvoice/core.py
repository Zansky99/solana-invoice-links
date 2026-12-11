"""Core domain logic: base58, invoices, fiat->USDC conversion, status.

An invoice prices work in the currency the merchant thinks in (IDR, USD,
EUR, ...), locks a USDC amount using live CoinGecko rates at creation
time, and carries a unique Solana Pay `reference` public key so the
payment can later be found and verified on-chain without any indexer.
"""

import hashlib
import secrets
import time
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import quote

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDC_DECIMALS = 6
# Fiat currencies offered in the UI; all are quoted by CoinGecko
# /simple/price vs_currencies for usd-coin and solana.
FIAT_CURRENCIES = ["idr", "usd", "eur", "gbp", "sgd", "myr", "php", "ngn", "inr", "brl"]
FIAT_SYMBOLS = {
    "idr": "Rp", "usd": "$", "eur": "€", "gbp": "£", "sgd": "S$",
    "myr": "RM", "php": "₱", "ngn": "₦", "inr": "₹", "brl": "R$",
}

_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_B58_INDEX = {c: i for i, c in enumerate(_B58_ALPHABET)}


def b58encode(raw: bytes) -> str:
    if not raw:
        return ""
    zeros = len(raw) - len(raw.lstrip(b"\x00"))
    num = int.from_bytes(raw, "big")
    chars = []
    while num:
        num, rem = divmod(num, 58)
        chars.append(_B58_ALPHABET[rem])
    return "1" * zeros + "".join(reversed(chars))


def b58decode(text: str) -> bytes:
    if not text or any(c not in _B58_INDEX for c in text):
        raise ValueError(f"not base58: {text!r}")
    zeros = len(text) - len(text.lstrip("1"))
    num = 0
    for c in text:
        num = num * 58 + _B58_INDEX[c]
    body = num.to_bytes((num.bit_length() + 7) // 8, "big") if num else b""
    return b"\x00" * zeros + body


def is_valid_pubkey(text: str) -> bool:
    """A Solana public key is base58 encoding of exactly 32 bytes."""
    try:
        return len(b58decode(text.strip())) == 32
    except (ValueError, AttributeError):
        return False


def new_reference() -> str:
    """Random 32-byte reference key (Solana Pay payment tracking)."""
    return b58encode(secrets.token_bytes(32))


def demo_merchant_wallet() -> str:
    """Deterministic placeholder wallet for demo invoices (no known key)."""
    return b58encode(hashlib.sha256(b"solinvoice-demo-merchant").digest())


def to_micro(amount: Decimal) -> int:
    """USDC amount -> integer micro-USDC (6 decimals), half-up."""
    return int((amount * Decimal(10 ** USDC_DECIMALS)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP))


def from_micro(micro: int) -> Decimal:
    return (Decimal(micro) / Decimal(10 ** USDC_DECIMALS)).normalize()


def convert_fiat_to_usdc(fiat_amount: Decimal, usdc_price_in_fiat: Decimal) -> Decimal:
    """How much USDC settles a fiat amount, given CoinGecko's price of
    1 USDC expressed in that fiat currency. Rounded to 6 decimals."""
    if usdc_price_in_fiat <= 0:
        raise ValueError("USDC fiat price must be positive")
    return (fiat_amount / usdc_price_in_fiat).quantize(
        Decimal("0.000001"), rounding=ROUND_HALF_UP)


def sol_equivalent(usdc_amount: Decimal, sol_price_usd: Decimal,
                   usdc_price_usd: Decimal) -> Decimal:
    """Informational SOL amount worth the same as the USDC due."""
    if sol_price_usd <= 0:
        raise ValueError("SOL price must be positive")
    return (usdc_amount * usdc_price_usd / sol_price_usd).quantize(
        Decimal("0.000001"), rounding=ROUND_HALF_UP)


def depeg_warning(usdc_price_usd: Decimal, threshold: Decimal = Decimal("0.005")):
    """Return a warning string if USDC trades >0.5% away from $1."""
    deviation = abs(usdc_price_usd - 1)
    if deviation > threshold:
        pct = (deviation * 100).quantize(Decimal("0.01"))
        return (f"USDC is trading {pct}% away from its $1 peg "
                f"(${usdc_price_usd}); double-check before accepting payment.")
    return None


@dataclass
class Invoice:
    id: str
    merchant_wallet: str
    merchant_name: str
    customer_name: str
    description: str
    fiat_currency: str
    fiat_amount: str            # Decimal as string (exact in JSON)
    usdc_amount: str            # locked at creation from CoinGecko rate
    usdc_rate_in_fiat: str      # CoinGecko price of 1 USDC in fiat, at creation
    sol_equivalent: str         # informational, at creation
    reference: str              # Solana Pay reference pubkey
    created_at: int
    expires_at: int
    status: str = "unpaid"      # unpaid | partial | paid | overpaid | expired
    received_micro: int = 0     # verified on-chain total, micro-USDC
    receipts: list = field(default_factory=list)  # [{signature, micro, payer, slot, block_time}]
    last_checked_at: int = 0
    demo: bool = False

    @property
    def usdc_due(self) -> Decimal:
        return Decimal(self.usdc_amount)

    @property
    def due_micro(self) -> int:
        return to_micro(self.usdc_due)

    @property
    def received_usdc(self) -> Decimal:
        return from_micro(self.received_micro)

    @property
    def remaining_micro(self) -> int:
        return max(0, self.due_micro - self.received_micro)

    def solana_pay_url(self) -> str:
        """Solana Pay transfer-request URL (wallet-scannable)."""
        amount = format(self.usdc_due.normalize(), "f")
        params = [
            f"amount={amount}",
            f"spl-token={USDC_MINT}",
            f"reference={self.reference}",
            f"label={quote(self.merchant_name or 'SolInvoice')}",
            f"message={quote('Invoice ' + self.id)}",
            f"memo={quote(self.id)}",
        ]
        return f"solana:{self.merchant_wallet}?" + "&".join(params)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


def classify_status(invoice: Invoice, received_micro: int, now: int = None) -> str:
    """Map a verified on-chain received total to an invoice status.

    Paid allows a 1 micro-USDC rounding tolerance. Overpaid requires
    exceeding the due amount by more than max(0.01 USDC, 0.5%)."""
    now = int(time.time()) if now is None else now
    due = invoice.due_micro
    over_threshold = due + max(10_000, due // 200)
    if received_micro > over_threshold:
        return "overpaid"
    if received_micro >= due - 1:
        return "paid"
    if received_micro > 0:
        return "expired" if now > invoice.expires_at else "partial"
    return "expired" if now > invoice.expires_at else "unpaid"


def make_invoice_id(now: int = None) -> str:
    now = int(time.time()) if now is None else now
    suffix = b58encode(secrets.token_bytes(3)).upper()[:4]
    return f"INV-{time.strftime('%Y%m%d', time.gmtime(now))}-{suffix}"
