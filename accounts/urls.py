"""URL routing for accounts and role dashboards."""
from django.urls import path

from accounts import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("register/", views.register_view, name="register"),
    path("dashboard/", views.dashboard_redirect_view, name="dashboard"),
    path("dashboard/student/", views.student_dashboard_view, name="student_dashboard"),
    path("dashboard/warden/", views.warden_dashboard_view, name="warden_dashboard"),
    path("dashboard/admin/", views.admin_dashboard_view, name="admin_dashboard"),
    path("profile/", views.profile_view, name="profile"),
    path("users/", views.user_list_view, name="user_list"),
    path("users/create/", views.user_create_view, name="user_create"),
    path("users/<int:user_id>/edit/", views.user_edit_view, name="user_edit"),
    path("settings/", views.system_settings_view, name="system_settings"),
]
