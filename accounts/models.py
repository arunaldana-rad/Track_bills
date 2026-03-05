from django.db import models


class Employee(models.Model):
    name = models.CharField(max_length=150, db_index=True)
    employee_code = models.CharField(max_length=50, blank=True, db_index=True)
    phone = models.CharField(max_length=50, blank=True)
    department = models.CharField(max_length=100, blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        if self.employee_code:
            return f"{self.name} ({self.employee_code})"
        return self.name