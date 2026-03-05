from django import forms

class BillImportForm(forms.Form):
    file = forms.FileField(help_text="Upload Excel (.xlsx) or CSV file using the standard template.")
    skip_duplicates = forms.BooleanField(
        required=False,
        initial=True,
        help_text="If checked: rows already imported (same Bill No + Date + Company) will be skipped."
    )