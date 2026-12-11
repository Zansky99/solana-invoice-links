"""HTTP server: dashboard, invoice pages, JSON API (stdlib http.server)."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import render
from .store import check_invoice, create_invoice


def make_handler(store, coingecko, rpc):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # keep console clean
            pass

        def _send(self, body, content_type="text/html; charset=utf-8", status=200):
            data = body.encode() if isinstance(body, str) else body
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _redirect(self, location):
            self.send_response(303)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _form(self):
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length).decode()
            return {k: v[0] for k, v in parse_qs(raw).items()}

        def _base_url(self):
            host = self.headers.get("Host", "127.0.0.1")
            return f"http://{host}"

        def do_GET(self):
            path = urlparse(self.path).path
            query = parse_qs(urlparse(self.path).query)
            try:
                if path == "/":
                    rates = onchain = slot = None
                    error = query.get("error", [None])[0]
                    try:
                        rates = coingecko.rates()
                        onchain = coingecko.usdc_onchain_price_usd()
                    except Exception as exc:
                        error = error or str(exc)
                    try:
                        slot = rpc.slot()
                    except Exception:
                        pass
                    self._send(render.dashboard(
                        store.list(), rates, onchain, slot, error=error,
                        notice=query.get("notice", [None])[0]))
                elif path.startswith("/i/"):
                    invoice = store.get(path[3:])
                    if not invoice:
                        self._send(render.page("Not found",
                                               "<h2>Invoice not found</h2>"),
                                   status=404)
                    else:
                        self._send(render.invoice_page(
                            invoice, self._base_url(),
                            error=query.get("error", [None])[0],
                            notice=query.get("notice", [None])[0]))
                elif path == "/api/invoices.json":
                    self._send(json.dumps(
                        [inv.to_dict() for inv in store.list()], indent=2),
                        "application/json")
                elif path == "/api/rates.json":
                    rates = coingecko.rates()
                    payload = {
                        coin: {k: (str(v) if v is not None else None)
                               for k, v in values.items()}
                        for coin, values in rates.items()}
                    payload["usdc_onchain_price_usd"] = str(
                        coingecko.usdc_onchain_price_usd())
                    payload["attribution"] = "CoinGecko API"
                    self._send(json.dumps(payload, indent=2), "application/json")
                elif path == "/healthz":
                    self._send(json.dumps({"ok": True, "slot": rpc.slot()}),
                               "application/json")
                else:
                    self._send(render.page("Not found", "<h2>Not found</h2>"),
                               status=404)
            except Exception as exc:
                self._send(render.page("Error",
                                       f"<div class='notice error'>{render.esc(exc)}</div>"),
                           status=500)

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                if path == "/create":
                    form = self._form()
                    try:
                        invoice, warnings = create_invoice(
                            store, coingecko,
                            merchant_wallet=form.get("merchant_wallet", ""),
                            merchant_name=form.get("merchant_name", ""),
                            customer_name=form.get("customer_name", ""),
                            description=form.get("description", ""),
                            fiat_currency=form.get("fiat_currency", "usd"),
                            fiat_amount=form.get("fiat_amount", ""),
                            expiry_days=int(form.get("expiry_days") or 7))
                    except (ValueError, RuntimeError) as exc:
                        self._redirect("/?error=" + _quote(str(exc)))
                        return
                    suffix = ("?notice=" + _quote(" ".join(warnings))) if warnings else ""
                    self._redirect(f"/i/{invoice.id}{suffix}")
                elif path.startswith("/i/") and path.endswith("/check"):
                    invoice_id = path[3:-len("/check")]
                    invoice = store.get(invoice_id)
                    if not invoice:
                        self._send(render.page("Not found",
                                               "<h2>Invoice not found</h2>"),
                                   status=404)
                        return
                    self._form()  # drain body
                    try:
                        check_invoice(store, rpc, invoice)
                        notice = (f"On-chain check complete: status "
                                  f"{invoice.status}, received "
                                  f"{render.fmt_usdc(invoice.received_usdc)} "
                                  f"of {render.fmt_usdc(invoice.usdc_amount)}.")
                        self._redirect(f"/i/{invoice.id}?notice={_quote(notice)}")
                    except Exception as exc:
                        self._redirect(f"/i/{invoice.id}?error={_quote(str(exc))}")
                else:
                    self._send(render.page("Not found", "<h2>Not found</h2>"),
                               status=404)
            except Exception as exc:
                self._send(render.page("Error",
                                       f"<div class='notice error'>{render.esc(exc)}</div>"),
                           status=500)

    return Handler


def _quote(text):
    from urllib.parse import quote
    return quote(text)


def serve(store, coingecko, rpc, host="127.0.0.1", port=8791):
    server = ThreadingHTTPServer((host, port), make_handler(store, coingecko, rpc))
    print(f"SolInvoice running at http://{host}:{port}/  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
