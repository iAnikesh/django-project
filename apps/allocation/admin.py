"""Django admin registration for allocation models."""
from django.contrib import admin

from apps.allocation.models import (
    AllocationAssignment,
    AllocationDraft,
    AllocationLetter,
    AllocationRun,
    Approval,
    AuditLog,
    Override,
    WaitlistEntry,
)

admin.site.register(AllocationRun)
admin.site.register(AllocationDraft)
admin.site.register(AllocationAssignment)
admin.site.register(Approval)
admin.site.register(Override)
admin.site.register(WaitlistEntry)
admin.site.register(AllocationLetter)
admin.site.register(AuditLog)
