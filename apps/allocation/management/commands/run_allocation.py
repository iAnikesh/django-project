"""Management command for large-dataset synchronous allocation via CLI."""
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User, UserRole
from apps.allocation.models import ExecutionMode
from apps.allocation.services import execute_allocation_run
from apps.hostel.models import AllocationCycle


class Command(BaseCommand):
    help = "Run synchronous hostel allocation for an AllocationCycle and save an AllocationDraft."

    def add_arguments(self, parser):
        parser.add_argument("--cycle-id", type=int, required=True, help="AllocationCycle primary key.")
        parser.add_argument("--seed", type=int, default=42, help="Deterministic random seed.")
        parser.add_argument("--username", type=str, default=None, help="Optional HOSTEL_ADMIN actor username.")

    def handle(self, *args, **options):
        cycle_id = options["cycle_id"]
        try:
            cycle = AllocationCycle.objects.get(pk=cycle_id)
        except AllocationCycle.DoesNotExist as exc:
            raise CommandError(f"AllocationCycle id={cycle_id} does not exist.") from exc

        actor = None
        if options["username"]:
            actor = User.objects.filter(username=options["username"], role=UserRole.HOSTEL_ADMIN).first()
            if actor is None:
                raise CommandError(f"No HOSTEL_ADMIN user found with username '{options['username']}'.")

        try:
            run = execute_allocation_run(
                actor=actor,
                cycle=cycle,
                seed=options["seed"],
                execution_mode=ExecutionMode.MANAGEMENT_COMMAND,
            )
        except ValidationError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Run #{run.pk} completed cleanly: Draft #{run.draft.pk} "
                f"({run.allocated_count} allocated, {run.waitlisted_count} waitlisted)."
            )
        )
