"""Management command for large-dataset synchronous hostel allocation execution."""
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from accounts.models import User, UserRole
from allocation.models import ExecutionMode
from allocation.services import execute_allocation_run
from cycles.models import AllocationCycle


class Command(BaseCommand):
    """Run deterministic hostel allocation synchronously outside an HTTP request."""

    help = "Execute hostel allocation synchronously for a cycle and persist AllocationDraft."

    def add_arguments(self, parser):
        parser.add_argument("--cycle-id", type=int, required=True, help="Primary key of the AllocationCycle.")
        parser.add_argument("--seed", type=int, default=None, help="Optional deterministic random seed override.")
        parser.add_argument(
            "--username",
            type=str,
            default=None,
            help="Optional Hostel Admin username recorded as triggering actor.",
        )

    def handle(self, *args, **options):
        cycle_id = options["cycle_id"]
        seed = options["seed"]
        username = options["username"]

        try:
            cycle = AllocationCycle.objects.get(pk=cycle_id)
        except AllocationCycle.DoesNotExist as exc:
            raise CommandError(f"AllocationCycle with id={cycle_id} does not exist.") from exc

        actor = None
        if username:
            actor = User.objects.filter(username=username, role=UserRole.HOSTEL_ADMIN).first()
            if actor is None:
                raise CommandError(f"No HOSTEL_ADMIN user found with username '{username}'.")

        self.stdout.write(f"Starting synchronous allocation run for cycle '{cycle.name}' (id={cycle.pk})...")
        try:
            run = execute_allocation_run(
                actor=actor,
                cycle=cycle,
                seed=seed,
                execution_mode=ExecutionMode.MANAGEMENT_COMMAND,
            )
        except (ValidationError, Exception) as exc:
            raise CommandError(f"Allocation run failed: {exc}") from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Allocation run #{run.pk} completed: "
                f"{run.allocated_count} assigned, {run.waitlisted_count} waitlisted, "
                f"draft #{run.draft.pk} (status={run.draft.status}, seed={run.random_seed})."
            )
        )
