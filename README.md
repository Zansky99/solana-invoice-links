# ◎ SolInvoice — USDC invoice links on Solana

**Price in your currency. Get paid in USDC on Solana. Verify on-chain —
no indexer, no screenshots, no trust required.**

SolInvoice is for freelancers and small merchants who bill clients in
rupiah, euros, or dollars but want to be paid in stablecoins. Create an
invoice in the currency you think in; SolInvoice locks the USDC amount
at the **live CoinGecko rate**, gives you a shareable payment page with
a **Solana Pay QR code**, and later **proves payment directly from
Solana mainnet** — partial payments, overpayments, and expiry included.
Funds go straight from the customer's wallet to yours; SolInvoice never
holds money and needs no wallet connection or sign-up.

Built for the **CoinGecko API × Superteam "Long Tail" Hackathon —
Consumer Apps track** (payment flows), December 2026. Zero-dependency
Python 3.10+ (standard library only, including a from-scratch QR
encoder).

![SolInvoice dashboard with live CoinGecko rates](docs/dashboard.png)

![Invoice payment page with Solana Pay QR code](docs/invoice-page.png)

## How it works

1. **Create** — merchant enters their Solana wallet, customer, amount,
   and currency (IDR, USD, EUR, GBP, SGD, MYR, PHP, NGN, INR, BRL).
   The USDC amount is converted and *locked* at the CoinGecko rate of
   that moment, so neither side is exposed to rate drift afterwards.
2. **Share** — every invoice gets a page (`/i/INV-20261211-2HDN`) with a
   QR code encoding a standard Solana Pay transfer request
   (`solana:<wallet>?amount=…&spl-token=<USDC mint>&reference=…&memo=…`),
   a copyable link, and the locked-rate breakdown. Customers pay with
   Phantom, Solflare, or any Solana Pay wallet — no account needed.
3. **Verify** — one click (or `invoicepay.py check <id>`) reads Solana
   mainnet directly: `getSignaturesForAddress(reference)` finds the
   payment transaction(s), `getTransaction` (jsonParsed) proves how
   much USDC actually landed in the merchant's token account via
   pre/post token balances, compared in integer micro-USDC. Status
   becomes `paid`, `partial`, `overpaid`, or `expired`, with Solscan
   receipt links and the payer address.

## Setup

Requirements: **Python 3.10+** (standard library only) and a
**CoinGecko API key** (Pro/Analyst plan endpoints are used).

```bash
git clone https://github.com/Zansky99/solana-invoice-links.git
cd solana-invoice-links

export COINGECKO_API_KEY=<your key>     # see .env.example; never commit it
# optional: export SOLANA_RPC_URL=https://your-rpc-endpoint

python3 invoicepay.py demo              # seed 3 demo invoices at live rates
python3 invoicepay.py serve             # http://127.0.0.1:8791/
```

CLI:

```bash
python3 invoicepay.py rates             # live CoinGecko rates + Solana slot
python3 invoicepay.py create --wallet <your-solana-address> \
    --amount 500000 --currency idr --name "Asel Studio" \
    --customer "Budi" --description "Logo design — final delivery"
python3 invoicepay.py list
python3 invoicepay.py check INV-20261211-2HDN   # verify payment on-chain
```

Invoices persist in `data/invoices.json` (git-ignored; override with
`--db` / `SOLINVOICE_DB`). JSON API: `GET /api/invoices.json`,
`GET /api/rates.json`, `GET /healthz`.

## How CoinGecko API is used

CoinGecko is the pricing engine — without it there is no invoice.
All calls go to `https://pro-api.coingecko.com/api/v3` with the
`x-cg-pro-api-key` header; the key is read only from the
`COINGECKO_API_KEY` environment variable and never logged or stored.

| Endpoint | What it powers |
|---|---|
| `GET /simple/price?ids=usd-coin,solana&vs_currencies=idr,usd,eur,gbp,sgd,myr,php,ngn,inr,brl&include_24hr_change=true` | **Fiat→USDC conversion** for every invoice (the rate is locked into the invoice at creation), the informational SOL-equivalent amount, and the dashboard rate cards (USDC/IDR, SOL price + 24h change) |
| `GET /onchain/simple/networks/solana/token_price/EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` | **Depeg guard**: USDC's price on Solana DEXes is cross-checked at invoice creation; if it trades >0.5% away from $1 the merchant is warned before accepting payment. Also shown on the dashboard |
| `GET /ping` | Key/connectivity sanity check |

Example (live, 11 Dec 2026): an invoice for **Rp500,000** locked at
1 USDC = Rp18,424 (CoinGecko) becomes **27.138338 USDC**
(≈ 0.471 SOL at creation). See
[`examples/sample-invoice.json`](examples/sample-invoice.json).
Data attribution ("Rates by CoinGecko API") is shown on every page.

## How Solana is used

Solana is the settlement and proof layer:

- **Solana Pay transfer requests** — the QR code and "Open in wallet"
  link encode recipient, exact USDC amount, the USDC SPL mint
  (`EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`), a unique
  **reference public key** per invoice, label, and memo. Any Solana
  Pay wallet can pay it; the reference key is included in the
  transaction as a read-only account.
- **On-chain verification via JSON-RPC** (mainnet-beta by default,
  `SOLANA_RPC_URL` to override):
  `getSignaturesForAddress(reference)` → `getTransaction`
  (jsonParsed, `maxSupportedTransactionVersion` 1 with fallback) →
  USDC token-balance delta to the merchant owner. This detects exact,
  partial, and over-payments and identifies the payer — with no
  indexer, webhook, or third-party payment processor.
- **Chain state** — `getSlot` / `getHealth` on the dashboard and
  `/healthz`; `getTokenAccountsByOwner` checks whether the merchant
  wallet has a USDC token account yet.
- **Base58 + QR from scratch** — public-key validation, reference-key
  generation, and the QR encoder (byte mode, versions 1–10, EC levels
  L/M, Reed–Solomon + mask penalty evaluation) are implemented in
  pure standard-library Python, so the whole product runs anywhere
  Python does. The QR output was verified against a real barcode
  decoder (zxing) for payloads from 5 to 271 bytes.

## Project layout

```
invoicepay.py            CLI: serve / demo / create / list / check / rates
solinvoice/
  core.py                base58, invoice model, fiat->USDC conversion, status
  coingecko.py           CoinGecko Pro client (env key, cache, retries)
  solana_rpc.py          Solana RPC client + payment verification
  qr.py                  QR Code encoder -> inline SVG (zero-dependency)
  store.py               JSON persistence + create/check service layer
  render.py              dashboard + invoice page HTML (self-contained)
  server.py              HTTP server + JSON API (http.server)
tests/test_solinvoice.py 18 offline unit tests (no key/network needed)
examples/                a real invoice created at live rates
docs/                    dashboard + invoice-page screenshots (live data)
```

## Tests

```bash
python3 -m unittest discover -s tests -v   # 18 tests, fully offline
```

Coverage: base58 vectors + pubkey validation, fiat→USDC conversion
against real rate shapes, depeg guard, Solana Pay URL construction,
status classification (unpaid/partial/paid/overpaid/expired), USDC
receipt parsing from jsonParsed transactions (exact payment, failed
tx, wrong merchant, wrong mint), and QR matrix structure.

Live checks performed during development (11 Dec 2026): CoinGecko
`/ping`, `/simple/price` (USDC = Rp18,424.68, SOL = $57.56), onchain
USDC token price ($1.0018); Solana RPC `getHealth`/`getSlot`
(slot ≈ 480,091,601); demo invoice on-chain check correctly reported
`unpaid, received 0`; and the receipt parser was run against real
mainnet USDC transactions, correctly extracting recipient amounts.

## Honest limits

- **Verification needs the reference key.** Payments made outside the
  Solana Pay link/QR (e.g. a manual transfer to the wallet) won't be
  matched to an invoice automatically — that's the standard Solana Pay
  trade-off, and why the link matters.
- **The locked rate is a quote, not a hedge.** The USDC amount is fixed
  at creation; if the fiat rate moves before payment, the merchant
  still receives the locked USDC amount (shown transparently on the
  invoice page).
- **Single-merchant, self-hosted.** Invoices live in a local JSON
  file; there are no accounts, emails, or hosted links yet. Run it
  behind your own domain/reverse proxy to share links publicly.
- **Demo invoices use a placeholder wallet** with no known key and are
  clearly labelled "do not pay".
- Not financial advice; USDC is issued by Circle and carries issuer
  risk, which the depeg guard only partially mitigates.

## License

MIT — see [LICENSE](LICENSE).
