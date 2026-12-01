"""Django admin registration for custom User and StudentProfile."""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from apps.accounts.models import StudentProfile, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "role", "is_active", "is_staff")
    list_filter = ("role", "is_active", "is_staff")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Hostel Role & Contact", {"fields": ("role", "phone_number")}),
    )


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ("student_id", "user", "programme", "year_of_study", "gender", "quota_category")
    search_fields = ("student_id", "user__username", "programme")
    list_filter = ("gender", "quota_category", "requires_accessibility")
