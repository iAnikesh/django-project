"""Django admin registration for hostel models."""
from django.contrib import admin

from apps.hostel.models import AllocationCycle, Bed, Block, Floor, Hostel, Room, WardenAssignment

admin.site.register(Hostel)
admin.site.register(Block)
admin.site.register(Floor)
admin.site.register(Room)
admin.site.register(Bed)
admin.site.register(WardenAssignment)
admin.site.register(AllocationCycle)
