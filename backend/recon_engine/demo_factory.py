"""Deterministic 8-feed enterprise migration-chaos demo generator with machine-readable ground truth."""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import random
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List

import yaml


def generate_demo_dataset(
    output_root: str,
    *,
    seed: int = 42,
    rows_per_feed: int = 120,
) -> Dict[str, Any]:
    """
    Generate a deterministic 8-feed Source vs Target migration dataset exercising every required
    ingestion repair, normalization rule, duplicate policy, orphan detection, and 6-class drift pattern:

    1. Customers  : Unquoted-delimiter CSV repair alongside valid RFC-4180 quoted commas + STRING_TRUNCATION (width 20)
    2. Orders     : 100% clean feed (PASS, 0 discrepancies)
    3. Invoices   : CONSTANT_MULTIPLIER (1.18x on GROSS_AMOUNT)
    4. Inventory  : CONSTANT_OFFSET (+25 units on ON_HAND_QTY)
    5. GL_Entries : PRECISION_ROUNDING (POSTED_AMOUNT rounded from 4 decimals to 2 decimals)
    6. Shipments  : Date CONSTANT_OFFSET (+1 day shift on SHIP_DATE)
    7. Products   : NULL_DEFAULT_COERCION (NULL -> 'STANDARD' on DISCOUNT_TIER) + WHITESPACE_OR_CASE_DRIFT on CATEGORY_NAME
    8. Tax_Rates  : Duplicate primary keys (dup_mode testing) + 1 orphan row in Source
    + Orphan file : `Legacy_Archive_Audit_2025.csv` in Source directory (remains unpaired in folder scan)
    """
    rng = random.Random(seed)
    n = max(40, int(rows_per_feed))

    base_dir = os.path.abspath(output_root)
    src_dir = os.path.join(base_dir, "source")
    tgt_dir = os.path.join(base_dir, "target")
    os.makedirs(src_dir, exist_ok=True)
    os.makedirs(tgt_dir, exist_ok=True)

    expected_feeds: Dict[str, Dict[str, Any]] = {}
    manifest_jobs: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 1. Customers: Unquoted-delimiter repair + valid quoted commas + STRING_TRUNCATION (width 20)
    # ------------------------------------------------------------------
    cust_src = os.path.join(src_dir, "Customers_20261009120000.csv")
    cust_tgt = os.path.join(tgt_dir, "APT_Customers_20261009120500.csv")
    cust_headers = ["CUSTOMER_ID", "CUSTOMER_NAME", "COUNTRY_CODE", "CREDIT_LIMIT", "BILLING_ADDRESS"]
    unquoted_repair_count = 0
    addr_trunc_count = 0

    with open(cust_src, "w", encoding="utf-8", newline="") as fs, \
         open(cust_tgt, "w", encoding="utf-8", newline="") as ft:
        ws = csv.writer(fs, quoting=csv.QUOTE_MINIMAL)
        wt = csv.writer(ft, quoting=csv.QUOTE_MINIMAL)
        ws.writerow(cust_headers)
        wt.writerow(cust_headers)

        for i in range(1, n + 1):
            cid = f"00{1000 + i}"  # Leading-zero customer code!
            country = ("US", "GB", "DE", "CA", "IN")[i % 5]
            limit_val = f"{(i * 250) + 1000}.00"

            if i % 6 == 0:
                # Valid RFC-4180 quoted comma in both Source and Target
                cname = f"Acme Holdings, Tier {i % 4} LLC"
                addr_s = f"{100 + i} Enterprise Boulevard Suite {i}"
            elif i % 10 == 1:
                # Deliberate unquoted extra comma in Source raw text (repaired unambiguously into CUSTOMER_NAME
                # because COUNTRY_CODE is a 2-letter ENUM and CREDIT_LIMIT is numeric!)
                cname_clean = f"Vanguard Partners, Region {i}"
                addr_s = f"{200 + i} Lexington Corporate Plaza Floor 8"
                addr_t = addr_s[:20]
                if len(addr_t) < len(addr_s):
                    addr_trunc_count += 1
                # Write raw unquoted line to Source
                fs.write(f"{cid},{cname_clean},{country},{limit_val},{addr_s}\r\n")
                wt.writerow([cid, cname_clean, country, limit_val, addr_t])
                unquoted_repair_count += 1
                continue
            else:
                cname = f"Global Client {i:04d}"
                addr_s = f"{300 + i} International Commerce Parkway North"

            addr_t = addr_s[:20]  # Target schema truncated BILLING_ADDRESS to VARCHAR(20)
            if len(addr_t) < len(addr_s):
                addr_trunc_count += 1
            ws.writerow([cid, cname, country, limit_val, addr_s])
            wt.writerow([cid, cname, country, limit_val, addr_t])

    expected_feeds["Customers"] = {
        "status": "FAIL",
        "keys": ["CUSTOMER_ID"],
        "source_rows": n,
        "target_rows": n,
        "value_mismatch": addr_trunc_count,
        "repaired_rows_src": unquoted_repair_count,
        "expected_diagnostics": {"BILLING_ADDRESS": "STRING_TRUNCATION"},
    }
    manifest_jobs.append({
        "name": "Customers",
        "src": os.path.relpath(cust_src, base_dir),
        "tgt": os.path.relpath(cust_tgt, base_dir),
        "keys": ["CUSTOMER_ID"],
    })

    # ------------------------------------------------------------------
    # 2. Orders: Clean 100% matching feed (PASS)
    # ------------------------------------------------------------------
    ord_src = os.path.join(src_dir, "Orders_20261009120000.csv")
    ord_tgt = os.path.join(tgt_dir, "APT_Orders_20261009120500.csv")
    ord_headers = ["ORDER_ID", "CUSTOMER_ID", "ORDER_DATE", "ORDER_STATUS", "NET_TOTAL"]
    with open(ord_src, "w", encoding="utf-8", newline="") as fs, \
         open(ord_tgt, "w", encoding="utf-8", newline="") as ft:
        ws = csv.writer(fs)
        wt = csv.writer(ft)
        ws.writerow(ord_headers)
        wt.writerow(ord_headers)
        for i in range(1, n + 1):
            oid = f"ORD-{20260000 + i}"
            cid = f"00{1000 + ((i % n) + 1)}"
            odate = (dt.date(2026, 8, 1) + dt.timedelta(days=i % 45)).isoformat()
            st = ("COMPLETED", "SHIPPED", "PROCESSING")[i % 3]
            amt = f"{Decimal(i * 37 + 19) / Decimal(10):.2f}"
            ws.writerow([oid, cid, odate, st, amt])
            wt.writerow([oid, cid, odate, st, amt])

    expected_feeds["Orders"] = {
        "status": "PASS",
        "keys": ["ORDER_ID"],
        "source_rows": n,
        "target_rows": n,
        "value_mismatch": 0,
        "total_discrepancies": 0,
        "expected_diagnostics": {},
    }
    manifest_jobs.append({
        "name": "Orders",
        "src": os.path.relpath(ord_src, base_dir),
        "tgt": os.path.relpath(ord_tgt, base_dir),
        "keys": ["ORDER_ID"],
    })

    # ------------------------------------------------------------------
    # 3. Invoices: Stable 1.18x CONSTANT_MULTIPLIER on GROSS_AMOUNT
    # ------------------------------------------------------------------
    inv_src = os.path.join(src_dir, "Invoices_20261009120000.csv")
    inv_tgt = os.path.join(tgt_dir, "APT_Invoices_20261009120500.csv")
    inv_headers = ["INVOICE_ID", "ORDER_ID", "CURRENCY", "GROSS_AMOUNT"]
    inv_mismatches = 0
    with open(inv_src, "w", encoding="utf-8", newline="") as fs, \
         open(inv_tgt, "w", encoding="utf-8", newline="") as ft:
        ws = csv.writer(fs)
        wt = csv.writer(ft)
        ws.writerow(inv_headers)
        wt.writerow(inv_headers)
        for i in range(1, n + 1):
            iid = f"INV-{50000 + i}"
            oid = f"ORD-{20260000 + i}"
            curr = "EUR"
            base_amt = Decimal(100 + i * 15)
            if i % 2 == 0:
                tgt_amt = (base_amt * Decimal("1.18")).quantize(Decimal("0.01"))
                inv_mismatches += 1
            else:
                tgt_amt = base_amt.quantize(Decimal("0.01"))
            ws.writerow([iid, oid, curr, f"{base_amt:.2f}"])
            wt.writerow([iid, oid, curr, f"{tgt_amt:.2f}"])

    expected_feeds["Invoices"] = {
        "status": "FAIL",
        "keys": ["INVOICE_ID"],
        "source_rows": n,
        "target_rows": n,
        "value_mismatch": inv_mismatches,
        "expected_diagnostics": {"GROSS_AMOUNT": "CONSTANT_MULTIPLIER"},
    }
    manifest_jobs.append({
        "name": "Invoices",
        "src": os.path.relpath(inv_src, base_dir),
        "tgt": os.path.relpath(inv_tgt, base_dir),
        "keys": ["INVOICE_ID"],
    })

    # ------------------------------------------------------------------
    # 4. Inventory: Fixed numeric CONSTANT_OFFSET (+25 on ON_HAND_QTY)
    # ------------------------------------------------------------------
    invt_src = os.path.join(src_dir, "Inventory_20261009120000.psv")
    invt_tgt = os.path.join(tgt_dir, "APT_Inventory_20261009120500.psv")
    invt_headers = ["WAREHOUSE_ID", "SKU_CODE", "BIN_CODE", "ON_HAND_QTY"]
    invt_mismatches = 0
    with open(invt_src, "w", encoding="utf-8", newline="") as fs, \
         open(invt_tgt, "w", encoding="utf-8", newline="") as ft:
        ws = csv.writer(fs, delimiter="|")
        wt = csv.writer(ft, delimiter="|")
        ws.writerow(invt_headers)
        wt.writerow(invt_headers)
        for i in range(1, n + 1):
            wh = f"WH-{(i % 4) + 1:02d}"
            sku = f"SKU-{10000 + i}"
            bin_c = f"B{(i % 12) + 1:02d}"
            qty_s = 50 + (i * 7)
            if i % 3 != 0:
                qty_t = qty_s + 25
                invt_mismatches += 1
            else:
                qty_t = qty_s
            ws.writerow([wh, sku, bin_c, str(qty_s)])
            wt.writerow([wh, sku, bin_c, str(qty_t)])

    expected_feeds["Inventory"] = {
        "status": "FAIL",
        "keys": ["WAREHOUSE_ID", "SKU_CODE"],
        "source_rows": n,
        "target_rows": n,
        "value_mismatch": invt_mismatches,
        "expected_diagnostics": {"ON_HAND_QTY": "CONSTANT_OFFSET"},
    }
    manifest_jobs.append({
        "name": "Inventory",
        "src": os.path.relpath(invt_src, base_dir),
        "tgt": os.path.relpath(invt_tgt, base_dir),
        "keys": ["WAREHOUSE_ID", "SKU_CODE"],
    })

    # ------------------------------------------------------------------
    # 5. GL_Entries: PRECISION_ROUNDING (4 decimals rounded to 2 decimals)
    # ------------------------------------------------------------------
    gl_src = os.path.join(src_dir, "GL_Entries_20261009120000.csv")
    gl_tgt = os.path.join(tgt_dir, "APT_GL_Entries_20261009120500.csv")
    gl_headers = ["JOURNAL_ID", "LINE_NUM", "ACCOUNT_CODE", "POSTED_AMOUNT"]
    gl_mismatches = 0
    with open(gl_src, "w", encoding="utf-8", newline="") as fs, \
         open(gl_tgt, "w", encoding="utf-8", newline="") as ft:
        ws = csv.writer(fs)
        wt = csv.writer(ft)
        ws.writerow(gl_headers)
        wt.writerow(gl_headers)
        for i in range(1, n + 1):
            jid = f"JRN-{9000 + (i // 3)}"
            line_no = str((i % 3) + 1)
            acct = f"40{(i % 9) + 1}0"
            frac = Decimal((i % 8) + 1) / Decimal("10000") + Decimal((i % 9) + 1) / Decimal("1000")
            amt_s = (Decimal(1000 + i * 11) + frac).quantize(Decimal("0.0001"))
            amt_t = amt_s.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if amt_s != amt_t:
                gl_mismatches += 1
            ws.writerow([jid, line_no, acct, f"{amt_s:.4f}"])
            wt.writerow([jid, line_no, acct, f"{amt_t:.2f}"])

    expected_feeds["GL_Entries"] = {
        "status": "FAIL",
        "keys": ["JOURNAL_ID", "LINE_NUM"],
        "source_rows": n,
        "target_rows": n,
        "value_mismatch": gl_mismatches,
        "expected_diagnostics": {"POSTED_AMOUNT": "PRECISION_ROUNDING"},
    }
    manifest_jobs.append({
        "name": "GL_Entries",
        "src": os.path.relpath(gl_src, base_dir),
        "tgt": os.path.relpath(gl_tgt, base_dir),
        "keys": ["JOURNAL_ID", "LINE_NUM"],
    })

    # ------------------------------------------------------------------
    # 6. Shipments: One-day date CONSTANT_OFFSET (+1 day on SHIP_DATE)
    # ------------------------------------------------------------------
    ship_src = os.path.join(src_dir, "Shipments_20261009120000.csv")
    ship_tgt = os.path.join(tgt_dir, "APT_Shipments_20261009120500.csv")
    ship_headers = ["SHIPMENT_ID", "ORDER_ID", "CARRIER", "SHIP_DATE", "WEIGHT_KG"]
    ship_mismatches = 0
    with open(ship_src, "w", encoding="utf-8", newline="") as fs, \
         open(ship_tgt, "w", encoding="utf-8", newline="") as ft:
        ws = csv.writer(fs)
        wt = csv.writer(ft)
        ws.writerow(ship_headers)
        wt.writerow(ship_headers)
        for i in range(1, n + 1):
            sid = f"SHP-{70000 + i}"
            oid = f"ORD-{20260000 + i}"
            carrier = ("DHL", "FEDEX", "UPS")[i % 3]
            d_src = dt.date(2026, 9, 1) + dt.timedelta(days=i % 25)
            if i % 2 == 1:
                d_tgt = d_src + dt.timedelta(days=1)
                ship_mismatches += 1
            else:
                d_tgt = d_src
            wt_kg = f"{1.5 + (i % 20) * 0.75:.2f}"
            ws.writerow([sid, oid, carrier, d_src.isoformat(), wt_kg])
            wt.writerow([sid, oid, carrier, d_tgt.isoformat(), wt_kg])

    expected_feeds["Shipments"] = {
        "status": "FAIL",
        "keys": ["SHIPMENT_ID"],
        "source_rows": n,
        "target_rows": n,
        "value_mismatch": ship_mismatches,
        "expected_diagnostics": {"SHIP_DATE": "CONSTANT_OFFSET"},
    }
    manifest_jobs.append({
        "name": "Shipments",
        "src": os.path.relpath(ship_src, base_dir),
        "tgt": os.path.relpath(ship_tgt, base_dir),
        "keys": ["SHIPMENT_ID"],
        "normalize_dates": True,
    })

    # ------------------------------------------------------------------
    # 7. Products: NULL_DEFAULT_COERCION (NULL -> 'STANDARD') + WHITESPACE_OR_CASE_DRIFT
    # ------------------------------------------------------------------
    prod_src = os.path.join(src_dir, "Products_20261009120000.csv")
    prod_tgt = os.path.join(tgt_dir, "APT_Products_20261009120500.csv")
    prod_headers = ["PRODUCT_ID", "CATEGORY_NAME", "DISCOUNT_TIER", "UNIT_PRICE"]
    null_coerced = 0
    ws_drift = 0
    prod_mismatches = 0
    with open(prod_src, "w", encoding="utf-8", newline="") as fs, \
         open(prod_tgt, "w", encoding="utf-8", newline="") as ft:
        ws = csv.writer(fs)
        wt = csv.writer(ft)
        ws.writerow(prod_headers)
        wt.writerow(prod_headers)
        for i in range(1, n + 1):
            pid = f"PRD-{3000 + i}"
            price = f"{19.99 + (i % 30) * 5:.2f}"
            row_diff = False

            if i % 3 == 0:
                tier_s = ""  # Canonical NULL in Source
                tier_t = "STANDARD"  # Coerced default in Target
                null_coerced += 1
                row_diff = True
            else:
                tier_s = tier_t = "PREFERRED"

            if i % 4 == 1:
                # Internal repeated whitespace differs even after outer trim!
                cat_s = "ENTERPRISE   HARDWARE"
                cat_t = "Enterprise Hardware"
                ws_drift += 1
                row_diff = True
            else:
                cat_s = cat_t = "CLOUD SERVICES"

            if row_diff:
                prod_mismatches += 1
            ws.writerow([pid, cat_s, tier_s, price])
            wt.writerow([pid, cat_t, tier_t, price])

    expected_feeds["Products"] = {
        "status": "FAIL",
        "keys": ["PRODUCT_ID"],
        "source_rows": n,
        "target_rows": n,
        "value_mismatch": prod_mismatches,
        "expected_diagnostics": {
            "DISCOUNT_TIER": "NULL_DEFAULT_COERCION",
            "CATEGORY_NAME": "WHITESPACE_OR_CASE_DRIFT",
        },
    }
    manifest_jobs.append({
        "name": "Products",
        "src": os.path.relpath(prod_src, base_dir),
        "tgt": os.path.relpath(prod_tgt, base_dir),
        "keys": ["PRODUCT_ID"],
    })

    # ------------------------------------------------------------------
    # 8. Tax_Rates: Duplicate primary keys + orphan source/target records
    # ------------------------------------------------------------------
    tax_src = os.path.join(src_dir, "Tax_Rates_20261009120000.csv")
    tax_tgt = os.path.join(tgt_dir, "APT_Tax_Rates_20261009120500.csv")
    tax_headers = ["TAX_CODE", "JURISDICTION", "RATE_PCT", "ACTIVE_FLAG"]
    base_tax_rows = max(25, n // 3)
    with open(tax_src, "w", encoding="utf-8", newline="") as fs, \
         open(tax_tgt, "w", encoding="utf-8", newline="") as ft:
        ws = csv.writer(fs)
        wt = csv.writer(ft)
        ws.writerow(tax_headers)
        wt.writerow(tax_headers)
        for i in range(1, base_tax_rows + 1):
            tcode = f"TX-{100 + i}"
            jur = f"REGION_{i:02d}"
            rate = f"{5.0 + (i % 15) * 0.5:.2f}"
            ws.writerow([tcode, jur, rate, "Y"])
            wt.writerow([tcode, jur, rate, "true"])

        # Add 2 duplicate-key rows in Source and 1 duplicate-key row in Target
        ws.writerow(["TX-101", "REGION_01", "5.50", "Y"])
        ws.writerow(["TX-102", "REGION_02", "6.00", "Y"])
        wt.writerow(["TX-101", "REGION_01", "5.50", "true"])

        # Add 2 Source-only rows and 1 Target-only row
        ws.writerow(["TX-998", "LEGACY_ZONE_A", "4.25", "Y"])
        ws.writerow(["TX-999", "LEGACY_ZONE_B", "3.75", "N"])
        wt.writerow(["TX-888", "NEW_DIGITAL_TAX", "7.00", "true"])

    expected_feeds["Tax_Rates"] = {
        "status": "FAIL",
        "keys": ["TAX_CODE"],
        "source_rows": base_tax_rows + 4,
        "target_rows": base_tax_rows + 2,
        "duplicates_src": 2,
        "duplicates_tgt": 1,
        "only_in_src": 2,
        "only_in_tgt": 1,
        "expected_diagnostics": {},
    }
    manifest_jobs.append({
        "name": "Tax_Rates",
        "src": os.path.relpath(tax_src, base_dir),
        "tgt": os.path.relpath(tax_tgt, base_dir),
        "keys": ["TAX_CODE"],
        "normalize_booleans": True,
        "dup_mode": "first",
    })

    # ------------------------------------------------------------------
    # Unpaired orphan file in Source directory (exercises batch orphan detection)
    # ------------------------------------------------------------------
    orphan_src_path = os.path.join(src_dir, "Legacy_Archive_Audit_2025.csv")
    with open(orphan_src_path, "w", encoding="utf-8", newline="") as fo:
        wo = csv.writer(fo)
        wo.writerow(["AUDIT_ID", "NOTE"])
        for i in range(1, 11):
            wo.writerow([f"AUD-{i:03d}", f"Historical archive record {rng.randint(1000, 9999)}"])

    manifest_yaml_path = os.path.join(base_dir, "demo_manifest.yaml")
    manifest_json_path = os.path.join(base_dir, "demo_manifest.json")
    expected_json_path = os.path.join(base_dir, "expected_results.json")

    manifest_payload = {"jobs": manifest_jobs}
    with open(manifest_yaml_path, "w", encoding="utf-8") as fy:
        yaml.safe_dump(manifest_payload, fy, sort_keys=False)
    with open(manifest_json_path, "w", encoding="utf-8") as fj:
        json.dump(manifest_payload, fj, indent=2)

    expected_payload = {
        "seed": seed,
        "rows_per_feed": n,
        "source_dir": src_dir,
        "target_dir": tgt_dir,
        "manifest_yaml": manifest_yaml_path,
        "manifest_json": manifest_json_path,
        "paired_feed_count": 8,
        "unpaired_source_files": [orphan_src_path],
        "unpaired_target_files": [],
        "feeds": expected_feeds,
    }
    with open(expected_json_path, "w", encoding="utf-8") as fe:
        json.dump(expected_payload, fe, indent=2)

    return expected_payload
