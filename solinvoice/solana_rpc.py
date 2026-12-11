"""Solana mainnet JSON-RPC client + on-chain payment verification.

Verification follows the Solana Pay reference pattern: every invoice
has a unique reference public key embedded in the payment URL. Wallets
include it as a read-only account in the transfer transaction, so
`getSignaturesForAddress(reference)` finds the payment(s) with no
indexer, and `getTransaction` (jsonParsed) proves exactly how much
USDC landed in the merchant's token account via pre/post token
balances. Amounts are compared in integer micro-USDC.
"""

import json
import os
import urllib.error
import urllib.request

from .core import USDC_MINT

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"


class SolanaError(RuntimeError):
    pass


class SolanaRPC:
    def __init__(self, url=None, timeout=20):
        self.url = url or os.environ.get("SOLANA_RPC_URL", DEFAULT_RPC)
        self.timeout = timeout
        self._id = 0

    def call(self, method, params=None):
        self._id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._id,
                           "method": method, "params": params or []}).encode()
        req = urllib.request.Request(self.url, data=body, headers={
            "Content-Type": "application/json",
            "User-Agent": "SolInvoice/1.0",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.load(resp)
        except (urllib.error.URLError, TimeoutError) as exc:
            raise SolanaError(f"Solana RPC unreachable ({self.url}): {exc}") from exc
        if "error" in payload:
            raise SolanaError(f"Solana RPC {method} error: {payload['error']}")
        return payload.get("result")

    def health(self):
        return self.call("getHealth")

    def slot(self):
        return self.call("getSlot")

    def signatures_for_address(self, address, limit=20):
        return self.call("getSignaturesForAddress",
                         [address, {"limit": limit, "commitment": "confirmed"}]) or []

    def transaction(self, signature):
        for version in (1, 0):
            try:
                return self.call("getTransaction", [signature, {
                    "encoding": "jsonParsed",
                    "commitment": "confirmed",
                    "maxSupportedTransactionVersion": version,
                }])
            except SolanaError as exc:
                if "maxSupportedTransactionVersion" not in str(exc) or version == 0:
                    raise

    def usdc_balance_micro(self, owner):
        """Merchant's total USDC across token accounts (micro-USDC),
        or None if the wallet has no USDC token account yet."""
        result = self.call("getTokenAccountsByOwner", [
            owner, {"mint": USDC_MINT}, {"encoding": "jsonParsed"}])
        accounts = (result or {}).get("value", [])
        if not accounts:
            return None
        total = 0
        for account in accounts:
            info = account["account"]["data"]["parsed"]["info"]
            total += int(info["tokenAmount"]["amount"])
        return total


def parse_usdc_receipt(tx, merchant_wallet):
    """Extract the USDC amount a transaction delivered to the merchant.

    Uses meta pre/post token balances (owner + mint match), so it works
    for plain transfers, transferChecked, and multi-instruction txs.
    Returns (received_micro, payer_wallet_or_None); (0, None) if the
    transaction failed or did not pay the merchant in USDC.
    """
    if not tx or not tx.get("meta") or tx["meta"].get("err"):
        return 0, None
    meta = tx["meta"]

    def balances(key):
        out = {}
        for entry in meta.get(key) or []:
            if entry.get("mint") != USDC_MINT:
                continue
            amount = int(entry["uiTokenAmount"]["amount"])
            owner = entry.get("owner")
            if owner:
                out[owner] = out.get(owner, 0) + amount
        return out

    pre, post = balances("preTokenBalances"), balances("postTokenBalances")
    received = post.get(merchant_wallet, 0) - pre.get(merchant_wallet, 0)
    if received <= 0:
        return 0, None
    payer = None
    for owner in set(pre) | set(post):
        if owner != merchant_wallet and post.get(owner, 0) - pre.get(owner, 0) < 0:
            payer = owner
            break
    return received, payer


def verify_invoice(rpc: SolanaRPC, invoice):
    """Check the chain for payments to an invoice.

    Returns (received_micro, receipts) where receipts is a list of
    {signature, micro, payer, slot, block_time}, oldest first.
    """
    signatures = rpc.signatures_for_address(invoice.reference)
    receipts = []
    total = 0
    for entry in reversed(signatures):  # RPC returns newest first
        if entry.get("err"):
            continue
        tx = rpc.transaction(entry["signature"])
        received, payer = parse_usdc_receipt(tx, invoice.merchant_wallet)
        if received > 0:
            total += received
            receipts.append({
                "signature": entry["signature"],
                "micro": received,
                "payer": payer,
                "slot": entry.get("slot"),
                "block_time": entry.get("blockTime"),
            })
    return total, receipts
