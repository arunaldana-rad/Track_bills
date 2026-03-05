import os
import pandas as pd
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import Employee


def _clean(v) -> str:
    if pd.isna(v):
        return ""
    return str(v).strip()


def _code_field_name() -> str | None:
    field_names = {f.name for f in Employee._meta.get_fields()}
    for candidate in ("code", "emp_id", "employee_code"):
        if candidate in field_names:
            return candidate
    return None


class Command(BaseCommand):
    help = "Import employees from Excel/CSV (Emp ID + Employee Name). Updates existing; creates missing."

    def add_arguments(self, parser):
        parser.add_argument("filepath", type=str, help="Path to .xlsx or .csv")
        parser.add_argument("--code-col", type=str, default="Emp ID")
        parser.add_argument("--name-col", type=str, default="Employee Name")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **opts):
        filepath = opts["filepath"]
        code_col = opts["code_col"]
        name_col = opts["name_col"]
        dry_run = opts["dry_run"]

        if not os.path.exists(filepath):
            raise CommandError(f"File not found: {filepath}")

        if filepath.lower().endswith(".csv"):
            df = pd.read_csv(filepath)
        else:
            df = pd.read_excel(filepath)

        cols = set(df.columns)
        if code_col not in cols or name_col not in cols:
            raise CommandError(f"Missing required columns. Found: {list(df.columns)}")

        code_field = _code_field_name()

        created = updated = skipped = 0

        with transaction.atomic():
            for _, row in df.iterrows():
                emp_code = _clean(row.get(code_col))
                name = _clean(row.get(name_col))

                if not name:
                    skipped += 1
                    continue

                # If your Employee model doesn't have a code field, we import by name only
                if not code_field or not emp_code:
                    obj = Employee.objects.filter(name__iexact=name).first()
                    if obj:
                        skipped += 1
                    else:
                        if not dry_run:
                            Employee.objects.create(name=name)
                        created += 1
                    continue

                # code-based upsert
                obj = Employee.objects.filter(**{f"{code_field}__iexact": emp_code}).first()
                if obj:
                    if obj.name != name:
                        obj.name = name
                        if not dry_run:
                            obj.save(update_fields=["name"])
                        updated += 1
                    else:
                        skipped += 1
                else:
                    kwargs = {"name": name, code_field: emp_code}
                    if not dry_run:
                        Employee.objects.create(**kwargs)
                    created += 1

            if dry_run:
                transaction.set_rollback(True)

        self.stdout.write(self.style.SUCCESS(
            f"Done. Created={created}, Updated={updated}, Skipped={skipped}, DryRun={dry_run}"
        ))