"""Django Admin registrations for publication models."""
from django.contrib import admin

from publication.models import HostelPublication


@admin.register(HostelPublication)
class HostelPublicationAdmin(admin.ModelAdmin):
    list_display = ("id", "draft", "hostel", "approval", "published_by", "published_at")
