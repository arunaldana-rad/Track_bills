import pandas as pd
from django.core.management.base import BaseCommand
from django.db import transaction

from fleet.models import Vehicle


def _clean(v) -> str:
    if v is None:
        return ""
    s = str(v).strip()
    if s.lower() in ("nan", "none"):
        return ""
    return s


class Command(BaseCommand):
    help = "Import vehicles from an Excel/CSV file. Expected headers: Door, Vehicle Name, Model, Plate.no."

    def add_arguments(self, parser):
        parser.add_argument("file_path", type=str, help="Path to .xlsx/.xlsm/.csv file")

    @transaction.atomic
    def handle(self, *args, **options):
        path = options["file_path"]

        if path.lower().endswith(".csv"):
            df = pd.read_csv(path)
        else:
            df = pd.read_excel(path)

        # Normalize column names (strip spaces)
        df.columns = [str(c).strip() for c in df.columns]

        required = {"Door"}
        missing = required - set(df.columns)
        if missing:
            raise Exception(f"Missing required columns: {', '.join(sorted(missing))}")

        inserted = 0
        updated = 0
        skipped = 0

        for _, row in df.iterrows():
            door = _clean(row.get("Door"))
            if not door:
                skipped += 1
                continue

            # Door should be stored clean (no RAD prefix)
            door = door.replace("RAD", "").replace("rad", "").strip()
            # Also normalize numeric like 0554 -> 554
            if door.isdigit():
                door = str(int(door))

            vname = _clean(row.get("Vehicle Name"))
            model = _clean(row.get("Model"))
            plate = _clean(row.get("Plate.no.")) or _clean(row.get("Plate.no")) or _clean(row.get("Plate"))

            desc_parts = [p for p in [vname, model, plate] if p]
            description = " | ".join(desc_parts)

            obj, created = Vehicle.objects.get_or_create(
                door_number=door,
                defaults={"description": description},
            )

            if created:
                inserted += 1
            else:
                # update description if we have a better one
                if description and obj.description != description:
                    obj.description = description
                    obj.save(update_fields=["description"])
                    updated += 1
                else:
                    skipped += 1

        self.stdout.write(self.style.SUCCESS(
            f"Vehicles import done. Inserted={inserted}, Updated={updated}, Skipped={skipped}"
        ))