from django.db import models


class Vehicle(models.Model):
    door_number = models.CharField(max_length=30, unique=True, db_index=True)
    description = models.CharField(max_length=255, blank=True)

    # Optional future fields (we can add later):
    # plate_number = models.CharField(max_length=30, blank=True)
    # status = models.CharField(max_length=30, blank=True)

    def __str__(self) -> str:
        return self.door_number