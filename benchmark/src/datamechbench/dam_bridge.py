"""Public DAM offer interoperability, without inventing hidden seller data."""

from __future__ import annotations

import hashlib
import io
import json
import math
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ._vendor.dam.pricefunction import PriceFunction
from .resource_artifacts import seal_artifacts


@dataclass(frozen=True)
class PublicOffer:
    seller_id: str
    row_count: int
    full_price: float

    def quote(self, quantity: int) -> float:
        if (
            isinstance(quantity, bool)
            or not isinstance(quantity, int)
            or not 0 <= quantity <= self.row_count
        ):
            raise ValueError("quantity must be an integer within the offered row count")
        if self.row_count <= 0 or not math.isfinite(self.full_price) or self.full_price < 0:
            raise ValueError("invalid offer")
        return self.full_price * quantity / self.row_count


def validate_purchase(offers, quantities, budget):
    if not math.isfinite(budget) or budget < 0:
        raise ValueError("finite nonnegative budget required")
    if set(offers) != set(quantities):
        raise ValueError("exact seller inventory required")
    payments = {seller: offer.quote(quantities[seller]) for seller, offer in offers.items()}
    total = sum(payments.values())
    return dict(
        payments=payments,
        total_payment=total,
        budget_feasible=total <= budget + 1e-9,
        payment_semantics="posted quote, not elicited reservation cost",
    )


def build_public_bridge(archive_path: Path, receipt_path: Path, root: Path, output: Path):
    if output.exists() and any(output.iterdir()):
        raise ValueError("output must be empty")
    receipt = json.loads(receipt_path.read_text())
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    if digest != receipt["sha256"] or archive_path.stat().st_size != receipt["expected_bytes"]:
        raise ValueError("source archive integrity mismatch")
    rows = []
    parity = []
    markets = []
    members = []
    with zipfile.ZipFile(archive_path) as archive:
        # Read only declared JSON, CSV, and text. Never unpickle published models.
        for index in range(5):
            prefix = f"marketinfo/{index}/"
            budget = float(archive.read(prefix + "price/budget.txt"))
            seller_ids = np.loadtxt(
                io.BytesIO(archive.read(prefix + "sellerid.txt")), dtype=int
            ).tolist()
            prices = np.loadtxt(
                io.BytesIO(archive.read(prefix + "price/price.txt")), delimiter=",", dtype=str
            )
            markets.append(
                dict(
                    market_id=index,
                    budget=budget,
                    seller_count=len(seller_ids),
                    hidden_full_seller_rows_present=False,
                )
            )
            for seller in seller_ids:
                summary_name = prefix + f"summary/{seller}.csv.json"
                preview_name = prefix + f"summary/{seller}.csvsamples.csv"
                summary_raw = archive.read(summary_name)
                preview_raw = archive.read(preview_name)
                summary = json.loads(summary_raw)
                row_count = int(summary["row_number"])
                preview = np.loadtxt(io.BytesIO(preview_raw))
                offer = PublicOffer(str(seller), row_count, float(prices[seller, 1]))
                upstream = PriceFunction()
                upstream.setup(offer.full_price, str(prices[seller, 0]), row_count)
                for quantity in sorted({0, 1, min(5, row_count), row_count // 2, row_count}):
                    local = offer.quote(quantity)
                    expected = upstream.get_price_samplesize(quantity)
                    parity.append(
                        dict(
                            market_id=index,
                            seller_id=seller,
                            quantity=quantity,
                            adapter_quote=local,
                            author_quote=expected,
                            absolute_difference=abs(local - expected),
                        )
                    )
                rows.append(
                    dict(
                        market_id=index,
                        seller_id=seller,
                        reported_row_count=row_count,
                        reported_columns=int(summary["column_number"]),
                        preview_rows=len(np.atleast_2d(preview)),
                        source_price_mode=str(prices[seller, 0]),
                        full_posted_quote=offer.full_price,
                        preview_sha256=hashlib.sha256(preview_raw).hexdigest(),
                        summary_sha256=hashlib.sha256(summary_raw).hexdigest(),
                    )
                )
                members.extend(
                    [
                        dict(path=summary_name, sha256=hashlib.sha256(summary_raw).hexdigest()),
                        dict(path=preview_name, sha256=hashlib.sha256(preview_raw).hexdigest()),
                    ]
                )
        full_rows = [n for n in archive.namelist() if "/features/" in n or "/data_seller/" in n]
        if full_rows:
            raise ValueError("source scope changed: review new full seller data before admission")
    result = dict(
        market_count=len(markets),
        offer_count=len(rows),
        offer_preview_pairs=len(rows),
        author_price_comparisons=len(parity),
        maximum_price_difference=max(r["absolute_difference"] for r in parity),
        price_parity_passed=all(r["absolute_difference"] < 1e-10 for r in parity),
        paired_post_purchase_utility_count=0,
        source_price_semantics="Externally specified DAM benchmark quotes, not observed marketplace transactions.",
        claim_scope="Public offer/preview interoperability only. The released archive omits complete seller data; no hidden-data purchase score or transaction evidence is fabricated.",
        repository_license="Apache-2.0",
        raw_distribution="Fetch-only source archive; pinned public URL and hash, original license retained.",
    )
    output.mkdir(parents=True, exist_ok=True)
    for name, payload in [
        ("offers.json", rows),
        ("markets.json", markets),
        ("price_parity.json", parity),
        ("member_inventory.json", members),
        ("summary.json", result),
        ("source_receipt.json", receipt),
    ]:
        (output / name).write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n")
    seal_artifacts(
        output, [Path(__file__), root / "benchmark/src/datamechbench/_vendor/dam/pricefunction.py"]
    )
    return result
