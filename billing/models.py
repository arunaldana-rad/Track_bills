from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from accounts.models import Employee
from fleet.models import Vehicle
from vendors.models import Vendor


class BillType(models.TextChoices):
    VEHICLE = "VEHICLE", "Vehicle"
    EMPLOYEE = "EMPLOYEE", "Employee"
    OFFICE = "OFFICE", "Office"
    SALARY = "SALARY", "Salary"
    ADVANCE_SALARY = "ADVANCE_SALARY", "Advance Salary"
    OTHER = "OTHER", "Other"


def default_vat_rate() -> Decimal:
    return Decimal("15.00")


class ImportBatch(models.Model):
    uploaded_file_name = models.CharField(max_length=255)
    imported_at = models.DateTimeField(auto_now_add=True)
    imported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )

    def __str__(self):
        return f"{self.uploaded_file_name} ({self.imported_at:%Y-%m-%d %H:%M})"


class Bill(models.Model):
    # Header
    bill_no = models.CharField(max_length=100, blank=True, db_index=True)
    bill_date = models.DateField(default=timezone.localdate, db_index=True)

    # Vendor (FK) + raw vendor name (for imports when vendor not in master)
    vendor = models.ForeignKey(
        Vendor,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bills",
    )
    vendor_name_raw = models.CharField(max_length=255, blank=True, db_index=True)

    # Purchaser (FK) + raw purchaser name (for imports when employee not in master)
    purchaser_employee = models.ForeignKey(
        Employee,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="purchased_bills",
    )
    purchaser_name_raw = models.CharField(max_length=150, blank=True, db_index=True)

    # Details raw text from Excel ("RAD 554", "Office Use", "Salary", "medical", etc.)
    details_raw = models.CharField(max_length=255, blank=True, db_index=True)

    bill_type = models.CharField(max_length=30, choices=BillType.choices, db_index=True)
    notes = models.TextField(blank=True)

    # Link to import batch (optional)
    import_batch = models.ForeignKey(
        ImportBatch, null=True, blank=True, on_delete=models.SET_NULL, related_name="bills"
    )

    # Bill-level VAT config (rate + global enable/disable)
    # Actual VAT is calculated PER LINE and summed.
    vat_applicable = models.BooleanField(default=True, db_index=True)
    vat_rate = models.DecimalField(max_digits=6, decimal_places=2, default=default_vat_rate)

    # Discount (bill-level)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))

    # Audit
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bills_created",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bills_updated",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-bill_date", "-id"]

    def __str__(self) -> str:
        if self.bill_no:
            return f"{self.bill_no} ({self.bill_date})"
        return f"Bill #{self.id} ({self.bill_date})"

    def clean(self):
        # Salary categories are VAT exempt at bill level (and therefore for all lines)
        if self.bill_type in (BillType.SALARY, BillType.ADVANCE_SALARY) and self.vat_applicable:
            raise ValidationError("VAT must be disabled for Salary and Advance Salary bills.")

        if self.discount_amount is not None and self.discount_amount < 0:
            raise ValidationError("Discount cannot be negative.")

        if self.vat_rate is not None and self.vat_rate < 0:
            raise ValidationError("VAT rate cannot be negative.")

    @property
    def amount_without_vat(self) -> Decimal:
        total = Decimal("0.00")
        for line in self.lines.all():
            total += line.line_amount
        return total.quantize(Decimal("0.01"))

    @property
    def vat_amount(self) -> Decimal:
        total = Decimal("0.00")
        for line in self.lines.all():
            total += line.vat_amount
        return total.quantize(Decimal("0.01"))

    @property
    def total_amount(self) -> Decimal:
        total = self.amount_without_vat + self.vat_amount - (self.discount_amount or Decimal("0.00"))
        return total.quantize(Decimal("0.01"))


class BillLine(models.Model):
    bill = models.ForeignKey(Bill, on_delete=models.CASCADE, related_name="lines")

    item_details = models.CharField(max_length=255, db_index=True)
    qty = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("1.00"))
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))

    # VAT applicable per line
    vat_applicable = models.BooleanField(default=True, db_index=True)

    # Allocation (choose ONE)
    vehicle = models.ForeignKey(
        Vehicle,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bill_lines",
    )
    employee = models.ForeignKey(
        Employee,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bill_lines",
    )

    line_remarks = models.CharField(max_length=255, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["vehicle"]),
            models.Index(fields=["employee"]),
        ]

    def __str__(self) -> str:
        return self.item_details

    def clean(self):
        if self.vehicle_id and self.employee_id:
            raise ValidationError("A line can be allocated to either a Vehicle OR an Employee, not both.")

        if self.qty is not None and self.qty < 0:
            raise ValidationError("Quantity cannot be negative.")

        if self.unit_price is not None and self.unit_price < 0:
            raise ValidationError("Unit price cannot be negative.")

    @property
    def line_amount(self) -> Decimal:
        return (self.qty * self.unit_price).quantize(Decimal("0.01"))

    @property
    def vat_amount(self) -> Decimal:
        if not self.bill.vat_applicable:
            return Decimal("0.00")
        if not self.vat_applicable:
            return Decimal("0.00")

        rate = self.bill.vat_rate or Decimal("0.00")
        return (self.line_amount * (rate / Decimal("100"))).quantize(Decimal("0.01"))


class BillAttachment(models.Model):
    bill = models.ForeignKey(Bill, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(upload_to="bill_attachments/%Y/%m/")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Attachment #{self.id} for Bill #{self.bill_id}"