# billing/reporting/headers.py
# Exact headers + exact order as your provided Excel template.

BILL_EXPORT_HEADERS = [
    ("sl_no", "SL No."),
    ("bill_no", "Bill No."),
    ("details", "Details"),
    ("date", "Date"),
    ("company", "Company"),
    ("item_details", "Item Details"),
    ("amount_with_vat", "Amount With VAT"),
    ("amount_without_vat", "Amount Without VAT"),
    ("vat_no", "VAT NO."),
    ("purchaser", "Purchaser"),
    ("remarks", "Remarks"),
]