"""Tests for ranked preferences, cycle-close locking, and warden/student scoping."""
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone

from accounts.models import Gender, StudentProfile, User, UserRole
from applications.services import submit_application
from cycles.models import CycleStatus
from cycles.services import create_cycle, update_cycle
from inventory.models import HostelType, RoomType
from inventory.services import assign_warden_to_hostel, create_hostel
from preferences.models import HostelPreference, Preference, RoommatePreference
from preferences.services import save_application_preferences


@pytest.fixture
def pref_env(db):
    admin = User.objects.create_user(
        username="pref_admin",
        email="pref_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden_a = User.objects.create_user(
        username="pref_wa", email="pref_wa@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
    )
    h_alpha = create_hostel(admin, {"name": "Alpha Boys", "code": "AB", "hostel_type": HostelType.BOYS})
    h_beta = create_hostel(admin, {"name": "Beta Boys", "code": "BB", "hostel_type": HostelType.BOYS})
    h_girls = create_hostel(admin, {"name": "Gamma Girls", "code": "GG", "hostel_type": HostelType.GIRLS})
    assign_warden_to_hostel(admin, warden=warden_a, hostel=h_alpha, is_active=True)

    s1 = User.objects.create_user(username="p_stu1", email="ps1@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s1, student_id="PS-1", programme="B.Tech", year_of_study=1, gender=Gender.MALE)
    s2 = User.objects.create_user(username="p_stu2", email="ps2@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s2, student_id="PS-2", programme="B.Tech", year_of_study=1, gender=Gender.MALE)

    today = timezone.localdate()
    cycle = create_cycle(
        admin,
        {
            "name": "Pref Cycle 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=1),
            "closing_date": today + timedelta(days=5),
            "status": CycleStatus.OPEN,
            "required_documents": [],
            "description": "",
        },
    )
    app1 = submit_application(s1, cycle)
    app2 = submit_application(s2, cycle)
    return {
        "admin": admin,
        "warden_a": warden_a,
        "h_alpha": h_alpha,
        "h_beta": h_beta,
        "h_girls": h_girls,
        "s1": s1,
        "s2": s2,
        "cycle": cycle,
        "app1": app1,
        "app2": app2,
    }


@pytest.mark.django_db
def test_ranked_preferences_validation_and_warden_scoping(client, pref_env):
    s1, s2 = pref_env["s1"], pref_env["s2"]
    app1, app2 = pref_env["app1"], pref_env["app2"]
    h_alpha, h_beta, h_girls = pref_env["h_alpha"], pref_env["h_beta"], pref_env["h_girls"]

    # Reject selecting self as roommate
    with pytest.raises(ValidationError):
        save_application_preferences(
            actor=s1,
            application=app1,
            ranked_hostel_ids=[h_alpha.pk],
            ranked_room_types=[RoomType.DOUBLE],
            ranked_roommate_usernames_or_ids=[s1.username],
        )

    # Reject incompatible gender hostel
    with pytest.raises(ValidationError):
        save_application_preferences(
            actor=s1,
            application=app1,
            ranked_hostel_ids=[h_girls.pk],
            ranked_room_types=[RoomType.DOUBLE],
            ranked_roommate_usernames_or_ids=[],
        )

    # Save valid preferences via HTTP form for s1 (targets Alpha) and service for s2 (targets Beta)
    client.force_login(s1)
    resp = client.post(
        reverse("preferences:manage", args=[app1.pk]),
        data={
            "hostel_rank_1": h_alpha.pk,
            "hostel_rank_2": h_beta.pk,
            "room_type_rank_1": RoomType.DOUBLE,
            "room_type_rank_2": RoomType.SINGLE,
            "roommate_1": s2.username,
        },
    )
    assert resp.status_code == 302

    pref1 = Preference.objects.get(application=app1)
    assert list(HostelPreference.objects.filter(preference=pref1).values_list("hostel_id", "rank")) == [
        (h_alpha.pk, 1),
        (h_beta.pk, 2),
    ]
    assert pref1.ranked_room_types == [RoomType.DOUBLE, RoomType.SINGLE]
    assert RoommatePreference.objects.filter(preference=pref1, preferred_student=s2, rank=1).exists()

    save_application_preferences(
        actor=s2,
        application=app2,
        ranked_hostel_ids=[h_beta.pk],
        ranked_room_types=[RoomType.SINGLE],
        ranked_roommate_usernames_or_ids=[],
    )

    # Student 2 cannot edit or view Student 1's preference page
    client.force_login(s2)
    assert client.get(reverse("preferences:manage", args=[app1.pk])).status_code == 403
    with pytest.raises(PermissionDenied):
        save_application_preferences(
            actor=s2,
            application=app1,
            ranked_hostel_ids=[h_alpha.pk],
            ranked_room_types=[],
            ranked_roommate_usernames_or_ids=[],
        )

    # Warden assigned to Alpha sees app1 (targets Alpha), blocked (403) from app2 (targets only Beta)
    client.force_login(pref_env["warden_a"])
    assert client.get(reverse("applications:detail", args=[app1.pk])).status_code == 200
    assert client.get(reverse("applications:detail", args=[app2.pk])).status_code == 403


@pytest.mark.django_db
def test_preferences_automatically_lock_when_cycle_closes(pref_env):
    admin, s1, app1, cycle = pref_env["admin"], pref_env["s1"], pref_env["app1"], pref_env["cycle"]
    h_alpha = pref_env["h_alpha"]

    save_application_preferences(
        actor=s1,
        application=app1,
        ranked_hostel_ids=[h_alpha.pk],
        ranked_room_types=[RoomType.DOUBLE],
        ranked_roommate_usernames_or_ids=[],
    )

    update_cycle(
        admin,
        cycle,
        {
            "name": cycle.name,
            "academic_year": cycle.academic_year,
            "opening_date": cycle.opening_date,
            "closing_date": cycle.closing_date,
            "status": CycleStatus.CLOSED,
            "required_documents": [],
            "description": "",
        },
    )

    pref1 = Preference.objects.get(application=app1)
    assert pref1.is_locked is True
    assert pref1.locked_at is not None

    with pytest.raises(ValidationError):
        save_application_preferences(
            actor=s1,
            application=app1,
            ranked_hostel_ids=[h_alpha.pk],
            ranked_room_types=[RoomType.SINGLE],
            ranked_roommate_usernames_or_ids=[],
        )
