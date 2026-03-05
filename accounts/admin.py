from django.contrib import admin
from .models import Employee


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("name", "employee_code", "department", "phone", "is_active")
    list_filter = ("is_active", "department")
    search_fields = ("name", "employee_code", "phone", "department")