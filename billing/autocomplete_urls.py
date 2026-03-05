from django.urls import path
from .views_autocomplete import VehicleAutocomplete, EmployeeAutocomplete

urlpatterns = [
    path("vehicles/", VehicleAutocomplete.as_view(), name="vehicle-autocomplete"),
    path("employees/", EmployeeAutocomplete.as_view(), name="employee-autocomplete"),
]