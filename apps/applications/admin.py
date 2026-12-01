"""Django admin registration for applications models."""
from django.contrib import admin

from apps.applications.models import (
    Application,
    ApplicationDocument,
    CompatibilityResponse,
    EligibilityResult,
    Preference,
)

admin.site.register(Application)
admin.site.register(ApplicationDocument)
admin.site.register(EligibilityResult)
admin.site.register(Preference)
admin.site.register(CompatibilityResponse)
