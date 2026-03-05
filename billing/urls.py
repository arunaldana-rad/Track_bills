from django.urls import path

from billing.views_autocomplete import EmployeeAutocomplete, VehicleAutocomplete
from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("bills/", views.bill_list, name="bill_list"),
    path("bills/add/", views.bill_create, name="bill_create"),
    path("bills/<int:pk>/edit/", views.bill_edit, name="bill_edit"),
    path("bills/<int:pk>/delete/", views.bill_delete, name="bill_delete"),
    path("bills/<int:pk>/", views.bill_detail, name="bill_detail"),
    path("summary/vehicle/", views.vehicle_summary, name="vehicle_summary"),
    path("summary/employee/", views.employee_summary, name="employee_summary"),
    path("bills/export/xlsx/", views.export_bills_excel, name="export_bills_excel"),
    path("bills/export/pdf/", views.export_bills_pdf, name="export_bills_pdf"),
    path("bills/export/pdf/simple/", views.export_bills_pdf_simple, name="export_bills_pdf_simple"),
    path("bills/export/pdf/grouped/", views.export_bills_pdf_grouped, name="export_bills_pdf_grouped"),
    path("bills/import/", views.import_bills, name="import_bills"),

    # ✅ DAL endpoints
    path("autocomplete/vehicle/", VehicleAutocomplete.as_view(), name="vehicle-autocomplete"),
    path("autocomplete/employee/", EmployeeAutocomplete.as_view(), name="employee-autocomplete"),
]