"""URL patterns for inventory app."""
from django.urls import path

from inventory import views

app_name = "inventory"

urlpatterns = [
    path("hostels/", views.hostel_list_view, name="hostel_list"),
    path("hostels/create/", views.hostel_create_view, name="hostel_create"),
    path("hostels/<int:hostel_id>/", views.hostel_detail_view, name="hostel_detail"),
    path("hostels/<int:hostel_id>/edit/", views.hostel_edit_view, name="hostel_edit"),
    path("hostels/<int:hostel_id>/blocks/create/", views.block_create_view, name="block_create"),
    path("blocks/<int:block_id>/floors/create/", views.floor_create_view, name="floor_create"),
    path("floors/<int:floor_id>/rooms/create/", views.room_create_view, name="room_create"),
    path("rooms/<int:room_id>/edit/", views.room_edit_view, name="room_edit"),
    path("rooms/<int:room_id>/beds/create/", views.bed_create_view, name="bed_create"),
    path("beds/<int:bed_id>/edit/", views.bed_edit_view, name="bed_edit"),
    path("wardens/", views.warden_assignment_list_view, name="warden_assignments"),
    path(
        "wardens/<int:assignment_id>/toggle/",
        views.warden_assignment_toggle_view,
        name="warden_assignment_toggle",
    ),
]
