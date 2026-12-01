"""Student ranked hostel, room-type, and optional roommate preference models."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from accounts.models import UserRole
from applications.models import Application
from inventory.models import Hostel, RoomType


class Preference(models.Model):
    """Top-level preference profile tied 1-to-1 to a student Application."""

    application = models.OneToOneField(
        Application,
        on_delete=models.CASCADE,
        related_name="preference",
    )
    ranked_room_types = models.JSONField(default=list, blank=True)
    is_locked = models.BooleanField(default=False, db_index=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]

    def clean(self):
        super().clean()
        if self.ranked_room_types is None:
            self.ranked_room_types = []
        if not isinstance(self.ranked_room_types, list):
            raise ValidationError({"ranked_room_types": "Ranked room types must be an ordered list."})
        valid = set(RoomType.values)
        seen = set()
        for rt in self.ranked_room_types:
            if rt not in valid:
                raise ValidationError({"ranked_room_types": f"Invalid room type '{rt}'."})
            if rt in seen:
                raise ValidationError({"ranked_room_types": f"Duplicate room type '{rt}' in ranking."})
            seen.add(rt)

    def __str__(self) -> str:
        lock_state = "Locked" if self.is_locked else "Editable"
        return f"Preferences for App #{self.application_id} ({lock_state})"


class HostelPreference(models.Model):
    """Ranked hostel choice inside a student's Preference."""

    preference = models.ForeignKey(
        Preference,
        on_delete=models.CASCADE,
        related_name="hostel_preferences",
    )
    hostel = models.ForeignKey(
        Hostel,
        on_delete=models.CASCADE,
        related_name="student_preferences",
    )
    rank = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["preference_id", "rank"]
        constraints = [
            models.UniqueConstraint(
                fields=["preference", "rank"],
                name="preferences_unique_hostel_rank",
            ),
            models.UniqueConstraint(
                fields=["preference", "hostel"],
                name="preferences_unique_hostel_choice",
            ),
            models.CheckConstraint(
                condition=Q(rank__gte=1),
                name="preferences_hostel_rank_positive",
            ),
        ]

    def __str__(self) -> str:
        return f"#{self.rank} {self.hostel.name} (App #{self.preference.application_id})"


class RoommatePreference(models.Model):
    """Optional ranked roommate request inside a student's Preference."""

    preference = models.ForeignKey(
        Preference,
        on_delete=models.CASCADE,
        related_name="roommate_preferences",
    )
    preferred_student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="requested_as_roommate",
        limit_choices_to={"role": UserRole.STUDENT},
    )
    rank = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["preference_id", "rank"]
        constraints = [
            models.UniqueConstraint(
                fields=["preference", "rank"],
                name="preferences_unique_roommate_rank",
            ),
            models.UniqueConstraint(
                fields=["preference", "preferred_student"],
                name="preferences_unique_roommate_choice",
            ),
            models.CheckConstraint(
                condition=Q(rank__gte=1),
                name="preferences_roommate_rank_positive",
            ),
        ]

    def clean(self):
        super().clean()
        if self.preferred_student_id:
            if self.preferred_student.role != UserRole.STUDENT:
                raise ValidationError({"preferred_student": "Roommate preference must reference a STUDENT user."})
            if self.preference_id and self.preferred_student_id == self.preference.application.student_id:
                raise ValidationError({"preferred_student": "You cannot select yourself as a preferred roommate."})

    def __str__(self) -> str:
        return f"#{self.rank} {self.preferred_student.username} (App #{self.preference.application_id})"
