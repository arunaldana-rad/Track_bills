from dal import autocomplete
from django.db.models import Q

from accounts.models import Employee


def _code_field_name() -> str | None:
    # auto-detect common employee code field names
    field_names = {f.name for f in Employee._meta.get_fields()}
    for candidate in ("code", "emp_id", "employee_code"):
        if candidate in field_names:
            return candidate
    return None


class EmployeeAutocomplete(autocomplete.Select2QuerySetView):
    def get_queryset(self):
        if not self.request.user.is_authenticated:
            return Employee.objects.none()

        qs = Employee.objects.all().order_by("name")

        q = (self.q or "").strip()
        if not q:
            return qs

        code_field = _code_field_name()
        if code_field:
            return qs.filter(Q(name__icontains=q) | Q(**{f"{code_field}__icontains": q}))
        return qs.filter(name__icontains=q)