"""Tests for deterministic allocation engine, hard/soft constraints, CLI, rollback, and RBAC."""
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import Gender, QuotaCategory, StudentProfile, User, UserRole
from allocation.models import (
    AllocationAssignment,
    AllocationDraft,
    AllocationRun,
    DraftStatus,
    ExecutionMode,
    RunStatus,
)
from allocation.services import execute_allocation_run
from applications.models import ApplicationStatus, VerificationStatus
from applications.services import submit_application, verify_application_documents
from compatibility.services import save_compatibility_response
from cycles.models import CycleStatus
from cycles.services import create_cycle, set_cycle_quota
from inventory.models import BedStatus, GenderRestriction, HostelType, RoomType
from inventory.services import (
    assign_warden_to_hostel,
    create_bed,
    create_block,
    create_floor,
    create_hostel,
    create_room,
)
from preferences.services import save_application_preferences
from waitlist.models import WaitlistEntry, WaitlistMovement, WaitlistStatus


@pytest.fixture
def alloc_env(db):
    admin = User.objects.create_user(
        username="alloc_admin",
        email="alloc_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden_boys = User.objects.create_user(
        username="alloc_wb", email="alloc_wb@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
    )
    warden_girls = User.objects.create_user(
        username="alloc_wg", email="alloc_wg@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
    )

    h_boys = create_hostel(admin, {"name": "Boys Hostel", "code": "BH", "hostel_type": HostelType.BOYS})
    b_boys = create_block(admin, h_boys, {"name": "B1", "gender_restriction": GenderRestriction.MALE})
    f_boys = create_floor(admin, b_boys, {"floor_number": 0})
    r_boys_a11y = create_room(
        admin, f_boys, {"room_number": "101", "room_type": RoomType.DOUBLE, "capacity": 2, "is_accessible": True}
    )
    bed_b1 = create_bed(admin, r_boys_a11y, {"bed_number": "1", "status": BedStatus.AVAILABLE, "is_accessible": True})
    bed_b2 = create_bed(admin, r_boys_a11y, {"bed_number": "2", "status": BedStatus.AVAILABLE, "is_accessible": False})
    r_boys_std = create_room(
        admin, f_boys, {"room_number": "102", "room_type": RoomType.SINGLE, "capacity": 1, "is_accessible": False}
    )
    bed_b3_maint = create_bed(
        admin, r_boys_std, {"bed_number": "1", "status": BedStatus.UNDER_MAINTENANCE, "is_accessible": False}
    )
    assign_warden_to_hostel(admin, warden=warden_boys, hostel=h_boys, is_active=True)

    h_girls = create_hostel(admin, {"name": "Girls Hostel", "code": "GH", "hostel_type": HostelType.GIRLS})
    b_girls = create_block(admin, h_girls, {"name": "G1", "gender_restriction": GenderRestriction.FEMALE})
    f_girls = create_floor(admin, b_girls, {"floor_number": 0})
    r_girls = create_room(
        admin, f_girls, {"room_number": "201", "room_type": RoomType.SINGLE, "capacity": 1, "is_accessible": False}
    )
    bed_g1 = create_bed(admin, r_girls, {"bed_number": "1", "status": BedStatus.AVAILABLE})
    assign_warden_to_hostel(admin, warden=warden_girls, hostel=h_girls, is_active=True)

    today = timezone.localdate()
    cycle = create_cycle(
        admin,
        {
            "name": "Alloc Cycle 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=1),
            "closing_date": today + timedelta(days=5),
            "status": CycleStatus.OPEN,
            "required_documents": [],
            "description": "",
        },
    )
    set_cycle_quota(admin, cycle, QuotaCategory.PWD, 1)
    set_cycle_quota(admin, cycle, QuotaCategory.GENERAL, 5)

    return {
        "admin": admin,
        "warden_boys": warden_boys,
        "warden_girls": warden_girls,
        "h_boys": h_boys,
        "h_girls": h_girls,
        "bed_b1": bed_b1,
        "bed_b2": bed_b2,
        "bed_b3_maint": bed_b3_maint,
        "bed_g1": bed_g1,
        "cycle": cycle,
    }


def _make_student(username, sid, gender, *, quota=QuotaCategory.GENERAL, a11y=False, programme="B.Tech CSE"):
    user = User.objects.create_user(username=username, email=f"{username}@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(
        user=user,
        student_id=sid,
        programme=programme,
        year_of_study=2,
        gender=gender,
        quota_category=quota,
        requires_accessibility=a11y,
    )
    return user


@pytest.mark.django_db
def test_hard_constraints_waitlist_and_sqlite_uniqueness(alloc_env):
    admin = alloc_env["admin"]
    cycle = alloc_env["cycle"]
    h_boys = alloc_env["h_boys"]

    # Male PwD requiring accessibility -> gets bed_b1 (accessible)
    s_pwd1 = _make_student("s_pwd1", "SP1", Gender.MALE, quota=QuotaCategory.PWD, a11y=True)
    # Second Male PwD -> quota limit for PWD is 1 -> waitlisted despite bed_b2 existing
    s_pwd2 = _make_student("s_pwd2", "SP2", Gender.MALE, quota=QuotaCategory.PWD, a11y=False)
    # Male General -> gets bed_b2 (bed_b3_maint is UNDER_MAINTENANCE so cannot be assigned)
    s_gen = _make_student("s_gen", "SG1", Gender.MALE, quota=QuotaCategory.GENERAL, a11y=False)
    # Two female students, only 1 girls bed -> 1 assigned, 1 waitlisted
    s_f1 = _make_student("s_f1", "SF1", Gender.FEMALE)
    s_f2 = _make_student("s_f2", "SF2", Gender.FEMALE)

    apps = []
    for stu in (s_pwd1, s_pwd2, s_gen, s_f1, s_f2):
        app = submit_application(stu, cycle)
        verify_application_documents(admin, app, VerificationStatus.VERIFIED)
        apps.append(app)

    save_application_preferences(
        actor=s_pwd1,
        application=apps[0],
        ranked_hostel_ids=[h_boys.pk],
        ranked_room_types=[RoomType.DOUBLE],
        ranked_roommate_usernames_or_ids=[],
    )

    run = execute_allocation_run(actor=admin, cycle=cycle, seed=42)
    assert run.status == RunStatus.COMPLETED
    assert run.progress_percent == 100
    assert run.allocated_count == 3
    assert run.waitlisted_count == 2
    assert run.draft.status == DraftStatus.DRAFT

    assigned_by_user = {
        a.application.student.username: a
        for a in run.draft.assignments.select_related("application__student", "bed__room__floor__block__hostel")
    }
    assert assigned_by_user["s_pwd1"].bed_id == alloc_env["bed_b1"].pk
    assert assigned_by_user["s_gen"].bed_id == alloc_env["bed_b2"].pk
    assert assigned_by_user["s_f1"].bed_id == alloc_env["bed_g1"].pk
    assert "s_pwd2" not in assigned_by_user
    assert "s_f2" not in assigned_by_user
    assert assigned_by_user["s_pwd1"].explanation
    assert "seed=42" in assigned_by_user["s_pwd1"].explanation

    waitlisted_users = set(
        WaitlistEntry.objects.filter(draft=run.draft, status=WaitlistStatus.WAITING).values_list(
            "application__student__username", flat=True
        )
    )
    assert waitlisted_users == {"s_pwd2", "s_f2"}
    assert WaitlistMovement.objects.filter(waitlist_entry__draft=run.draft).count() == 2

    # SQLite UniqueConstraints prevent duplicate student or duplicate bed in same draft
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            AllocationAssignment.objects.create(
                draft=run.draft,
                application=apps[0],
                bed=alloc_env["bed_b3_maint"],
                total_score=0.5,
                explanation="Dup student",
            )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            AllocationAssignment.objects.create(
                draft=run.draft,
                application=apps[1],
                bed=alloc_env["bed_b1"],
                total_score=0.5,
                explanation="Dup bed",
            )


@pytest.mark.django_db
def test_deterministic_seeded_allocation_and_compatibility_preference_scoring(alloc_env):
    admin = alloc_env["admin"]
    cycle = alloc_env["cycle"]
    h_boys = alloc_env["h_boys"]

    s1 = _make_student("det_s1", "DS1", Gender.MALE, programme="B.Tech CSE")
    s2 = _make_student("det_s2", "DS2", Gender.MALE, programme="B.Tech CSE")
    a1 = submit_application(s1, cycle)
    a2 = submit_application(s2, cycle)
    verify_application_documents(admin, a1, VerificationStatus.VERIFIED)
    verify_application_documents(admin, a2, VerificationStatus.VERIFIED)

    save_application_preferences(
        actor=s1,
        application=a1,
        ranked_hostel_ids=[h_boys.pk],
        ranked_room_types=[RoomType.DOUBLE],
        ranked_roommate_usernames_or_ids=[s2.username],
    )
    save_compatibility_response(
        actor=s1,
        application=a1,
        consent_given=True,
        answers={"sleep_schedule": 2, "study_habits": 2, "cleanliness": 4, "noise_tolerance": 2, "daily_routine": 2},
    )
    save_compatibility_response(
        actor=s2,
        application=a2,
        consent_given=True,
        answers={"sleep_schedule": 2, "study_habits": 2, "cleanliness": 4, "noise_tolerance": 2, "daily_routine": 2},
    )

    run1 = execute_allocation_run(actor=admin, cycle=cycle, seed=12345)
    run2 = execute_allocation_run(actor=admin, cycle=cycle, seed=12345)

    pairs1 = list(run1.draft.assignments.order_by("application_id").values_list("application_id", "bed_id", "total_score"))
    pairs2 = list(run2.draft.assignments.order_by("application_id").values_list("application_id", "bed_id", "total_score"))
    assert pairs1 == pairs2
    assert len(pairs1) == 2


@pytest.mark.django_db
def test_failed_run_leaves_zero_partial_records_and_records_error(alloc_env):
    admin = alloc_env["admin"]
    cycle = alloc_env["cycle"]
    s1 = _make_student("fail_s1", "FS1", Gender.MALE)
    app1 = submit_application(s1, cycle)
    verify_application_documents(admin, app1, VerificationStatus.VERIFIED)

    with pytest.raises(RuntimeError):
        execute_allocation_run(actor=admin, cycle=cycle, seed=42, simulate_failure_before_commit=True)

    run = AllocationRun.objects.get(cycle=cycle)
    assert run.status == RunStatus.FAILED
    assert "Simulated mid-transaction allocation failure" in run.error_message
    assert run.completed_at is not None
    assert AllocationDraft.objects.filter(cycle=cycle).count() == 0
    assert AllocationAssignment.objects.count() == 0
    assert WaitlistEntry.objects.filter(cycle=cycle).count() == 0


@pytest.mark.django_db
def test_management_command_run_allocation_and_rbac_views(client, alloc_env):
    admin = alloc_env["admin"]
    warden_boys = alloc_env["warden_boys"]
    warden_girls = alloc_env["warden_girls"]
    cycle = alloc_env["cycle"]

    s_m = _make_student("cli_m", "CM1", Gender.MALE)
    s_f = _make_student("cli_f", "CF1", Gender.FEMALE)
    am = submit_application(s_m, cycle)
    af = submit_application(s_f, cycle)
    verify_application_documents(admin, am, VerificationStatus.VERIFIED)
    verify_application_documents(admin, af, VerificationStatus.VERIFIED)

    call_command("run_allocation", cycle_id=cycle.pk, seed=99, username=admin.username)

    run = AllocationRun.objects.get(cycle=cycle)
    assert run.execution_mode == ExecutionMode.MANAGEMENT_COMMAND
    assert run.random_seed == 99
    assert run.status == RunStatus.COMPLETED
    draft = run.draft
    assert draft.status == DraftStatus.DRAFT

    # Student blocked from all allocation views
    client.force_login(s_m)
    for url in (
        reverse("allocation:run_list"),
        reverse("allocation:draft_list"),
        reverse("allocation:draft_detail", args=[draft.pk]),
    ):
        assert client.get(url).status_code == 403
    assert client.post(reverse("allocation:trigger_cycle", args=[cycle.pk])).status_code == 403

    # Boys Warden blocked from run triggering, sees only Boys assignment in draft_detail
    client.force_login(warden_boys)
    assert client.get(reverse("allocation:run_list")).status_code == 403
    assert client.post(reverse("allocation:trigger_cycle", args=[cycle.pk])).status_code == 403
    wb_html = client.get(reverse("allocation:draft_detail", args=[draft.pk])).content.decode()
    assert "cli_m" in wb_html
    assert "cli_f" not in wb_html

    # Girls Warden sees only Girls assignment
    client.force_login(warden_girls)
    wg_html = client.get(reverse("allocation:draft_detail", args=[draft.pk])).content.decode()
    assert "cli_f" in wg_html
    assert "cli_m" not in wg_html

    # Hostel Admin can inspect run history and trigger synchronously via HTTP
    client.force_login(admin)
    runs_html = client.get(reverse("allocation:run_list")).content.decode()
    assert "Management Command" in runs_html
    assert 'href="#"' not in runs_html

    http_resp = client.post(reverse("allocation:trigger_cycle", args=[cycle.pk]), data={"random_seed": "77"})
    assert http_resp.status_code == 302
    assert AllocationRun.objects.filter(cycle=cycle, execution_mode=ExecutionMode.HTTP_SYNC, random_seed=77).exists()
