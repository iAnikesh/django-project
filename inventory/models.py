"""Hostel inventory hierarchy and warden assignment models."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from accounts.models import UserRole


class HostelType(models.TextChoices):
    """High-level hostel category."""

    BOYS = "BOYS", "Boys"
    GIRLS = "GIRLS", "Girls"
    COED = "COED", "Co-ed"


class GenderRestriction(models.TextChoices):
    """Gender restriction applied to blocks and rooms."""

    MALE = "MALE", "Male"
    FEMALE = "FEMALE", "Female"
    MIXED = "MIXED", "Mixed"


class RoomGenderRestriction(models.TextChoices):
    """Room-level gender restriction allowing inheritance from parent block."""

    INHERIT = "INHERIT", "Inherit from Block"
    MALE = "MALE", "Male"
    FEMALE = "FEMALE", "Female"
    MIXED = "MIXED", "Mixed"


class RoomType(models.TextChoices):
    """Room occupancy and layout classification."""

    SINGLE = "SINGLE", "Single"
    DOUBLE = "DOUBLE", "Double"
    TRIPLE = "TRIPLE", "Triple"
    DORMITORY = "DORMITORY", "Dormitory"


class BedStatus(models.TextChoices):
    """Lifecycle status of an individual bed."""

    AVAILABLE = "AVAILABLE", "Available"
    RESERVED = "RESERVED", "Reserved"
    ALLOCATED = "ALLOCATED", "Allocated"
    UNDER_MAINTENANCE = "UNDER_MAINTENANCE", "Under Maintenance"


class Hostel(models.Model):
    """Top-level physical hostel building."""

    name = models.CharField(max_length=120, unique=True)
    code = models.CharField(max_length=20, unique=True)
    hostel_type = models.CharField(
        max_length=16,
        choices=HostelType.choices,
        default=HostelType.COED,
    )
    address = models.TextField(blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(hostel_type__in=HostelType.values),
                name="inventory_hostel_valid_type",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class Block(models.Model):
    """Wing or block within a hostel."""

    hostel = models.ForeignKey(Hostel, on_delete=models.CASCADE, related_name="blocks")
    name = models.CharField(max_length=60)
    gender_restriction = models.CharField(
        max_length=16,
        choices=GenderRestriction.choices,
        default=GenderRestriction.MIXED,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["hostel__name", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["hostel", "name"],
                name="inventory_block_unique_hostel_name",
            ),
            models.CheckConstraint(
                condition=models.Q(gender_restriction__in=GenderRestriction.values),
                name="inventory_block_valid_gender",
            ),
        ]

    def clean(self):
        super().clean()
        if self.hostel_id:
            if self.hostel.hostel_type == HostelType.BOYS and self.gender_restriction != GenderRestriction.MALE:
                raise ValidationError({"gender_restriction": "A Boys hostel block must enforce MALE gender restriction."})
            if self.hostel.hostel_type == HostelType.GIRLS and self.gender_restriction != GenderRestriction.FEMALE:
                raise ValidationError(
                    {"gender_restriction": "A Girls hostel block must enforce FEMALE gender restriction."}
                )

    def __str__(self) -> str:
        return f"{self.hostel.name} - {self.name}"


class Floor(models.Model):
    """Floor inside a block."""

    block = models.ForeignKey(Block, on_delete=models.CASCADE, related_name="floors")
    floor_number = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["block__hostel__name", "block__name", "floor_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["block", "floor_number"],
                name="inventory_floor_unique_block_number",
            ),
        ]

    def __str__(self) -> str:
        label = "Ground Floor" if self.floor_number == 0 else f"Floor {self.floor_number}"
        return f"{self.block} - {label}"


class Room(models.Model):
    """Room located on a floor, containing up to `capacity` beds."""

    floor = models.ForeignKey(Floor, on_delete=models.CASCADE, related_name="rooms")
    room_number = models.CharField(max_length=24)
    room_type = models.CharField(
        max_length=20,
        choices=RoomType.choices,
        default=RoomType.DOUBLE,
    )
    capacity = models.PositiveSmallIntegerField(default=2)
    is_accessible = models.BooleanField(default=False)
    accessibility_notes = models.TextField(blank=True)
    gender_restriction = models.CharField(
        max_length=16,
        choices=RoomGenderRestriction.choices,
        default=RoomGenderRestriction.INHERIT,
    )
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["floor__block__hostel__name", "floor__block__name", "floor__floor_number", "room_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["floor", "room_number"],
                name="inventory_room_unique_floor_number",
            ),
            models.CheckConstraint(
                condition=models.Q(capacity__gte=1),
                name="inventory_room_positive_capacity",
            ),
            models.CheckConstraint(
                condition=models.Q(room_type__in=RoomType.values),
                name="inventory_room_valid_type",
            ),
            models.CheckConstraint(
                condition=models.Q(gender_restriction__in=RoomGenderRestriction.values),
                name="inventory_room_valid_gender",
            ),
        ]

    @property
    def effective_gender_restriction(self) -> str:
        if self.gender_restriction == RoomGenderRestriction.INHERIT:
            return self.floor.block.gender_restriction
        return self.gender_restriction

    def clean(self):
        super().clean()
        if self.capacity is not None and self.capacity < 1:
            raise ValidationError({"capacity": "Room capacity must be at least 1."})
        if self.pk and self.capacity is not None:
            existing_beds = self.beds.count()
            if self.capacity < existing_beds:
                raise ValidationError(
                    {"capacity": f"Capacity ({self.capacity}) cannot be lower than existing beds ({existing_beds})."}
                )
        if self.floor_id and self.gender_restriction != RoomGenderRestriction.INHERIT:
            block_gender = self.floor.block.gender_restriction
            if block_gender != GenderRestriction.MIXED and self.gender_restriction != block_gender:
                raise ValidationError(
                    {
                        "gender_restriction": (
                            f"Room gender restriction '{self.gender_restriction}' conflicts with parent block '{block_gender}'."
                        )
                    }
                )

    def __str__(self) -> str:
        return f"{self.floor.block.hostel.code} / {self.floor.block.name} / Room {self.room_number}"


class Bed(models.Model):
    """Individual allocatable bed inside a room."""

    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name="beds")
    bed_number = models.CharField(max_length=20)
    is_accessible = models.BooleanField(default=False)
    status = models.CharField(
        max_length=24,
        choices=BedStatus.choices,
        default=BedStatus.AVAILABLE,
        db_index=True,
    )
    notes = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["room__floor__block__hostel__name", "room__room_number", "bed_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["room", "bed_number"],
                name="inventory_bed_unique_room_number",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=BedStatus.values),
                name="inventory_bed_valid_status",
            ),
        ]

    @property
    def hostel(self) -> Hostel:
        return self.room.floor.block.hostel

    def clean(self):
        super().clean()
        if self.status not in BedStatus.values:
            raise ValidationError({"status": "Invalid bed status."})
        if self.room_id and self._state.adding:
            current_beds = self.room.beds.count()
            if current_beds >= self.room.capacity:
                raise ValidationError(
                    f"Room {self.room.room_number} has reached its capacity of {self.room.capacity} beds."
                )

    def __str__(self) -> str:
        return f"{self.room} - Bed {self.bed_number} ({self.get_status_display()})"


class WardenAssignment(models.Model):
    """Maps a WARDEN user to an authorized Hostel."""

    warden = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="warden_assignments",
        limit_choices_to={"role": UserRole.WARDEN},
    )
    hostel = models.ForeignKey(
        Hostel,
        on_delete=models.CASCADE,
        related_name="warden_assignments",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_warden_assignments",
    )
    assigned_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["hostel__name", "warden__username"]
        constraints = [
            models.UniqueConstraint(
                fields=["warden", "hostel"],
                name="inventory_unique_warden_hostel",
            ),
        ]

    def clean(self):
        super().clean()
        if self.warden_id and self.warden.role != UserRole.WARDEN:
            raise ValidationError({"warden": "Only users with the WARDEN role can be assigned to a hostel."})

    def __str__(self) -> str:
        state = "Active" if self.is_active else "Inactive"
        return f"{self.warden.username} -> {self.hostel.name} ({state})"
