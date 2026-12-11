"""Self-contained HTML rendering (inline CSS, zero external assets)."""

import html
import time
from decimal import Decimal

from . import qr
from .core import FIAT_CURRENCIES, FIAT_SYMBOLS, from_micro

CSS = """
:root{--bg:#070b14;--card:#0e1626;--card2:#111c31;--line:#1e2c47;--text:#e8eefc;
--muted:#8fa3c8;--green:#14f195;--purple:#9945ff;--amber:#ffb454;--red:#ff6b81}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(1000px 500px at 80% -10%,#1b2a52 0,var(--bg) 55%);
color:var(--text);font:16px/1.55 -apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:28px 20px 60px}
a{color:var(--green);text-decoration:none}a:hover{text-decoration:underline}
header{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}
.logo{font-size:26px;font-weight:800;letter-spacing:-.5px}
.logo span{background:linear-gradient(90deg,var(--green),var(--purple));
-webkit-background-clip:text;background-clip:text;color:transparent}
.tag{color:var(--muted);margin:4px 0 0}
.pill{display:inline-block;padding:3px 12px;border-radius:999px;font-size:13px;font-weight:700;
border:1px solid var(--line);background:var(--card2)}
.pill.paid,.pill.overpaid{color:#06281a;background:var(--green);border-color:var(--green)}
.pill.partial{color:#3a2400;background:var(--amber);border-color:var(--amber)}
.pill.expired{color:#fff;background:var(--red);border-color:var(--red)}
.pill.unpaid{color:var(--muted)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px;margin:22px 0}
.card{background:linear-gradient(180deg,var(--card2),var(--card));border:1px solid var(--line);
border-radius:16px;padding:18px}
.card h3{margin:0 0 6px;font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted)}
.big{font-size:25px;font-weight:800;letter-spacing:-.5px}
.sub{color:var(--muted);font-size:14px}
h2{margin:30px 0 12px;font-size:20px}
form.create{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
label{font-size:13px;color:var(--muted);display:block;margin-bottom:5px}
input,select,textarea{width:100%;background:#0a1220;color:var(--text);border:1px solid var(--line);
border-radius:10px;padding:11px 12px;font:inherit}
button,.btn{display:inline-block;background:linear-gradient(90deg,var(--green),#0fd0a5);color:#04241a;
border:0;border-radius:10px;padding:12px 20px;font:inherit;font-weight:800;cursor:pointer}
button.ghost,.btn.ghost{background:var(--card2);color:var(--text);border:1px solid var(--line)}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);
border-radius:16px;overflow:hidden}
th,td{padding:12px 14px;text-align:left;border-bottom:1px solid var(--line);font-size:15px}
th{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.07em}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:13px;word-break:break-all}
.notice{border:1px solid var(--amber);background:#2a1e08;color:#ffd9a0;border-radius:12px;padding:12px 16px;margin:16px 0}
.error{border-color:var(--red);background:#2a0d14;color:#ffc2cc}
.pay{display:grid;grid-template-columns:320px 1fr;gap:22px;align-items:start}
@media(max-width:760px){.pay{grid-template-columns:1fr}}
.qrbox{background:#fff;border-radius:18px;padding:14px}
.qrbox svg{width:100%;height:auto;display:block}
.kv{display:grid;grid-template-columns:170px 1fr;gap:8px 14px;margin:14px 0}
.kv dt{color:var(--muted)}.kv dd{margin:0}
footer{color:var(--muted);font-size:13px;margin-top:44px;border-top:1px solid var(--line);padding-top:16px}
.copyrow{display:flex;gap:10px}.copyrow input{flex:1}
"""


def esc(value):
    return html.escape(str(value), quote=True)


def fmt_fiat(currency, amount):
    amount = Decimal(str(amount))
    symbol = FIAT_SYMBOLS.get(currency, currency.upper() + " ")
    if currency in ("idr", "ngn", "php", "inr"):
        return f"{symbol}{amount:,.0f}"
    return f"{symbol}{amount:,.2f}"


def fmt_usdc(amount):
    return f"{Decimal(str(amount)):,.6f}".rstrip("0").rstrip(".") + " USDC"


def fmt_time(ts):
    return time.strftime("%d %b %Y %H:%M UTC", time.gmtime(ts)) if ts else "—"


def page(title, body):
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{esc(title)}</title><style>{CSS}</style></head>"
            f"<body><div class='wrap'>{body}"
            f"<footer>Rates by <a href='https://www.coingecko.com'>CoinGecko API</a> · "
            f"Payments verified on Solana mainnet via JSON-RPC · "
            f"SolInvoice never holds funds — customers pay the merchant wallet directly."
            f"</footer></div></body></html>")


def header():
    return ("<header><div><div class='logo'>◎ Sol<span>Invoice</span></div>"
            "<p class='tag'>USDC invoice links for freelancers &amp; merchants — "
            "price in your currency, get paid on Solana, verify on-chain.</p></div>"
            "<span class='pill'>CoinGecko × Superteam Long Tail</span></header>")


def status_pill(invoice):
    label = {"unpaid": "Unpaid", "partial": "Partially paid", "paid": "Paid ✓",
             "overpaid": "Paid (overpaid)", "expired": "Expired"}[invoice.status]
    return f"<span class='pill {invoice.status}'>{label}</span>"


def dashboard(invoices, rates, onchain_usdc, slot, error=None, notice=None):
    total_due = sum((inv.usdc_due for inv in invoices), Decimal(0))
    total_paid = sum((inv.received_usdc for inv in invoices), Decimal(0))
    open_count = sum(1 for inv in invoices if inv.status in ("unpaid", "partial"))
    usdc_idr = rates["usd-coin"]["idr"] if rates else None
    sol_usd = rates["solana"]["usd"] if rates else None
    sol_change = rates["solana"].get("usd_24h_change") if rates else None

    cards = f"""
    <div class="grid">
      <div class="card"><h3>Invoiced</h3><div class="big">{fmt_usdc(total_due)}</div>
        <div class="sub">{len(invoices)} invoice(s) · {open_count} open</div></div>
      <div class="card"><h3>Collected (verified on-chain)</h3><div class="big">{fmt_usdc(total_paid)}</div>
        <div class="sub">proven by Solana RPC receipts</div></div>
      <div class="card"><h3>USDC rate (CoinGecko)</h3>
        <div class="big">{fmt_fiat('idr', usdc_idr) if usdc_idr else 'n/a'}</div>
        <div class="sub">per 1 USDC · on-chain Solana price ${
          f'{onchain_usdc:.4f}' if onchain_usdc else 'n/a'}</div></div>
      <div class="card"><h3>SOL (CoinGecko)</h3>
        <div class="big">${sol_usd:,.2f}</div>
        <div class="sub">{sol_change:+.2f}% 24h · Solana slot {slot or 'n/a'}</div></div>
    </div>""" if rates else ""

    currency_options = "".join(
        f"<option value='{c}'{' selected' if c == 'idr' else ''}>"
        f"{c.upper()} ({FIAT_SYMBOLS[c]})</option>" for c in FIAT_CURRENCIES)
    create_form = f"""
    <h2>Create an invoice</h2>
    <div class="card"><form class="create" method="post" action="/create">
      <div><label>Your Solana wallet (receives USDC)</label>
        <input name="merchant_wallet" required placeholder="e.g. 7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"></div>
      <div><label>Your name / business</label>
        <input name="merchant_name" placeholder="e.g. Asel Studio"></div>
      <div><label>Customer</label><input name="customer_name" placeholder="Client name"></div>
      <div><label>Amount</label><input name="fiat_amount" required inputmode="decimal"
        placeholder="500000"></div>
      <div><label>Currency</label><select name="fiat_currency">{currency_options}</select></div>
      <div><label>Valid for (days)</label><input name="expiry_days" type="number"
        value="7" min="1" max="90"></div>
      <div style="grid-column:1/-1"><label>Description</label>
        <input name="description" placeholder="e.g. Logo design — final delivery"></div>
      <div><button type="submit">Create invoice link →</button></div>
    </form>
    <p class="sub">The USDC amount is locked at the live CoinGecko rate when you
    create the invoice. Share the link; the customer scans the QR with any
    Solana wallet (Solana Pay) and pays your wallet directly.</p></div>"""

    if invoices:
        rows = "".join(f"""
        <tr><td><a href="/i/{esc(inv.id)}">{esc(inv.id)}</a>
            <div class="sub">{esc(inv.description or inv.customer_name)}</div></td>
          <td>{fmt_fiat(inv.fiat_currency, inv.fiat_amount)}
            <div class="sub">{fmt_usdc(inv.usdc_amount)}</div></td>
          <td>{status_pill(inv)}
            <div class="sub">received {fmt_usdc(inv.received_usdc)}</div></td>
          <td class="sub">expires {fmt_time(inv.expires_at)}</td>
          <td><form method="post" action="/i/{esc(inv.id)}/check">
            <button class="ghost" type="submit">Check payment</button></form></td></tr>"""
            for inv in invoices)
        table = (f"<h2>Invoices</h2><table><tr><th>Invoice</th><th>Amount</th>"
                 f"<th>Status</th><th>Expiry</th><th></th></tr>{rows}</table>")
    else:
        table = ("<h2>Invoices</h2><div class='card'>No invoices yet — "
                 "create your first one above, or run "
                 "<span class='mono'>python3 invoicepay.py demo</span>.</div>")

    banners = ""
    if error:
        banners += f"<div class='notice error'>{esc(error)}</div>"
    if notice:
        banners += f"<div class='notice'>{esc(notice)}</div>"
    return page("SolInvoice — USDC invoice links on Solana",
                header() + banners + cards + create_form + table)


def invoice_page(invoice, base_url="", error=None, notice=None):
    pay_url = invoice.solana_pay_url()
    link = f"{base_url}/i/{invoice.id}" if base_url else f"/i/{invoice.id}"
    try:
        qr_svg = qr.to_svg(pay_url)
    except ValueError:
        qr_svg = "<p>QR unavailable — use the payment link below.</p>"
    receipts = ""
    if invoice.receipts:
        items = "".join(
            f"<li>{fmt_usdc(from_micro(r['micro']))} · "
            f"<a href='https://solscan.io/tx/{esc(r['signature'])}'>"
            f"<span class='mono'>{esc(r['signature'][:16])}…</span></a>"
            f"{' · from <span class=mono>' + esc((r['payer'] or '')[:12]) + '…</span>' if r.get('payer') else ''}"
            f" · {fmt_time(r.get('block_time') or 0)}</li>"
            for r in invoice.receipts)
        receipts = f"<h2>On-chain receipts</h2><div class='card'><ul>{items}</ul></div>"
    banners = ""
    if invoice.demo:
        banners += ("<div class='notice'>Demo invoice — the merchant wallet is a "
                    "placeholder. Do not pay it; create your own invoice with "
                    "your real wallet.</div>")
    if error:
        banners += f"<div class='notice error'>{esc(error)}</div>"
    if notice:
        banners += f"<div class='notice'>{esc(notice)}</div>"
    remaining = from_micro(invoice.remaining_micro)
    body = f"""
    {header()}
    <p><a href="/">← All invoices</a></p>
    {banners}
    <h2>{esc(invoice.id)} {status_pill(invoice)}</h2>
    <div class="pay">
      <div>
        <div class="qrbox">{qr_svg}</div>
        <p class="sub" style="text-align:center">Scan with Phantom, Solflare, or any
        Solana Pay wallet</p>
      </div>
      <div class="card">
        <div class="big">{fmt_usdc(invoice.usdc_amount)}</div>
        <div class="sub">= {fmt_fiat(invoice.fiat_currency, invoice.fiat_amount)}
          at the CoinGecko rate locked on {fmt_time(invoice.created_at)}
          (1 USDC = {fmt_fiat(invoice.fiat_currency, invoice.usdc_rate_in_fiat)}) ·
          ≈ {esc(invoice.sol_equivalent)} SOL at creation</div>
        <dl class="kv">
          <dt>From</dt><dd>{esc(invoice.merchant_name)}</dd>
          <dt>To</dt><dd>{esc(invoice.customer_name or '—')}</dd>
          <dt>Description</dt><dd>{esc(invoice.description or '—')}</dd>
          <dt>Merchant wallet</dt><dd class="mono">{esc(invoice.merchant_wallet)}</dd>
          <dt>Reference key</dt><dd class="mono">{esc(invoice.reference)}</dd>
          <dt>Received</dt><dd>{fmt_usdc(invoice.received_usdc)}
            {f'· remaining {fmt_usdc(remaining)}' if invoice.remaining_micro else ''}</dd>
          <dt>Expires</dt><dd>{fmt_time(invoice.expires_at)}</dd>
          <dt>Last checked</dt><dd>{fmt_time(invoice.last_checked_at)}</dd>
        </dl>
        <label>Shareable invoice link</label>
        <div class="copyrow"><input readonly value="{esc(link)}" id="link">
          <button class="ghost" onclick="navigator.clipboard.writeText(
            document.getElementById('link').value)">Copy</button></div>
        <label style="margin-top:12px">Solana Pay URL</label>
        <div class="copyrow"><input readonly value="{esc(pay_url)}" id="pay">
          <button class="ghost" onclick="navigator.clipboard.writeText(
            document.getElementById('pay').value)">Copy</button></div>
        <form method="post" action="/i/{esc(invoice.id)}/check" style="margin-top:18px">
          <button type="submit">✓ Check payment on-chain</button>
          <a class="btn ghost" href="{esc(pay_url)}">Open in wallet</a>
        </form>
        <p class="sub">Verification reads Solana mainnet directly:
        getSignaturesForAddress(reference) → getTransaction → USDC token-balance
        delta to the merchant. No indexer, no trust in the payer's screenshot.</p>
      </div>
    </div>
    {receipts}"""
    return page(f"{invoice.id} — SolInvoice", body)
