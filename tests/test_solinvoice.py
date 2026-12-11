"""Offline unit tests (no API key, no network).

Run: python3 -m unittest discover -s tests -v
"""

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from solinvoice import qr
from solinvoice.core import (USDC_MINT, Invoice, b58decode, b58encode,
                             classify_status, convert_fiat_to_usdc,
                             depeg_warning, from_micro, is_valid_pubkey,
                             new_reference, sol_equivalent, to_micro)
from solinvoice.solana_rpc import parse_usdc_receipt

MERCHANT = "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"
PAYER = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"


def make_invoice(**overrides):
    fields = dict(
        id="INV-20261211-TEST", merchant_wallet=MERCHANT,
        merchant_name="Asel Studio", customer_name="Budi",
        description="Logo design", fiat_currency="idr",
        fiat_amount="500000", usdc_amount="27.138338",
        usdc_rate_in_fiat="18424.68", sol_equivalent="0.471234",
        reference=new_reference(), created_at=1_700_000_000,
        expires_at=1_700_000_000 + 7 * 86400)
    fields.update(overrides)
    return Invoice(**fields)


def fake_tx(received_micro, merchant=MERCHANT, payer=PAYER, err=None):
    """jsonParsed-shaped transaction paying `received_micro` USDC."""
    def entry(owner, amount):
        return {"accountIndex": 1, "mint": USDC_MINT, "owner": owner,
                "uiTokenAmount": {"amount": str(amount), "decimals": 6,
                                  "uiAmount": amount / 1e6}}
    return {"meta": {
        "err": err,
        "preTokenBalances": [entry(merchant, 1_000_000),
                             entry(payer, 50_000_000)],
        "postTokenBalances": [entry(merchant, 1_000_000 + received_micro),
                              entry(payer, 50_000_000 - received_micro)],
    }}


class Base58Tests(unittest.TestCase):
    def test_roundtrip(self):
        for raw in (b"\x00" * 32, bytes(range(32)), b"\x00\x00abc"):
            self.assertEqual(b58decode(b58encode(raw)), raw)

    def test_known_vector(self):
        self.assertEqual(b58encode(b"hello world"), "StV1DL6CwTryKyV")
        self.assertEqual(b58decode("StV1DL6CwTryKyV"), b"hello world")

    def test_pubkey_validation(self):
        self.assertTrue(is_valid_pubkey(MERCHANT))
        self.assertTrue(is_valid_pubkey(USDC_MINT))
        self.assertFalse(is_valid_pubkey("not-an-address!"))
        self.assertFalse(is_valid_pubkey("abc"))
        self.assertFalse(is_valid_pubkey(""))

    def test_reference_is_pubkey(self):
        self.assertTrue(is_valid_pubkey(new_reference()))


class ConversionTests(unittest.TestCase):
    def test_idr_to_usdc(self):
        # Rp500,000 at Rp18,424.68/USDC (live rate shape, 11 Dec 2026)
        self.assertEqual(
            convert_fiat_to_usdc(Decimal("500000"), Decimal("18424.68")),
            Decimal("27.137513"))

    def test_usd_invoice(self):
        self.assertEqual(
            convert_fiat_to_usdc(Decimal("25"), Decimal("0.999676")),
            Decimal("25.008103"))

    def test_sol_equivalent(self):
        self.assertEqual(
            sol_equivalent(Decimal("57.56"), Decimal("57.56"), Decimal("1")),
            Decimal("1.000000"))

    def test_micro_roundtrip(self):
        self.assertEqual(to_micro(Decimal("27.138338")), 27_138_338)
        self.assertEqual(from_micro(27_138_338), Decimal("27.138338"))

    def test_depeg_guard(self):
        self.assertIsNone(depeg_warning(Decimal("1.0018")))
        self.assertIsNotNone(depeg_warning(Decimal("0.97")))


class InvoiceTests(unittest.TestCase):
    def test_solana_pay_url(self):
        invoice = make_invoice()
        url = invoice.solana_pay_url()
        self.assertTrue(url.startswith(f"solana:{MERCHANT}?"))
        self.assertIn("amount=27.138338", url)
        self.assertIn(f"spl-token={USDC_MINT}", url)
        self.assertIn(f"reference={invoice.reference}", url)
        self.assertIn("memo=INV-20261211-TEST", url)

    def test_status_classification(self):
        invoice = make_invoice()
        due = invoice.due_micro
        now = invoice.created_at + 3600
        self.assertEqual(classify_status(invoice, 0, now), "unpaid")
        self.assertEqual(classify_status(invoice, due // 2, now), "partial")
        self.assertEqual(classify_status(invoice, due, now), "paid")
        self.assertEqual(classify_status(invoice, due - 1, now), "paid")
        self.assertEqual(classify_status(invoice, due * 2, now), "overpaid")
        after = invoice.expires_at + 1
        self.assertEqual(classify_status(invoice, 0, after), "expired")
        self.assertEqual(classify_status(invoice, due, after), "paid")


class ReceiptParsingTests(unittest.TestCase):
    def test_exact_payment(self):
        received, payer = parse_usdc_receipt(fake_tx(27_138_338), MERCHANT)
        self.assertEqual(received, 27_138_338)
        self.assertEqual(payer, PAYER)

    def test_failed_tx_ignored(self):
        received, _ = parse_usdc_receipt(
            fake_tx(27_138_338, err={"InstructionError": [0, "Custom"]}), MERCHANT)
        self.assertEqual(received, 0)

    def test_wrong_merchant_ignored(self):
        received, _ = parse_usdc_receipt(fake_tx(5_000_000), PAYER)
        self.assertEqual(received, 0)

    def test_other_mint_ignored(self):
        tx = fake_tx(5_000_000)
        for entry in tx["meta"]["preTokenBalances"] + tx["meta"]["postTokenBalances"]:
            entry["mint"] = "So11111111111111111111111111111111111111112"
        received, _ = parse_usdc_receipt(tx, MERCHANT)
        self.assertEqual(received, 0)


class QrTests(unittest.TestCase):
    def test_matrix_shape_and_finders(self):
        matrix = qr.encode("HELLO", "M")
        self.assertEqual(len(matrix), 21)
        self.assertTrue(all(len(row) == 21 for row in matrix))
        # finder pattern corners
        self.assertTrue(matrix[0][0] and matrix[0][6] and matrix[6][0])
        self.assertFalse(matrix[1][1])
        self.assertTrue(matrix[3][3])

    def test_long_payment_url_fits(self):
        url = make_invoice().solana_pay_url()
        matrix = qr.encode(url, "M")
        self.assertLessEqual(len(matrix), 57)  # <= version 10
        svg = qr.to_svg(url)
        self.assertIn("<svg", svg)
        self.assertIn("viewBox", svg)

    def test_too_long_raises(self):
        with self.assertRaises(ValueError):
            qr.encode("x" * 400)


if __name__ == "__main__":
    unittest.main()
