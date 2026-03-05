from decimal import Decimal

import pandas as pd
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import Employee
from accounts.permissions import is_dataentry
from fleet.models import Vehicle
from .forms import BillForm, BillLineFormSet
from .forms_import import BillImportForm
from .models import Bill, BillAttachment, BillLine

from billing.importing.import_bills import import_bills_dataframe
from billing.reporting.exporters import build_export_rows, export_bills_to_pdf, export_bills_to_xlsx

try:
    from dateutil.relativedelta import relativedelta
except Exception:  # pragma: no cover
    relativedelta = None

from accounts.permissions import is_dataentry, is_admin, is_viewer

@login_required
def dashboard(request):
    # Role label for display
    if is_admin(request.user):
        role_label = "Admin"
    elif is_dataentry(request.user):
        role_label = "Data Entry"
    elif is_viewer(request.user):
        role_label = "Viewer"
    else:
        role_label = "User"

    return render(
        request,
        "billing/dashboard.html",
        {
            "can_edit": is_dataentry(request.user),
            "role_label": role_label,
        },
    )


def _can_edit(user) -> bool:
    return is_dataentry(user)


def _filtered_bills_qs(request):
    qs = Bill.objects.all().select_related("vendor", "purchaser_employee")

    door = (request.GET.get("door") or "").strip()
    keyword = (request.GET.get("q") or "").strip()
    bill_no = (request.GET.get("bill_no") or "").strip()
    vendor = (request.GET.get("vendor") or "").strip()
    purchaser = (request.GET.get("purchaser") or "").strip()
    bill_type = (request.GET.get("bill_type") or "").strip()
    vat = (request.GET.get("vat") or "").strip()
    date_from = (request.GET.get("from") or "").strip()
    date_to = (request.GET.get("to") or "").strip()

    # Door filter: allocations OR fallback in text fields
    if door:
        qs = qs.filter(
            Q(lines__vehicle__door_number__icontains=door)
            | Q(lines__item_details__icontains=door)
            | Q(lines__line_remarks__icontains=door)
            | Q(notes__icontains=door)
        )

    if bill_no:
        qs = qs.filter(bill_no__icontains=bill_no)

    if vendor:
        qs = qs.filter(vendor__name__icontains=vendor)

    if purchaser:
        qs = qs.filter(purchaser_employee__name__icontains=purchaser)

    if bill_type:
        qs = qs.filter(bill_type=bill_type)

    if vat == "yes":
        qs = qs.filter(vat_applicable=True)
    elif vat == "no":
        qs = qs.filter(vat_applicable=False)

    if date_from:
        qs = qs.filter(bill_date__gte=date_from)
    if date_to:
        qs = qs.filter(bill_date__lte=date_to)

    if keyword:
        qs = qs.filter(
            Q(notes__icontains=keyword)
            | Q(lines__item_details__icontains=keyword)
            | Q(lines__line_remarks__icontains=keyword)
            | Q(vendor__name__icontains=keyword)
            | Q(purchaser_employee__name__icontains=keyword)
        )

    return qs.distinct().order_by("-bill_date", "-id")


def _filters_dict(request):
    return {
        "door": (request.GET.get("door") or "").strip(),
        "q": (request.GET.get("q") or "").strip(),
        "bill_no": (request.GET.get("bill_no") or "").strip(),
        "vendor": (request.GET.get("vendor") or "").strip(),
        "purchaser": (request.GET.get("purchaser") or "").strip(),
        "bill_type": (request.GET.get("bill_type") or "").strip(),
        "vat": (request.GET.get("vat") or "").strip(),
        "from": (request.GET.get("from") or "").strip(),
        "to": (request.GET.get("to") or "").strip(),
    }


def _line_spend_total_sar(line: BillLine) -> Decimal:
    bill = line.bill

    gross = line.line_amount
    if bill.vat_applicable and line.vat_applicable:
        gross += line.vat_amount

    discount = bill.discount_amount or Decimal("0.00")
    if discount <= 0:
        return gross.quantize(Decimal("0.01"))

    bill_base = bill.amount_without_vat
    if bill_base <= 0:
        return gross.quantize(Decimal("0.01"))

    share = (line.line_amount / bill_base)
    discount_share = (discount * share).quantize(Decimal("0.01"))
    return (gross - discount_share).quantize(Decimal("0.01"))


def _ranges():
    today = timezone.localdate()
    items = [
        ("30 days", today - timezone.timedelta(days=30)),
        ("90 days", today - timezone.timedelta(days=90)),
        ("180 days", today - timezone.timedelta(days=180)),
    ]
    if relativedelta:
        items.extend(
            [
                ("1 year", today - relativedelta(years=1)),
                ("3 years", today - relativedelta(years=3)),
                ("5 years", today - relativedelta(years=5)),
                ("10 years", today - relativedelta(years=10)),
                ("15 years", today - relativedelta(years=15)),
                ("20 years", today - relativedelta(years=20)),
            ]
        )
    else:
        items.extend(
            [
                ("1 year", today - timezone.timedelta(days=365)),
                ("3 years", today - timezone.timedelta(days=365 * 3)),
                ("5 years", today - timezone.timedelta(days=365 * 5)),
                ("10 years", today - timezone.timedelta(days=365 * 10)),
                ("15 years", today - timezone.timedelta(days=365 * 15)),
                ("20 years", today - timezone.timedelta(days=365 * 20)),
            ]
        )
    return items


@login_required
def bill_list(request):
    qs = _filtered_bills_qs(request)
    paginator = Paginator(qs, 10)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "billing/bill_list.html",
        {
            "page_obj": page_obj,
            "filters": _filters_dict(request),
            "can_edit": _can_edit(request.user),
        },
    )


@login_required
def bill_detail(request, pk: int):
    bill = get_object_or_404(
        Bill.objects.select_related("vendor", "purchaser_employee").prefetch_related(
            "lines__vehicle", "lines__employee", "attachments"
        ),
        pk=pk,
    )

    keyword = (request.GET.get("q") or "").strip()
    keyword_l = keyword.lower()

    matching_line_ids = set()
    if keyword:
        for line in bill.lines.all():
            hay = f"{line.item_details} {line.line_remarks}".lower()
            if keyword_l in hay:
                matching_line_ids.add(line.id)

    return render(
        request,
        "billing/bill_detail.html",
        {
            "bill": bill,
            "keyword": keyword,
            "matching_line_ids": matching_line_ids,
            "can_edit": _can_edit(request.user),
        },
    )


@login_required
def bill_create(request):
    if not _can_edit(request.user):
        return HttpResponseForbidden("You do not have permission to create bills.")

    if request.method == "POST":
        form = BillForm(request.POST)
        formset = BillLineFormSet(request.POST)

        if form.is_valid() and formset.is_valid():
            bill = form.save(commit=False)
            bill.created_by = request.user
            bill.updated_by = request.user
            bill.save()

            formset.instance = bill
            formset.save()

            for f in request.FILES.getlist("attachments"):
                BillAttachment.objects.create(bill=bill, file=f)

            messages.success(request, "Bill created successfully.")
            return redirect("bill_edit", pk=bill.pk)
    else:
        form = BillForm()
        formset = BillLineFormSet()

    return render(
        request,
        "billing/bill_form.html",
        {"form": form, "formset": formset, "mode": "create", "can_edit": True},
    )


@login_required
def bill_edit(request, pk: int):
    if not _can_edit(request.user):
        return HttpResponseForbidden("You do not have permission to edit bills.")

    bill = get_object_or_404(Bill, pk=pk)

    if request.method == "POST":
        form = BillForm(request.POST, instance=bill)
        formset = BillLineFormSet(request.POST, instance=bill)

        if form.is_valid() and formset.is_valid():
            bill = form.save(commit=False)
            bill.updated_by = request.user
            bill.save()
            formset.save()

            for f in request.FILES.getlist("attachments"):
                BillAttachment.objects.create(bill=bill, file=f)

            messages.success(request, "Bill updated successfully.")
            return redirect("bill_edit", pk=bill.pk)
    else:
        form = BillForm(instance=bill)
        formset = BillLineFormSet(instance=bill)

    bill = Bill.objects.prefetch_related("attachments").get(pk=bill.pk)

    return render(
        request,
        "billing/bill_form.html",
        {"form": form, "formset": formset, "bill": bill, "mode": "edit", "can_edit": True},
    )


@login_required
def bill_delete(request, pk: int):
    if not _can_edit(request.user):
        return HttpResponseForbidden("You do not have permission to delete bills.")

    bill = get_object_or_404(Bill, pk=pk)

    if request.method == "POST":
        bill.delete()
        messages.success(request, "Bill deleted successfully.")
        return redirect("bill_list")

    return render(request, "billing/bill_confirm_delete.html", {"bill": bill, "can_edit": True})


# ---------
# Summaries
# ---------

import re
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import render

from .models import BillLine

DOOR_REGEX = re.compile(r"(\d+)")

def _extract_door_from_text(text: str) -> str:
    """
    Extract first number from text.
    "RAD 0554" -> "554"
    """
    if not text:
        return ""
    m = DOOR_REGEX.search(text)
    if not m:
        return ""
    return str(int(m.group(1)))


def _line_belongs_to_door(line: BillLine, door: str) -> bool:
    """
    True if:
      1) FK allocation matches door exactly
      2) OR imported/raw text clearly contains a door number that equals this door
         (details_raw, item_details, remarks, notes).
    """
    if line.vehicle_id and (line.vehicle.door_number or "").strip() == door:
        return True

    # check raw/text fields (strict: extract numeric and compare)
    hay = " ".join(
        [
            (getattr(line.bill, "details_raw", "") or ""),
            (line.item_details or ""),
            (line.line_remarks or ""),
            (line.bill.notes or ""),
        ]
    )
    return _extract_door_from_text(hay) == door


@login_required
def vehicle_summary(request):
    door = (request.GET.get("door") or "").strip()

    rows = []
    has_lines = False

    if door:
        for label, start_date in _ranges():
            # Pull candidate lines (fast filter first)
            candidates = (
                BillLine.objects.select_related("bill", "vehicle")
                .filter(bill__bill_date__gte=start_date)
                .filter(
                    Q(vehicle__door_number__iexact=door)
                    | Q(bill__details_raw__icontains=door)
                    | Q(item_details__icontains=door)
                    | Q(line_remarks__icontains=door)
                    | Q(bill__notes__icontains=door)
                )
            )

            total = Decimal("0.00")
            cnt = 0
            for line in candidates:
                if _line_belongs_to_door(line, door):
                    cnt += 1
                    total += _line_spend_total_sar(line)

            if cnt > 0:
                has_lines = True

            rows.append(
                {
                    "label": label,
                    "start_date": start_date,
                    "total": total.quantize(Decimal("0.01")),
                    "lines_count": cnt,
                }
            )

    return render(
        request,
        "billing/vehicle_summary.html",
        {"door": door, "rows": rows, "has_lines": has_lines},
    )


@login_required
def employee_summary(request):
    employee_id = (request.GET.get("employee_id") or "").strip()

    employee = None
    if employee_id.isdigit():
        employee = Employee.objects.filter(id=int(employee_id)).first()

    employees = Employee.objects.filter(is_active=True).order_by("name")

    rows = []
    if employee:
        for label, start_date in _ranges():
            lines = BillLine.objects.select_related("bill").filter(employee=employee, bill__bill_date__gte=start_date)

            total = Decimal("0.00")
            for line in lines:
                total += _line_spend_total_sar(line)

            rows.append(
                {
                    "label": label,
                    "start_date": start_date,
                    "total": total.quantize(Decimal("0.01")),
                    "lines_count": lines.count(),
                }
            )

    return render(request, "billing/employee_summary.html", {"employee": employee, "employees": employees, "rows": rows})


# -------------
# Step 14 Export (COMPLETE REPLACEMENT)
# -------------
# Includes:
# - Excel export with DD-MM-YYYY date formatting
# - PDF export with:
#   * Company header + website
#   * Printed on: DD-MM-YYYY
#   * Page X of Y footer
#   * Filters shown (if any)
#   * Grouping by Vendor -> Month
#   * Auto-fit-ish column widths (bounded)
#   * Summary: overall + per vendor + per month (based on filtered rows)

from collections import defaultdict, OrderedDict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.utils import timezone
from django.utils.html import escape

from weasyprint import HTML, CSS


# -----------------------
# Helpers (shared)
# -----------------------

def _fmt_ddmmyyyy(value) -> str:
    """Accepts date/datetime or common date strings, returns DD-MM-YYYY."""
    if value in (None, ""):
        return ""

    if isinstance(value, datetime):
        return value.strftime("%d-%m-%Y")
    if isinstance(value, date):
        return value.strftime("%d-%m-%Y")

    s = str(value).strip()
    for fmt in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
    ):
        try:
            return datetime.strptime(s[:19], fmt).strftime("%d-%m-%Y")
        except Exception:
            pass
    return s


def _parse_date(value):
    """Return date object or None."""
    if value in (None, ""):
        return None

    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    s = str(value).strip()
    for fmt in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
    ):
        try:
            return datetime.strptime(s[:19], fmt).date()
        except Exception:
            pass
    return None


def _month_key(d: date) -> str:
    return d.strftime("%Y-%m")  # sortable key


def _month_label(ym: str) -> str:
    """Convert YYYY-MM -> Mon-YYYY."""
    try:
        dt = datetime.strptime(ym + "-01", "%Y-%m-%d")
        return dt.strftime("%b-%Y")
    except Exception:
        return ym


def _dec(value):
    try:
        if value in (None, ""):
            return None
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def _humanize_key(k: str) -> str:
    return str(k).replace("_", " ").strip().title()


def _build_filter_lines(filters: dict) -> list[str]:
    """Readable filter lines from request.GET (date-ish keys formatted DD-MM-YYYY)."""
    lines = []
    for k, v in (filters or {}).items():
        if v in (None, "", "all", "ALL"):
            continue

        key_l = str(k).lower()
        if any(tok in key_l for tok in ("date", "from", "to", "start", "end")):
            v2 = _fmt_ddmmyyyy(v)
        else:
            v2 = str(v)

        lines.append(f"{_humanize_key(k)}: {v2}")

    return lines


# -----------------------
# Excel Export
# -----------------------

@login_required
def export_bills_excel(request):
    qs = (
        _filtered_bills_qs(request)
        .select_related("vendor", "purchaser_employee")
        .prefetch_related("lines__vehicle", "lines__employee")
    )
    rows = build_export_rows(qs)

    # Ensure Excel export dates are DD-MM-YYYY strings
    for r in rows:
        if "date" in r:
            r["date"] = _fmt_ddmmyyyy(r.get("date"))
        if "bill_date" in r:
            r["bill_date"] = _fmt_ddmmyyyy(r.get("bill_date"))

    content = export_bills_to_xlsx(rows)
    filename = f"bills_export_{timezone.localdate()}.xlsx"

    resp = HttpResponse(
        content,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


# -----------------------
# Step 14 Export - PDF (Simple + Grouped)
# -----------------------

from collections import defaultdict, OrderedDict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.utils import timezone
from django.utils.html import escape

from weasyprint import HTML, CSS


# ---------- shared helpers ----------

def _fmt_ddmmyyyy(value) -> str:
    """Accepts date/datetime or common date strings, returns DD-MM-YYYY."""
    if value in (None, ""):
        return ""

    if isinstance(value, datetime):
        return value.strftime("%d-%m-%Y")
    if isinstance(value, date):
        return value.strftime("%d-%m-%Y")

    s = str(value).strip()
    for fmt in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
    ):
        try:
            return datetime.strptime(s[:19], fmt).strftime("%d-%m-%Y")
        except Exception:
            pass
    return s


def _parse_date(value):
    """Return date object or None."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    s = str(value).strip()
    for fmt in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
    ):
        try:
            return datetime.strptime(s[:19], fmt).date()
        except Exception:
            pass
    return None


def _dec(value):
    try:
        if value in (None, ""):
            return None
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def _humanize_key(k: str) -> str:
    return str(k).replace("_", " ").strip().title()


def _build_filter_lines(filters) -> list[str]:
    """Readable filter lines from request.GET (date-ish keys formatted DD-MM-YYYY)."""
    if not filters:
        return []
    lines = []
    for k, v in filters.items():
        if v in (None, "", "all", "ALL"):
            continue
        key_l = str(k).lower()
        if any(tok in key_l for tok in ("date", "from", "to", "start", "end")):
            v2 = _fmt_ddmmyyyy(v)
        else:
            v2 = str(v)
        lines.append(f"{_humanize_key(k)}: {v2}")
    return lines


def _month_key(d: date) -> str:
    return d.strftime("%Y-%m")  # sortable


def _month_label(ym: str) -> str:
    """Convert YYYY-MM -> Mon-YYYY."""
    try:
        dt = datetime.strptime(ym + "-01", "%Y-%m-%d")
        return dt.strftime("%b-%Y")  # Feb-2026
    except Exception:
        return ym


def _normalize_rows(rows: list[dict]) -> list[dict]:
    """
    Normalize build_export_rows output into a consistent structure.
    Your actual keys (confirmed): date, bill_no, company, item_details, amount_with_vat, amount_without_vat, vat_no, purchaser
    """
    def g(d, *keys, default=""):
        for kk in keys:
            if kk in d and d[kk] not in (None, ""):
                return d[kk]
        return default

    norm = []
    for r in rows:
        d_obj = _parse_date(g(r, "bill_date", "date", default=""))
        date_str = _fmt_ddmmyyyy(d_obj) if d_obj else _fmt_ddmmyyyy(g(r, "bill_date", "date", default=""))

        vendor = str(g(r, "company", "vendor", "vendor_name", default="")).strip() or "—"
        bill_no = str(g(r, "bill_no", "invoice_no", default="")).strip()
        purch = str(g(r, "purchaser", "purchaser_employee", "employee", default="")).strip()
        item = str(g(r, "item_details", "item", "details", default="")).strip()

        amount_with_vat = _dec(g(r, "amount_with_vat", "amount", "line_total", "total", default="")) or Decimal("0.00")
        amount_without_vat = _dec(g(r, "amount_without_vat", default=""))

        vat_no = str(g(r, "vat_no", default="")).strip()
        if vat_no:
            vat_cell = vat_no
        else:
            if amount_without_vat is not None:
                vat_cell = f"{(amount_with_vat - amount_without_vat):.2f}"
            else:
                vat_cell = str(g(r, "vat_amount", "vat", default="")).strip()

        norm.append(
            {
                "date_obj": d_obj,
                "date_str": date_str,
                "bill_no": bill_no,
                "vendor": vendor,
                "purch": purch,
                "item": item,
                "amount": amount_with_vat,
                "amount_str": f"{amount_with_vat:.2f}",
                "vat": vat_cell,
            }
        )
    return norm


def _compute_autofit_widths(norm: list[dict]) -> dict:
    """
    Returns column widths in % (bounded + normalized to 100).
    """
    caps = {"date": 12, "bill": 18, "vendor": 36, "purch": 26, "item": 60, "amount": 14, "vat": 18}
    maxlen = {"date": 4, "bill": 6, "vendor": 6, "purch": 9, "item": 11, "amount": 6, "vat": 3}

    for r in norm:
        maxlen["date"] = min(caps["date"], max(maxlen["date"], len(r["date_str"] or "")))
        maxlen["bill"] = min(caps["bill"], max(maxlen["bill"], len(r["bill_no"] or "")))
        maxlen["vendor"] = min(caps["vendor"], max(maxlen["vendor"], len(r["vendor"] or "")))
        maxlen["purch"] = min(caps["purch"], max(maxlen["purch"], len(r["purch"] or "")))
        maxlen["item"] = min(caps["item"], max(maxlen["item"], len(r["item"] or "")))
        maxlen["amount"] = min(caps["amount"], max(maxlen["amount"], len(r["amount_str"] or "")))
        maxlen["vat"] = min(caps["vat"], max(maxlen["vat"], len(r["vat"] or "")))

    mins = {"date": 7, "bill": 9, "vendor": 14, "purch": 12, "item": 30, "amount": 9, "vat": 9}
    maxs = {"date": 10, "bill": 14, "vendor": 22, "purch": 18, "item": 44, "amount": 12, "vat": 14}

    keys = ["date", "bill", "vendor", "purch", "item", "amount", "vat"]
    weights = {k: maxlen[k] for k in keys}
    total_w = sum(weights.values()) or 1

    raw = {k: (weights[k] / total_w) * 100 for k in keys}
    bounded = {k: min(max(raw[k], mins[k]), maxs[k]) for k in keys}

    # Normalize to exactly 100%
    fixed = ["amount", "vat"]
    flex = ["item", "vendor", "purch", "bill", "date"]

    fixed_sum = sum(bounded[k] for k in fixed)
    flex_sum = sum(bounded[k] for k in flex) or 1
    target_flex = 100 - fixed_sum

    for k in flex:
        bounded[k] = bounded[k] * (target_flex / flex_sum)
        bounded[k] = min(max(bounded[k], mins[k]), maxs[k])

    # final correction on item
    s2 = sum(bounded.values())
    bounded["item"] += (100 - s2)

    return bounded


def _render_header_html(title: str, printed_on: str, company_name: str, company_website: str, filters) -> str:
    filter_lines = _build_filter_lines(filters)
    filters_html = "<br>".join(escape(x) for x in filter_lines) if filter_lines else ""
    filters_block = f"<div class='filters'><b>Filters:</b><br>{filters_html}</div>" if filters_html else ""

    return f"""
        <div class="letterhead">
            <div class="company-name">{escape(company_name)}</div>
            <div class="company-web">{escape(company_website)}</div>
        </div>

        <div class="title-row">
            <div style="width:240px;"></div>
            <div class="report-title">{escape(title)}</div>
            <div class="printed-on">printed on : {escape(printed_on)}</div>
        </div>

        {filters_block}
    """


def _base_css(col_widths: dict) -> CSS:
    col_date = col_widths["date"]
    col_bill = col_widths["bill"]
    col_vendor = col_widths["vendor"]
    col_purch = col_widths["purch"]
    col_item = col_widths["item"]
    col_amount = col_widths["amount"]
    col_vat = col_widths["vat"]

    return CSS(string=f"""
        @page {{
            size: A4 landscape;
            margin: 12mm 10mm 14mm 10mm;
        }}

        body {{
            font-family: Arial, sans-serif;
            font-size: 10.5px;
            color: #111;
        }}

        .letterhead {{
            text-align: center;
            margin-bottom: 6px;
        }}
        .company-name {{
            font-size: 14px;
            font-weight: 700;
            letter-spacing: 0.2px;
        }}
        .company-web {{
            font-size: 10.5px;
            margin-top: 2px;
            color: #333;
        }}

        .title-row {{
            display: flex;
            justify-content: space-between;
            align-items: flex-end;
            margin-top: 8px;
            margin-bottom: 6px;
        }}
        .report-title {{
            flex: 1;
            text-align: center;
            font-size: 16px;
            font-weight: 800;
            letter-spacing: 0.8px;
        }}
        .printed-on {{
            width: 240px;
            text-align: right;
            font-size: 10.5px;
            color: #333;
            white-space: nowrap;
        }}

        .filters {{
            margin: 2px 0 10px 0;
            font-size: 10px;
            color: #333;
            line-height: 1.35;
        }}

        .summary {{
            margin: 0 0 10px 0;
            font-size: 10.5px;
            color: #111;
            display: flex;
            justify-content: space-between;
            gap: 10px;
            align-items: baseline;
        }}
        .muted {{ color: #666; }}

        .vendor-section {{
            margin-top: 10px;
        }}
        .vendor-header {{
            font-size: 12px;
            font-weight: 800;
            margin: 12px 0 6px 0;
        }}

        .month-header {{
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            margin: 8px 0 6px 0;
            font-size: 11px;
            font-weight: 700;
        }}
        .month-header .right {{
            font-weight: 600;
            color: #333;
            font-size: 10.5px;
        }}

        table {{
            width: 100%;
            border-collapse: collapse;
            table-layout: fixed;
        }}
        thead {{
            display: table-header-group;
        }}
        th, td {{
            border: 1px solid #999;
            padding: 6px 7px;
            vertical-align: top;
            overflow-wrap: anywhere;
        }}
        th {{
            background: #eee;
            font-weight: bold;
            text-align: left;
        }}
        .num {{ text-align: right; white-space: nowrap; }}
        tr {{ page-break-inside: avoid; }}

        .col-date   {{ width: {col_date:.2f}%; }}
        .col-billno {{ width: {col_bill:.2f}%; }}
        .col-vendor {{ width: {col_vendor:.2f}%; }}
        .col-purch  {{ width: {col_purch:.2f}%; }}
        .col-item   {{ width: {col_item:.2f}%; }}
        .col-amount {{ width: {col_amount:.2f}%; }}
        .col-vat    {{ width: {col_vat:.2f}%; }}

        @page {{
            @bottom-right {{
                content: "Page " counter(page) " of " counter(pages);
                font-size: 9px;
                color: #666;
            }}
        }}
    """)


def _render_table_html(rlist: list[dict]) -> str:
    if not rlist:
        return "<div class='muted'>No rows found.</div>"

    trs = []
    for r in rlist:
        trs.append(f"""
            <tr>
                <td class="col-date">{escape(r["date_str"])}</td>
                <td class="col-billno">{escape(r["bill_no"])}</td>
                <td class="col-vendor">{escape(r["vendor"])}</td>
                <td class="col-purch">{escape(r["purch"])}</td>
                <td class="col-item">{escape(r["item"])}</td>
                <td class="col-amount num">{escape(r["amount_str"])}</td>
                <td class="col-vat num">{escape(r["vat"])}</td>
            </tr>
        """)

    return f"""
        <table>
            <thead>
                <tr>
                    <th class="col-date">Date</th>
                    <th class="col-billno">Bill No</th>
                    <th class="col-vendor">Vendor</th>
                    <th class="col-purch">Purchaser</th>
                    <th class="col-item">Item Details</th>
                    <th class="col-amount num">Amount</th>
                    <th class="col-vat num">VAT</th>
                </tr>
            </thead>
            <tbody>
                {''.join(trs)}
            </tbody>
        </table>
    """


# ---------- PDF bytes: SIMPLE ----------

def export_bills_pdf_bytes_simple(
    rows,
    title="BILLS REPORT",
    filters=None,
    company_name="RIYADH AL-DANA TRADING & CONTRACTING CO.LTD",
    company_website="www.riyadhaldana.com",
) -> bytes:
    filters = filters or {}
    printed_on = datetime.now().strftime("%d-%m-%Y")

    norm = _normalize_rows(rows)
    col_widths = _compute_autofit_widths(norm)
    css = _base_css(col_widths)

    overall_count = len(norm)
    overall_total = sum((r["amount"] for r in norm), Decimal("0.00"))

    header_html = _render_header_html(title, printed_on, company_name, company_website, filters)

    html = f"""
    <!doctype html>
    <html>
    <head><meta charset="utf-8"></head>
    <body>
        {header_html}

        <div class="summary">
            <div><b>Overall Summary</b></div>
            <div>Bill Count: <b>{overall_count}</b> &nbsp; | &nbsp; Total Amount: <b>{overall_total:.2f}</b></div>
        </div>

        {_render_table_html(norm)}
    </body>
    </html>
    """

    return HTML(string=html).write_pdf(stylesheets=[css])


# ---------- PDF bytes: GROUPED (Vendor -> Month) ----------

def export_bills_pdf_bytes_grouped(
    rows,
    title="BILLS REPORT",
    filters=None,
    company_name="RIYADH AL-DANA TRADING & CONTRACTING CO.LTD",
    company_website="www.riyadhaldana.com",
) -> bytes:
    filters = filters or {}
    printed_on = datetime.now().strftime("%d-%m-%Y")

    norm = _normalize_rows(rows)
    col_widths = _compute_autofit_widths(norm)
    css = _base_css(col_widths)

    # Group by Vendor -> Month
    groups = defaultdict(lambda: defaultdict(list))
    for r in norm:
        ym = _month_key(r["date_obj"]) if r["date_obj"] else "0000-00"
        groups[r["vendor"]][ym].append(r)

    vendor_names = sorted(groups.keys(), key=lambda x: (x == "—", x.lower()))
    sorted_groups = OrderedDict()
    for v in vendor_names:
        months = sorted(groups[v].keys(), key=lambda ym: (ym == "0000-00", ym))
        sorted_groups[v] = OrderedDict((m, groups[v][m]) for m in months)

    # Summaries
    overall_count = len(norm)
    overall_total = sum((r["amount"] for r in norm), Decimal("0.00"))

    vendor_summ = {}
    month_summ = {}
    for v, months in sorted_groups.items():
        v_rows = [r for m in months.values() for r in m]
        vendor_summ[v] = {
            "count": len(v_rows),
            "total": sum((r["amount"] for r in v_rows), Decimal("0.00")),
        }
        for ym, rlist in months.items():
            month_summ[(v, ym)] = {
                "count": len(rlist),
                "total": sum((r["amount"] for r in rlist), Decimal("0.00")),
            }

    header_html = _render_header_html(title, printed_on, company_name, company_website, filters)

    sections_html = []
    for v, months in sorted_groups.items():
        v_count = vendor_summ[v]["count"]
        v_total = vendor_summ[v]["total"]

        block = [f"<div class='vendor-section'>"]
        block.append(
            f"<div class='vendor-header'>Vendor: {escape(v)} "
            f"<span class='muted'>(Bills: {v_count}, Total: {v_total:.2f})</span></div>"
        )

        for ym, rlist in months.items():
            label = "Unknown Month" if ym == "0000-00" else _month_label(ym)
            ms = month_summ[(v, ym)]
            block.append(
                f"<div class='month-header'>"
                f"<div>Month: {escape(label)}</div>"
                f"<div class='right'>Bills: {ms['count']} | Total: {ms['total']:.2f}</div>"
                f"</div>"
            )
            block.append(_render_table_html(rlist))

        block.append("</div>")
        sections_html.append("\n".join(block))

    html = f"""
    <!doctype html>
    <html>
    <head><meta charset="utf-8"></head>
    <body>
        {header_html}

        <div class="summary">
            <div><b>Overall Summary</b></div>
            <div>Bill Count: <b>{overall_count}</b> &nbsp; | &nbsp; Total Amount: <b>{overall_total:.2f}</b></div>
        </div>

        {''.join(sections_html) if sections_html else "<div class='muted'>No rows found.</div>"}
    </body>
    </html>
    """

    return HTML(string=html).write_pdf(stylesheets=[css])


# ---------- Views (3 endpoints) ----------

@login_required
def export_bills_pdf_grouped(request):
    qs = (
        _filtered_bills_qs(request)
        .select_related("vendor", "purchaser_employee")
        .prefetch_related("lines__vehicle", "lines__employee")
    )
    rows = build_export_rows(qs)

    pdf_bytes = export_bills_pdf_bytes_grouped(
        rows,
        title="BILLS REPORT",
        filters=request.GET,
        company_name="RIYADH AL-DANA TRADING & CONTRACTING CO.LTD",
        company_website="www.riyadhaldana.com",
    )

    filename = f"bills_export_grouped_{timezone.localdate()}.pdf"
    resp = HttpResponse(pdf_bytes, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


@login_required
def export_bills_pdf_simple(request):
    qs = (
        _filtered_bills_qs(request)
        .select_related("vendor", "purchaser_employee")
        .prefetch_related("lines__vehicle", "lines__employee")
    )
    rows = build_export_rows(qs)

    pdf_bytes = export_bills_pdf_bytes_simple(
        rows,
        title="BILLS REPORT",
        filters=request.GET,
        company_name="RIYADH AL-DANA TRADING & CONTRACTING CO.LTD",
        company_website="www.riyadhaldana.com",
    )

    filename = f"bills_export_simple_{timezone.localdate()}.pdf"
    resp = HttpResponse(pdf_bytes, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


@login_required
def export_bills_pdf(request):
    """
    Keep old route / name working:
    /bills/export/pdf/  -> grouped report by default
    """
    return export_bills_pdf_grouped(request)


# -------------
# Step 15 Import
# -------------

import os

import pandas as pd
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import render

# from .forms import BillImportForm
# from .utils import import_bills_dataframe  # wherever yours lives


@login_required
def import_bills(request):
    if not _can_edit(request.user):
        return HttpResponseForbidden("You do not have permission to import.")

    report = None

    def _normalize_report(r):
        """
        Make sure template/messages never crash.
        Always return a dict with standard keys.
        """
        base = {"inserted": 0, "skipped": 0, "failed": 0, "errors": []}

        if r is None:
            return base

        # If your importer returns a custom object, try to coerce it.
        if not isinstance(r, dict):
            # Try common patterns: dataclass-like, object attrs, etc.
            for k in base.keys():
                if hasattr(r, k):
                    base[k] = getattr(r, k)
            return base

        # Dict case
        base["inserted"] = int(r.get("inserted", 0) or 0)
        base["skipped"] = int(r.get("skipped", 0) or 0)
        base["failed"] = int(r.get("failed", 0) or 0)
        base["errors"] = r.get("errors", []) or []
        return base

    if request.method == "POST":
        form = BillImportForm(request.POST, request.FILES)

        if form.is_valid():
            f = form.cleaned_data["file"]
            skip_duplicates = form.cleaned_data.get("skip_duplicates", True)

            name = (getattr(f, "name", "") or "").lower()
            ext = os.path.splitext(name)[1]  # ".csv" / ".xlsx"

            # Validate extension early
            if ext not in [".csv", ".xlsx"]:
                messages.error(request, "Please upload a .xlsx or .csv file (old .xls is not supported).")
                return render(request, "billing/import_bills.html", {"form": form, "report": report})

            try:
                # Read file safely
                if ext == ".csv":
                    # keep_empty_na=False helps prevent 'nan' strings in some cases
                    df = pd.read_csv(f, dtype=str, keep_default_na=False)
                else:
                    # Force openpyxl so it never tries xlrd
                    df = pd.read_excel(f, engine="openpyxl", dtype=str, keep_default_na=False)

                # Optional: trim column names (helps messy Excel headers)
                df.columns = [str(c).strip() for c in df.columns]

                # Run importer
                raw_report = import_bills_dataframe(
                    df,
                    request.user,
                    uploaded_file_name=getattr(f, "name", "upload"),
                    skip_duplicates=skip_duplicates,
                )

                report = _normalize_report(raw_report)

                # Success message (safe even if skipped missing)
                messages.success(
                    request,
                    f"Import completed. Inserted: {report['inserted']}, "
                    f"Skipped: {report['skipped']}, Failed: {report['failed']}",
                )

                # If there are errors, show a warning too (optional)
                if report["failed"] and report["errors"]:
                    messages.warning(request, "Some rows failed. See the import report below for details.")

            except Exception as e:
                # Ensure report always exists so template doesn't break
                report = _normalize_report(None)
                messages.error(request, f"Import failed: {e}")

        else:
            messages.error(request, "Please fix the errors in the form and try again.")

    else:
        form = BillImportForm()

    return render(
        request,
        "billing/import_bills.html",
        {
            "form": form,
            "report": report,
        },
    )