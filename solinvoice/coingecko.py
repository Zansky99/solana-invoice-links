"""CoinGecko Pro API client (standard library only).

The API key is read only from the COINGECKO_API_KEY environment variable
and sent as the x-cg-pro-api-key header. It is never logged or written
to any output.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal

from .core import FIAT_CURRENCIES, USDC_MINT

BASE_URL = "https://pro-api.coingecko.com/api/v3"


class CoinGeckoError(RuntimeError):
    pass


class CoinGecko:
    def __init__(self, api_key=None, base_url=BASE_URL, timeout=20):
        self.api_key = api_key if api_key is not None else os.environ.get(
            "COINGECKO_API_KEY", "")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._cache = {}  # path -> (expires_at, payload)

    def _get(self, path, params=None, cache_seconds=0):
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        now = time.time()
        if cache_seconds and url in self._cache and self._cache[url][0] > now:
            return self._cache[url][1]
        if not self.api_key:
            raise CoinGeckoError(
                "COINGECKO_API_KEY is not set. Export your CoinGecko API key "
                "first (see README / .env.example).")
        req = urllib.request.Request(url, headers={
            "x-cg-pro-api-key": self.api_key,
            "Accept": "application/json",
            "User-Agent": "SolInvoice/1.0 (+https://github.com/Zansky99/solana-invoice-links)",
        })
        last_error = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.load(resp)
                if cache_seconds:
                    self._cache[url] = (now + cache_seconds, payload)
                return payload
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")[:300]
                if exc.code in (429, 500, 502, 503) and attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    last_error = exc
                    continue
                raise CoinGeckoError(
                    f"CoinGecko API HTTP {exc.code} for {path}: {body}") from exc
            except urllib.error.URLError as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise CoinGeckoError(f"CoinGecko API unreachable: {exc}") from exc
        raise CoinGeckoError(f"CoinGecko API failed after retries: {last_error}")

    def ping(self):
        return self._get("/ping")

    def rates(self, cache_seconds=60):
        """Live USDC + SOL prices in every supported fiat currency.

        GET /simple/price?ids=usd-coin,solana&vs_currencies=...
        This is the conversion engine: an invoice priced in IDR/EUR/...
        is settled in USDC at the CoinGecko rate locked at creation.
        """
        payload = self._get("/simple/price", {
            "ids": "usd-coin,solana",
            "vs_currencies": ",".join(FIAT_CURRENCIES),
            "include_24hr_change": "true",
            "include_last_updated_at": "true",
        }, cache_seconds=cache_seconds)
        out = {}
        for coin in ("usd-coin", "solana"):
            entry = payload.get(coin)
            if not entry:
                raise CoinGeckoError(f"CoinGecko /simple/price missing {coin}")
            out[coin] = {
                cur: Decimal(str(entry[cur]))
                for cur in FIAT_CURRENCIES if cur in entry
            }
            out[coin]["usd_24h_change"] = entry.get("usd_24h_change")
            out[coin]["last_updated_at"] = entry.get("last_updated_at")
        return out

    def usdc_onchain_price_usd(self, cache_seconds=60):
        """USDC price from Solana DEX pools (depeg guard).

        GET /onchain/simple/networks/solana/token_price/{USDC mint}
        Cross-checks the aggregated /simple/price against what USDC
        actually trades for on Solana itself.
        """
        payload = self._get(
            f"/onchain/simple/networks/solana/token_price/{USDC_MINT}",
            cache_seconds=cache_seconds)
        prices = (payload.get("data", {}).get("attributes", {})
                  .get("token_prices", {}))
        raw = prices.get(USDC_MINT)
        if raw is None:
            raise CoinGeckoError("CoinGecko onchain token_price missing USDC")
        return Decimal(str(raw))
