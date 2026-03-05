from django.contrib import admin
from .models import Bill, BillLine, BillAttachment


class BillLineInline(admin.TabularInline):
    model = BillLine
    extra = 1
    autocomplete_fields = ("vehicle", "employee")
    fields = (
        "item_details",
        "qty",
        "unit_price",
        "vat_applicable",   # ✅ NEW
        "vehicle",
        "employee",
        "line_remarks",
    )


class BillAttachmentInline(admin.TabularInline):
    model = BillAttachment
    extra = 0


@admin.register(Bill)
class BillAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "bill_date",
        "bill_no",
        "vendor",
        "purchaser_employee",
        "bill_type",
        "vat_applicable",
        "discount_amount",
        "total_amount",
    )
    list_filter = ("bill_type", "vat_applicable", "bill_date")
    search_fields = ("bill_no", "vendor__name", "purchaser_employee__name", "notes")
    date_hierarchy = "bill_date"
    inlines = [BillLineInline, BillAttachmentInline]

    fieldsets = (
        ("Bill Header", {"fields": ("bill_no", "bill_date", "vendor", "purchaser_employee", "bill_type")}),
        ("VAT & Discount", {"fields": ("vat_applicable", "vat_rate", "discount_amount")}),
        ("Notes", {"fields": ("notes",)}),
        ("Totals (Auto)", {"fields": ("amount_without_vat", "vat_amount", "total_amount")}),
        ("Audit", {"fields": ("created_by", "updated_by", "created_at", "updated_at")}),
    )

    readonly_fields = ("amount_without_vat", "vat_amount", "total_amount", "created_at", "updated_at")

    def save_model(self, request, obj, form, change):
        if not obj.pk:
            obj.created_by = request.user
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(BillLine)
class BillLineAdmin(admin.ModelAdmin):
    list_display = ("id", "bill", "item_details", "qty", "unit_price", "vat_applicable", "vehicle", "employee")
    search_fields = ("item_details", "bill__bill_no", "vehicle__door_number", "employee__name")
    list_filter = ("vat_applicable", "vehicle", "employee")


@admin.register(BillAttachment)
class BillAttachmentAdmin(admin.ModelAdmin):
    list_display = ("id", "bill", "file", "uploaded_at")