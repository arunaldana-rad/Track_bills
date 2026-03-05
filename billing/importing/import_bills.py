import re
from decimal import Decimal
from typing import Dict, List, Tuple, Optional
from datetime import date, datetime

import pandas as pd
from django.db import transaction
from django.db.models import Q

from accounts.models import Employee
from fleet.models import Vehicle
from vendors.models import Vendor
from billing.models import Bill, BillLine, BillType, ImportBatch


# Door numbers like 55..99999 (supports RAD 0554 / 554 / Door 554)
DOOR_REGEX = re.compile(r"\b(\d{2,5})\b")

MEDICAL_KEYWORDS = [
    "medical", "medicare", "clinic", "hospital", "health", "checkup", "check-up",
    "test", "lab", "xray", "x-ray", "scan", "blood", "urine", "fitness",
]

OFFICE_KEYWORDS = [
    "office", "stationery", "printing", "printer", "toner", "paper", "cartridge",
    "chair", "table", "desk", "cleaning", "pantry", "water", "tea", "coffee",
]

SALARY_KEYWORDS = ["salary", "payroll", "wage", "basic salary"]
ADVANCE_KEYWORDS = ["advance", "advance salary"]

VEHICLE_HINT_KEYWORDS = ["rad", "door", "vehicle", "car"]


def _clean_str(v) -> str:
    if pd.isna(v):
        return ""
    return str(v).strip()


def _norm(s: str) -> str:
    return (s or "").strip().lower()


def _contains_any(text: str, words: List[str]) -> bool:
    t = _norm(text)
    return any(w in t for w in words)


def _parse_decimal(v) -> Decimal:
    """
    Handles:
      - 1234
      - "1,234.50"
      - empty/null -> 0.00
    """
    try:
        if pd.isna(v) or v == "":
            return Decimal("0.00")
        s = str(v).strip().replace(",", "")
        return Decimal(s)
    except Exception:
        return Decimal("0.00")


def _parse_date(v) -> date:
    """
    Accepts:
      - Excel datetime/date
      - strings: "07/02/2026", "07-02-2026", "2026-02-07"
    Interprets day-first by default (DD-MM-YYYY).
    """
    if pd.isna(v) or v == "":
        raise ValueError("Date is empty")

    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v

    s = str(v).strip()

    # pandas parses lots of stuff; use dayfirst=True
    try:
        dt = pd.to_datetime(s, dayfirst=True, errors="raise")
        return dt.date()
    except Exception:
        pass

    # manual fallback
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            continue

    raise ValueError(f"Invalid date format: {s}")


def _extract_door_number(text: str) -> str:
    """
    Returns normalized door number as string (e.g. "0554" -> "554"), else "".
    """
    if not text:
        return ""
    m = DOOR_REGEX.search(text)
    if not m:
        return ""
    try:
        return str(int(m.group(1)))  # normalize leading zeros
    except Exception:
        return ""


def _extract_vehicle(details: str, item_details: str) -> Optional[Vehicle]:
    """
    Try to find a Vehicle by door number from Details first, then Item Details.
    """
    door = _extract_door_number(details) or _extract_door_number(item_details)
    if not door:
        return None

    # exact preferred
    v = Vehicle.objects.filter(door_number__iexact=door).first()
    if v:
        return v

    # fallback if DB has formatting like "RAD 554" (shouldn't, but safe)
    return Vehicle.objects.filter(door_number__icontains=door).first()


def _match_employee_option_a(text: str) -> Optional[Employee]:
    """
    Option A matching:
    1) exact name
    2) exact employee_code
    3) partial name contains OR employee_code contains (best-effort)
    """
    if not text:
        return None

    t = text.strip()
    if not t:
        return None

    emp = Employee.objects.filter(name__iexact=t).first()
    if emp:
        return emp

    emp = Employee.objects.filter(employee_code__iexact=t).first()
    if emp:
        return emp

    # partial match
    qs = Employee.objects.filter(Q(name__icontains=t) | Q(employee_code__icontains=t)).order_by("name")
    return qs.first()


def _smart_details_fallback(details: str, item_details: str) -> str:
    """
    If Details is empty, derive something meaningful from Item Details.
    """
    if details:
        return details

    it = (item_details or "").strip()
    it_l = it.lower()

    # If item details contains a door number hint
    door = _extract_door_number(it)
    if door and _contains_any(it, VEHICLE_HINT_KEYWORDS):
        # keep legacy-friendly display, but door extraction works regardless
        return f"RAD {door}"

    # Salary / Advance
    if _contains_any(it, ADVANCE_KEYWORDS):
        return "Advance Salary"
    if _contains_any(it, SALARY_KEYWORDS):
        return "Salary"

    # Medical
    if _contains_any(it, MEDICAL_KEYWORDS):
        return "medical"

    # Office
    if _contains_any(it, OFFICE_KEYWORDS):
        return "Office Use"

    # last fallback: short item_details
    return it[:80] if it else ""


def _detect_bill_type(details: str, item_details: str, vendor_raw: str, purchaser_raw: str) -> str:
    """
    Rule priority:
    1) Salary/Advance keywords anywhere -> SALARY/ADVANCE
    2) Office keywords -> OFFICE
    3) Vehicle if door found AND vendor not empty -> VEHICLE
    4) Medical -> EMPLOYEE only if purchaser matches an employee (Option A)
    5) Vendor empty -> OTHER
    6) Else fallback -> OTHER
    """
    d = details or ""
    it = item_details or ""
    vendor_empty = not (vendor_raw or "").strip()

    # Salary / Advance
    if _contains_any(d, ADVANCE_KEYWORDS) or _contains_any(it, ADVANCE_KEYWORDS):
        return BillType.ADVANCE_SALARY
    if _contains_any(d, SALARY_KEYWORDS) or _contains_any(it, SALARY_KEYWORDS):
        return BillType.SALARY

    # Office
    if _contains_any(d, OFFICE_KEYWORDS) or _contains_any(it, OFFICE_KEYWORDS):
        return BillType.OFFICE

    # Vehicle (door detected)
    if (_extract_door_number(d) or _extract_door_number(it)) and not vendor_empty:
        return BillType.VEHICLE

    # Medical -> employee only if purchaser matches an employee
    if _contains_any(d, MEDICAL_KEYWORDS) or _contains_any(it, MEDICAL_KEYWORDS):
        if _match_employee_option_a(purchaser_raw):
            return BillType.EMPLOYEE

    # Vendor empty => not vehicle
    if vendor_empty:
        return BillType.OTHER

    return BillType.OTHER


def _vat_from_amounts(amount_with_vat: Decimal, amount_without_vat: Decimal) -> bool:
    """
    If both fields are same -> treat as NO VAT.
    Otherwise VAT is enabled (unless Salary/Advance forces off later).
    """
    a = amount_with_vat.quantize(Decimal("0.01"))
    b = amount_without_vat.quantize(Decimal("0.01"))
    return a != b


def _dupe_exists(bill_no: str, bill_date: date, vendor_raw: str) -> bool:
    """
    Duplicate key rule (as per your template behavior):
    SAME: Bill No + Date + Company(raw)
    - vendor_raw is stored in Bill.vendor_name_raw (even if vendor FK exists)
    """
    return Bill.objects.filter(
        bill_no=bill_no,
        bill_date=bill_date,
        vendor_name_raw=vendor_raw,
    ).exists()


def import_bills_dataframe(
    df: pd.DataFrame,
    user,
    uploaded_file_name: str = "",
    skip_duplicates: bool = True,
) -> Dict:
    required_headers = {
        "SL No.",
        "Bill No.",
        "Details",
        "Date",
        "Company",
        "Item Details",
        "Amount With VAT",
        "Amount Without VAT",
        "VAT NO.",
        "Purchaser",
        "Remarks",
    }

    missing = required_headers - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(sorted(missing))}")

    inserted = 0
    skipped = 0
    failed = 0
    errors: List[Tuple[int, str]] = []

    # Create one ImportBatch per upload
    batch = ImportBatch.objects.create(
        uploaded_file_name=uploaded_file_name or "uploaded_file",
        imported_by=user,
    )

    for idx, row in df.iterrows():
        row_no = idx + 2  # header row is 1

        try:
            with transaction.atomic():
                bill_no = _clean_str(row["Bill No."])
                details_raw = _clean_str(row["Details"])
                vendor_raw = _clean_str(row["Company"])
                item_details = _clean_str(row["Item Details"])
                purchaser_raw = _clean_str(row["Purchaser"])
                remarks = _clean_str(row["Remarks"])

                bill_date = _parse_date(row["Date"])

                amount_without_vat = _parse_decimal(row["Amount Without VAT"])
                amount_with_vat = _parse_decimal(row["Amount With VAT"])

                # Details fallback if empty
                details_final = _smart_details_fallback(details_raw, item_details)

                # Duplicate prevention
                if skip_duplicates and bill_no and _dupe_exists(bill_no=bill_no, bill_date=bill_date, vendor_raw=vendor_raw):
                    skipped += 1
                    continue

                # Vendor FK (optional)
                vendor = None
                if vendor_raw:
                    vendor, _ = Vendor.objects.get_or_create(name=vendor_raw)

                # Purchaser employee match (Option A)
                purchaser_emp = _match_employee_option_a(purchaser_raw)

                # VAT derived from Amount With VAT vs Without VAT
                vat_applicable = _vat_from_amounts(amount_with_vat, amount_without_vat)

                # Bill type (smart)
                bill_type = _detect_bill_type(
                    details=details_final,
                    item_details=item_details,
                    vendor_raw=vendor_raw,
                    purchaser_raw=purchaser_raw,
                )

                # Salary/Advance force VAT off
                if bill_type in (BillType.SALARY, BillType.ADVANCE_SALARY):
                    vat_applicable = False

                notes_combined = (remarks or "").strip()

                bill = Bill.objects.create(
                    import_batch=batch,
                    bill_no=bill_no,
                    bill_date=bill_date,
                    vendor=vendor,
                    purchaser_employee=purchaser_emp,
                    bill_type=bill_type,
                    vat_applicable=vat_applicable,
                    discount_amount=Decimal("0.00"),
                    notes=notes_combined,
                    created_by=user,
                    updated_by=user,

                    # ✅ Always store raw
                    vendor_name_raw=vendor_raw,
                    purchaser_name_raw=purchaser_raw,
                    details_raw=details_final,
                )

                # Allocation rules:
                # - Vehicle if door found
                # - Employee only if bill_type == EMPLOYEE and purchaser matched
                vehicle = _extract_vehicle(details_final, item_details)

                employee_alloc = None
                if not vehicle and bill_type == BillType.EMPLOYEE and purchaser_emp:
                    employee_alloc = purchaser_emp

                BillLine.objects.create(
                    bill=bill,
                    item_details=item_details or details_final or "Imported item",
                    qty=Decimal("1.00"),
                    unit_price=amount_without_vat,
                    vat_applicable=vat_applicable,
                    vehicle=vehicle,
                    employee=employee_alloc,
                    line_remarks="",
                )

                inserted += 1

        except Exception as e:
            failed += 1
            errors.append((row_no, str(e)))

    return {
        "inserted": inserted,
        "skipped": skipped,
        "failed": failed,
        "errors": errors[:200],
        "batch_id": batch.id,
    }