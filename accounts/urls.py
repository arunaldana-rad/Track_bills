from django.urls import path
from .autocomplete import EmployeeAutocomplete

urlpatterns = [
    path("autocomplete/employee/", EmployeeAutocomplete.as_view(), name="employee-autocomplete"),
]