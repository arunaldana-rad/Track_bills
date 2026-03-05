# billing/reporting/exporters.py
from io import BytesIO
from typing import List, Dict
from decimal import Decimal

from django.utils import timezone

from openpyxl import Workbook
from openpyxl.styles import Font, Alignment
from openpyxl.utils import get_column_letter

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet

from .headers import BILL_EXPORT_HEADERS


def _fmt_money(v) -> str:
    try:
        return f"{Decimal(v):.2f}"
    except Exception:
        return "0.00"


def _build_details_cell(bill) -> str:
    """
    Excel template 'Details' column:
    Can contain: door number(s), employee name(s), Office, Misc, etc.

    We derive from allocations:
    - vehicle lines -> door numbers
    - employee lines -> employee names
    - unassigned lines -> "Misc"
    - if bill_type is OFFICE and no clear allocation -> include "Office"
    - salary/advance -> include bill type name
    """
    doors = sorted({ln.vehicle.door_number for ln in bill.lines.all() if ln.vehicle})
    emps = sorted({ln.employee.name for ln in bill.lines.all() if ln.employee})
    has_misc = any((ln.vehicle_id is None and ln.employee_id is None) for ln in bill.lines.all())

    parts: List[str] = []
    parts += doors
    parts += emps

    # Bill-type hints
    bt = getattr(bill, "bill_type", "")
    if bt == "OFFICE":
        if "Office" not in parts:
            parts.append("Office")
    elif bt == "SALARY":
        parts.append("Salary")
    elif bt == "ADVANCE_SALARY":
        parts.append("Advance Salary")

    if has_misc:
        parts.append("Misc")

    # If still empty, make it Misc so it matches your sheet behavior
    if not parts:
        parts = ["Misc"]

    return ", ".join(parts)


def _build_item_details_cell(bill) -> str:
    """
    Excel template 'Item Details' column:
    Join all line item details (include line_remarks if present).
    """
    items = []
    for ln in bill.lines.all():
        s = ln.item_details or ""
        if ln.line_remarks:
            s += f" ({ln.line_remarks})"
        if s.strip():
            items.append(s.strip())
    return "; ".join(items)


def _vat_no_cell(bill) -> str:
    """
    Excel template 'VAT NO.' column:
    - If vendor has VAT number -> show it
    - Else -> "No VAT #"
    """
    if bill.vendor and getattr(bill.vendor, "vat_number", ""):
        return bill.vendor.vat_number
    return "No VAT #"


from typing import Dict, List

def build_export_rows(bills) -> List[Dict[str, str]]:
    """
    Build rows that match your Excel/PDF export keys.
    Assumes bills queryset is prefetched with:
      .prefetch_related("lines__vehicle", "lines__employee")
      and select_related("vendor", "purchaser_employee")
    """
    rows: List[Dict[str, str]] = []

    for idx, b in enumerate(bills, start=1):
        # ---- Vendor display (match bill_list.html logic) ----
        if getattr(b, "vendor", None):
            company_display = str(b.vendor)  # uses __str__ (usually best)
        elif getattr(b, "vendor_name_raw", None):
            company_display = b.vendor_name_raw or ""
        else:
            company_display = ""

        # ---- Purchaser display (match bill_list.html logic) ----
        if getattr(b, "purchaser_employee", None):
            purchaser_display = str(b.purchaser_employee)  # uses __str__
        elif getattr(b, "purchaser_name_raw", None):
            purchaser_display = b.purchaser_name_raw or ""
        else:
            purchaser_display = ""

        # ---- Date ----
        # Keep ISO here (safe for Excel + your PDF formats it to DD-MM-YYYY already)
        bill_date_str = b.bill_date.isoformat() if getattr(b, "bill_date", None) else ""

        rows.append(
            {
                "sl_no": str(idx),
                "bill_no": b.bill_no or "",
                "details": _build_details_cell(b),
                "date": bill_date_str,
                "company": company_display,  # <-- vendor shown correctly
                "item_details": _build_item_details_cell(b),
                "amount_with_vat": _fmt_money(b.total_amount),
                "amount_without_vat": _fmt_money(getattr(b, "amount_without_vat", None)),
                "vat_no": _vat_no_cell(b),
                "purchaser": purchaser_display,  # <-- purchaser shown correctly
                "remarks": (getattr(b, "notes", "") or ""),
            }
        )

    return rows


def export_bills_to_xlsx(rows: List[Dict[str, str]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Daily Petty Cash"  # matches your sheet name

    headers = [label for _, label in BILL_EXPORT_HEADERS]
    ws.append(headers)

    header_font = Font(bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", wrap_text=True)

    ws.freeze_panes = "A2"

    for r in rows:
        ws.append([r.get(key, "") for key, _ in BILL_EXPORT_HEADERS])

    # Auto width (simple)
    for col_idx, (key, _) in enumerate(BILL_EXPORT_HEADERS, start=1):
        max_len = 10
        for row_idx in range(1, ws.max_row + 1):
            v = ws.cell(row=row_idx, column=col_idx).value
            if v is None:
                continue
            max_len = max(max_len, min(len(str(v)), 60))
        ws.column_dimensions[get_column_letter(col_idx)].width = max_len + 2

        # Wrap long text columns
        if key in ("item_details", "remarks"):
            for row_idx in range(2, ws.max_row + 1):
                ws.cell(row=row_idx, column=col_idx).alignment = Alignment(
                    wrap_text=True, vertical="top"
                )

    bio = BytesIO()
    wb.save(bio)
    return bio.getvalue()


def export_bills_to_pdf(rows: List[Dict[str, str]], title: str = "Daily Petty Cash") -> bytes:
    bio = BytesIO()

    doc = SimpleDocTemplate(
        bio,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
    )

    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph(title, styles["Title"]))
    story.append(Paragraph(f"Generated: {timezone.localtime().strftime('%Y-%m-%d %H:%M')}", styles["Normal"]))
    story.append(Spacer(1, 6 * mm))

    headers = [label for _, label in BILL_EXPORT_HEADERS]
    data = [headers]
    for r in rows:
        data.append([r.get(key, "") for key, _ in BILL_EXPORT_HEADERS])

    table = Table(data, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.whitesmoke, colors.white]),
            ]
        )
    )

    story.append(table)
    doc.build(story)
    return bio.getvalue()