"""Django Admin registrations for inventory models."""
from django.contrib import admin

from inventory.models import Bed, Block, Floor, Hostel, Room, WardenAssignment


@admin.register(Hostel)
class HostelAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "hostel_type", "is_active")
    list_filter = ("hostel_type", "is_active")
    search_fields = ("name", "code")


@admin.register(Block)
class BlockAdmin(admin.ModelAdmin):
    list_display = ("name", "hostel", "gender_restriction")
    list_filter = ("gender_restriction", "hostel")


@admin.register(Floor)
class FloorAdmin(admin.ModelAdmin):
    list_display = ("floor_number", "block")


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ("room_number", "floor", "room_type", "capacity", "is_accessible", "is_active")
    list_filter = ("room_type", "is_accessible", "is_active")


@admin.register(Bed)
class BedAdmin(admin.ModelAdmin):
    list_display = ("bed_number", "room", "status", "is_accessible")
    list_filter = ("status", "is_accessible")


@admin.register(WardenAssignment)
class WardenAssignmentAdmin(admin.ModelAdmin):
    list_display = ("warden", "hostel", "is_active", "assigned_at", "assigned_by")
    list_filter = ("is_active", "hostel")
