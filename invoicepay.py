#!/usr/bin/env python3
"""SolInvoice — USDC invoice links on Solana, priced with CoinGecko.

Usage:
  export COINGECKO_API_KEY=<your key>
  python3 invoicepay.py serve [--port 8791]     web dashboard + invoice pages
  python3 invoicepay.py demo                    seed demo invoices (live rates)
  python3 invoicepay.py create --wallet <addr> --amount 500000 --currency idr \
      --name "Asel Studio" --customer "Client" --description "Logo design"
  python3 invoicepay.py list
  python3 invoicepay.py check <invoice-id>      verify payment on-chain
  python3 invoicepay.py rates                   live CoinGecko rates
"""

import argparse
import json
import sys

from solinvoice import render
from solinvoice.coingecko import CoinGecko
from solinvoice.core import demo_merchant_wallet
from solinvoice.server import serve
from solinvoice.solana_rpc import SolanaRPC
from solinvoice.store import InvoiceStore, check_invoice, create_invoice


def build(args):
    return InvoiceStore(args.db), CoinGecko(), SolanaRPC()


def cmd_serve(args):
    store, coingecko, rpc = build(args)
    serve(store, coingecko, rpc, host=args.host, port=args.port)


def cmd_demo(args):
    store, coingecko, rpc = build(args)
    wallet = demo_merchant_wallet()
    samples = [
        ("Asel Studio", "Budi (Jakarta)", "Logo design — final delivery",
         "idr", "500000"),
        ("Asel Studio", "Sarah (Berlin)", "Landing page copywriting",
         "eur", "120"),
        ("Warung Digital", "Online order #42", "1x e-book bundle",
         "usd", "25"),
    ]
    for name, customer, desc, currency, amount in samples:
        invoice, warnings = create_invoice(
            store, coingecko, merchant_wallet=wallet, merchant_name=name,
            customer_name=customer, description=desc, fiat_currency=currency,
            fiat_amount=amount, expiry_days=7, demo=True)
        print(f"{invoice.id}: {render.fmt_fiat(currency, amount)} = "
              f"{render.fmt_usdc(invoice.usdc_amount)}  /i/{invoice.id}")
        for warning in warnings:
            print(f"  warning: {warning}")
    print("Demo invoices created (placeholder wallet — do not pay them).")
    print("Run: python3 invoicepay.py serve")


def cmd_create(args):
    store, coingecko, rpc = build(args)
    invoice, warnings = create_invoice(
        store, coingecko, merchant_wallet=args.wallet,
        merchant_name=args.name, customer_name=args.customer,
        description=args.description, fiat_currency=args.currency,
        fiat_amount=args.amount, expiry_days=args.expiry_days)
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print(json.dumps({**invoice.to_dict(),
                      "solana_pay_url": invoice.solana_pay_url()}, indent=2))


def cmd_list(args):
    store, _, _ = build(args)
    for inv in store.list():
        print(f"{inv.id}  {inv.status:9s}  "
              f"{render.fmt_fiat(inv.fiat_currency, inv.fiat_amount):>14s}  "
              f"{render.fmt_usdc(inv.usdc_amount):>16s}  "
              f"received {render.fmt_usdc(inv.received_usdc)}  "
              f"{inv.description}")


def cmd_check(args):
    store, _, rpc = build(args)
    invoice = store.get(args.invoice_id)
    if not invoice:
        print(f"invoice {args.invoice_id} not found", file=sys.stderr)
        return 1
    check_invoice(store, rpc, invoice)
    print(f"{invoice.id}: status={invoice.status} "
          f"received={render.fmt_usdc(invoice.received_usdc)} "
          f"due={render.fmt_usdc(invoice.usdc_amount)} "
          f"receipts={len(invoice.receipts)}")
    for receipt in invoice.receipts:
        print(f"  tx https://solscan.io/tx/{receipt['signature']}")
    return 0


def cmd_rates(args):
    _, coingecko, rpc = build(args)
    rates = coingecko.rates(cache_seconds=0)
    print("CoinGecko live rates:")
    for currency in ("idr", "usd", "eur", "sgd"):
        print(f"  1 USDC = {render.fmt_fiat(currency, rates['usd-coin'][currency])}"
              f"   1 SOL = {render.fmt_fiat(currency, rates['solana'][currency])}")
    print(f"  USDC on-chain (Solana DEX) = "
          f"${coingecko.usdc_onchain_price_usd():.6f}")
    print(f"  Solana slot {rpc.slot()} · health {rpc.health()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="data/invoices.json",
                        help="invoice store path (default data/invoices.json)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("serve", help="run the web dashboard")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8791)
    p.set_defaults(func=cmd_serve)

    sub.add_parser("demo", help="seed demo invoices at live rates").set_defaults(
        func=cmd_demo)

    p = sub.add_parser("create", help="create an invoice")
    p.add_argument("--wallet", required=True)
    p.add_argument("--amount", required=True)
    p.add_argument("--currency", default="idr")
    p.add_argument("--name", default="SolInvoice")
    p.add_argument("--customer", default="")
    p.add_argument("--description", default="")
    p.add_argument("--expiry-days", type=int, default=7)
    p.set_defaults(func=cmd_create)

    sub.add_parser("list", help="list invoices").set_defaults(func=cmd_list)

    p = sub.add_parser("check", help="verify an invoice payment on-chain")
    p.add_argument("invoice_id")
    p.set_defaults(func=cmd_check)

    sub.add_parser("rates", help="show live CoinGecko rates").set_defaults(
        func=cmd_rates)

    args = parser.parse_args()
    try:
        return args.func(args) or 0
    except (ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
