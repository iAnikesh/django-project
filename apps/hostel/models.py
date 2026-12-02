"""Hostel inventory hierarchy, warden assignments, and allocation cycle models."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.accounts.models import Gender, UserRole


class HostelType(models.TextChoices):
    BOYS = "BOYS", "Boys"
    GIRLS = "GIRLS", "Girls"
    COED = "COED", "Co-ed"


class GenderRestriction(models.TextChoices):
    MALE = "MALE", "Male"
    FEMALE = "FEMALE", "Female"
    MIXED = "MIXED", "Mixed"


class RoomGenderRestriction(models.TextChoices):
    INHERIT = "INHERIT", "Inherit from Block"
    MALE = "MALE", "Male"
    FEMALE = "FEMALE", "Female"
    MIXED = "MIXED", "Mixed"


class RoomType(models.TextChoices):
    SINGLE = "SINGLE", "Single"
    DOUBLE = "DOUBLE", "Double"
    TRIPLE = "TRIPLE", "Triple"


DOCUMENT_TYPE_CHOICES = [
    ("", "Select document type..."),
    ("Student ID Card", "Student ID Card"),
    ("Fee Receipt", "Fee Receipt"),
    ("Medical Certificate", "Medical Certificate"),
    ("Address Proof", "Address Proof"),
    ("Admission Letter", "Admission Letter"),
    ("Category / Quota Certificate", "Category / Quota Certificate"),
]

CYCLE_REQUIRED_DOCUMENT_CHOICES = [
    ("", "None required"),
    *(item for item in DOCUMENT_TYPE_CHOICES if item[0]),
    ("Student ID Card, Fee Receipt", "Student ID Card & Fee Receipt"),
    (
        "Student ID Card, Fee Receipt, Admission Letter",
        "Student ID Card, Fee Receipt & Admission Letter",
    ),
]


class BedStatus(models.TextChoices):
    AVAILABLE = "AVAILABLE", "Available"
    ALLOCATED = "ALLOCATED", "Allocated"
    MAINTENANCE = "MAINTENANCE", "Maintenance"


class CycleStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    OPEN = "OPEN", "Open"
    CLOSED = "CLOSED", "Closed"
    ALLOCATED = "ALLOCATED", "Allocated"
    PUBLISHED = "PUBLISHED", "Published"


class Hostel(models.Model):
    """Physical hostel building."""

    name = models.CharField(max_length=120, unique=True)
    code = models.CharField(max_length=20, unique=True)
    hostel_type = models.CharField(max_length=16, choices=HostelType.choices, default=HostelType.COED)
    address = models.TextField(blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(condition=Q(hostel_type__in=HostelType.values), name="hostel_valid_type"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class Block(models.Model):
    """Wing or block inside a Hostel."""

    hostel = models.ForeignKey(Hostel, on_delete=models.CASCADE, related_name="blocks")
    name = models.CharField(max_length=60)
    gender_restriction = models.CharField(
        max_length=16, choices=GenderRestriction.choices, default=GenderRestriction.MIXED
    )

    class Meta:
        ordering = ["hostel__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["hostel", "name"], name="hostel_unique_block_name"),
            models.CheckConstraint(
                condition=Q(gender_restriction__in=GenderRestriction.values),
                name="hostel_block_valid_gender",
            ),
        ]

    def clean(self):
        super().clean()
        if self.hostel_id:
            if self.hostel.hostel_type == HostelType.BOYS and self.gender_restriction != GenderRestriction.MALE:
                raise ValidationError({"gender_restriction": "Boys hostel block must use MALE gender restriction."})
            if self.hostel.hostel_type == HostelType.GIRLS and self.gender_restriction != GenderRestriction.FEMALE:
                raise ValidationError({"gender_restriction": "Girls hostel block must use FEMALE gender restriction."})

    def __str__(self) -> str:
        return f"{self.hostel.code} / Block {self.name}"


class Floor(models.Model):
    """Floor inside a Block."""

    block = models.ForeignKey(Block, on_delete=models.CASCADE, related_name="floors")
    floor_number = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["block__hostel__name", "block__name", "floor_number"]
        constraints = [
            models.UniqueConstraint(fields=["block", "floor_number"], name="hostel_unique_floor_number"),
        ]

    def __str__(self) -> str:
        label = "Ground Floor" if self.floor_number == 0 else f"Floor {self.floor_number}"
        return f"{self.block} / {label}"


class Room(models.Model):
    """Room on a Floor containing up to `capacity` beds."""

    floor = models.ForeignKey(Floor, on_delete=models.CASCADE, related_name="rooms")
    room_number = models.CharField(max_length=24)
    room_type = models.CharField(max_length=16, choices=RoomType.choices, default=RoomType.DOUBLE)
    capacity = models.PositiveSmallIntegerField(default=2)
    gender_restriction = models.CharField(
        max_length=16, choices=RoomGenderRestriction.choices, default=RoomGenderRestriction.INHERIT
    )
    is_accessible = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["floor__block__hostel__name", "floor__block__name", "floor__floor_number", "room_number"]
        constraints = [
            models.UniqueConstraint(fields=["floor", "room_number"], name="hostel_unique_room_number"),
            models.CheckConstraint(condition=Q(capacity__gte=1), name="hostel_room_positive_capacity"),
            models.CheckConstraint(condition=Q(room_type__in=RoomType.values), name="hostel_room_valid_type"),
            models.CheckConstraint(
                condition=Q(gender_restriction__in=RoomGenderRestriction.values),
                name="hostel_room_valid_gender",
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
            raise ValidationError({"capacity": "Capacity must be at least 1."})
        if self.pk and self.capacity is not None and self.capacity < self.beds.count():
            raise ValidationError({"capacity": "Capacity cannot be lower than existing bed count."})
        if self.floor_id and self.gender_restriction != RoomGenderRestriction.INHERIT:
            block_gender = self.floor.block.gender_restriction
            if block_gender != GenderRestriction.MIXED and self.gender_restriction != block_gender:
                raise ValidationError({"gender_restriction": f"Room gender conflicts with block ({block_gender})."})

    def __str__(self) -> str:
        return f"{self.floor.block.hostel.code} / {self.floor.block.name} / Room {self.room_number}"


class Bed(models.Model):
    """Individual bed allocated to a single student."""

    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name="beds")
    bed_number = models.CharField(max_length=20)
    status = models.CharField(
        max_length=20, choices=BedStatus.choices, default=BedStatus.AVAILABLE, db_index=True
    )
    is_accessible = models.BooleanField(default=False)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["room__floor__block__hostel__name", "room__room_number", "bed_number"]
        constraints = [
            models.UniqueConstraint(fields=["room", "bed_number"], name="hostel_unique_bed_number"),
            models.CheckConstraint(condition=Q(status__in=BedStatus.values), name="hostel_bed_valid_status"),
        ]

    @property
    def hostel(self) -> Hostel:
        return self.room.floor.block.hostel

    def clean(self):
        super().clean()
        if self.room_id and self._state.adding and self.room.beds.count() >= self.room.capacity:
            raise ValidationError(f"Room {self.room.room_number} already reached capacity ({self.room.capacity}).")

    def __str__(self) -> str:
        return f"{self.room} / Bed {self.bed_number}"


class WardenAssignment(models.Model):
    """Assigns a WARDEN user to govern a specific Hostel."""

    warden = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="warden_assignments",
        limit_choices_to={"role": UserRole.WARDEN},
    )
    hostel = models.ForeignKey(Hostel, on_delete=models.CASCADE, related_name="warden_assignments")
    is_active = models.BooleanField(default=True, db_index=True)
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["hostel__name", "warden__username"]
        constraints = [
            models.UniqueConstraint(fields=["warden", "hostel"], name="hostel_unique_warden_assignment"),
        ]

    def clean(self):
        super().clean()
        if self.warden_id and self.warden.role != UserRole.WARDEN:
            raise ValidationError({"warden": "Only WARDEN accounts can be assigned to hostels."})

    def __str__(self) -> str:
        return f"{self.warden.username} -> {self.hostel.code} ({'Active' if self.is_active else 'Inactive'})"


class AllocationCycle(models.Model):
    """Application cycle defining dates, eligibility criteria, required docs, and quota caps."""

    name = models.CharField(max_length=120, unique=True)
    academic_year = models.CharField(max_length=32)
    opening_date = models.DateField()
    closing_date = models.DateField()
    status = models.CharField(max_length=20, choices=CycleStatus.choices, default=CycleStatus.DRAFT, db_index=True)
    required_documents = models.JSONField(default=list, blank=True)
    eligible_programmes = models.CharField(
        max_length=300,
        blank=True,
        help_text="Comma-separated programmes allowed; leave blank to allow all programmes.",
    )
    min_year_of_study = models.PositiveSmallIntegerField(default=1)
    max_year_of_study = models.PositiveSmallIntegerField(default=10)
    require_document_verification = models.BooleanField(default=True)
    quota_limits = models.JSONField(default=dict, blank=True)
    description = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_cycles",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-opening_date", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(closing_date__gte=F("opening_date")),
                name="hostel_cycle_valid_dates",
            ),
            models.CheckConstraint(
                condition=Q(max_year_of_study__gte=F("min_year_of_study")),
                name="hostel_cycle_valid_years",
            ),
            models.CheckConstraint(
                condition=Q(status__in=CycleStatus.values),
                name="hostel_cycle_valid_status",
            ),
        ]

    def clean(self):
        super().clean()
        if self.opening_date and self.closing_date and self.closing_date < self.opening_date:
            raise ValidationError({"closing_date": "Closing date cannot precede opening date."})
        if self.max_year_of_study < self.min_year_of_study:
            raise ValidationError({"max_year_of_study": "Maximum year cannot be less than minimum year."})

    def is_accepting_applications(self, check_date=None) -> bool:
        target = check_date or timezone.localdate()
        return self.status == CycleStatus.OPEN and self.opening_date <= target <= self.closing_date

    def allowed_gender_set(self) -> set[str]:
        return {Gender.MALE, Gender.FEMALE, Gender.OTHER}

    def __str__(self) -> str:
        return f"{self.name} ({self.academic_year}) [{self.get_status_display()}]"
