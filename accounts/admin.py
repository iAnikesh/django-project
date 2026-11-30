"""Django Admin registrations for accounts models."""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from accounts.models import StudentProfile, SystemSetting, User, WardenProfile


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "role", "is_active", "is_staff")
    list_filter = ("role", "is_active", "is_staff")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Hostel System Role", {"fields": ("role", "phone_number")}),
    )


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ("student_id", "user", "programme", "year_of_study", "gender", "quota_category")
    search_fields = ("student_id", "user__username", "programme")


@admin.register(WardenProfile)
class WardenProfileAdmin(admin.ModelAdmin):
    list_display = ("employee_id", "user", "department", "office_location")
    search_fields = ("employee_id", "user__username", "department")


@admin.register(SystemSetting)
class SystemSettingAdmin(admin.ModelAdmin):
    list_display = ("institution_name", "academic_session_label", "default_allocation_seed", "updated_at")
