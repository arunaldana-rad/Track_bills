from dal import autocomplete
from django.db.models import Q

from fleet.models import Vehicle
from accounts.models import Employee

class VehicleAutocomplete(autocomplete.Select2QuerySetView):
    def get_queryset(self):
        qs = Vehicle.objects.all().order_by("door_number")
        if self.q:
            qs = qs.filter(door_number__icontains=self.q)
        return qs

class EmployeeAutocomplete(autocomplete.Select2QuerySetView):
    def get_queryset(self):
        qs = Employee.objects.all().order_by("name")
        if self.q:
            qs = qs.filter(Q(name__icontains=self.q) | Q(code__icontains=self.q))
        return qs
    

from dal import autocomplete
from django.db.models import Q
from accounts.models import Employee


class EmployeeAutocomplete(autocomplete.Select2QuerySetView):
    def get_queryset(self):
        if not self.request.user.is_authenticated:
            return Employee.objects.none()

        qs = Employee.objects.filter(is_active=True).order_by("name", "employee_code")
        q = (self.q or "").strip()

        if q:
            qs = qs.filter(
                Q(name__icontains=q)
                | Q(employee_code__icontains=q)   # ✅ correct field name
            )

        return qs

    def get_result_label(self, item):
        return str(item)  # uses __str__()