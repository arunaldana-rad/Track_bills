from django import forms
from dal import autocomplete
from django.forms import inlineformset_factory

from .models import Bill, BillLine


class BillForm(forms.ModelForm):
    class Meta:
        model = Bill
        fields = [
            "bill_no",
            "bill_date",
            "vendor",
            "purchaser_employee",
            "bill_type",
            "vat_applicable",
            "vat_rate",
            "discount_amount",
            "notes",
        ]
        widgets = {
            "bill_date": forms.DateInput(attrs={"type": "date"}),
        }


class BillLineForm(forms.ModelForm):
    class Meta:
        model = BillLine
        fields = [
            "item_details",
            "qty",
            "unit_price",
            "vat_applicable",
            "vehicle",
            "employee",
            "line_remarks",
        ]
        widgets = {
            "vehicle": autocomplete.ModelSelect2(url="vehicle-autocomplete"),
            "employee": autocomplete.ModelSelect2(url="employee-autocomplete"),
        }


BillLineFormSet = inlineformset_factory(
    Bill,
    BillLine,
    form=BillLineForm,   # ✅ important: use DAL form here
    extra=5,
    can_delete=True,
)