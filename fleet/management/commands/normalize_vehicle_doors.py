import re
from django.core.management.base import BaseCommand
from django.db import transaction

from fleet.models import Vehicle

FLOAT_DOT_ZERO = re.compile(r"^\s*(\d+)\.0\s*$")

class Command(BaseCommand):
    help = "Normalize Vehicle.door_number values like '574.0' -> '574'"

    @transaction.atomic
    def handle(self, *args, **options):
        updated = 0
        skipped = 0

        for v in Vehicle.objects.all():
            old = (v.door_number or "").strip()
            new = old

            m = FLOAT_DOT_ZERO.match(old)
            if m:
                new = m.group(1)  # "574"

            # Also normalize pure numeric with leading zeros: "0554" -> "554"
            if new.isdigit():
                new = str(int(new))

            if new != old:
                # avoid unique conflict
                if Vehicle.objects.exclude(id=v.id).filter(door_number=new).exists():
                    skipped += 1
                    continue
                v.door_number = new
                v.save(update_fields=["door_number"])
                updated += 1

        self.stdout.write(self.style.SUCCESS(f"Done. Updated={updated}, Skipped={skipped}"))