"""Stage 8 tests for SQLite notifications, email delivery, inbox isolation, and lifecycle triggers."""
from django.core import mail
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User, UserRole
from apps.notifications.models import Notification, NotificationCategory
from apps.notifications.services import mark_notification_read, notify_user


class NotificationsTests(TestCase):
    """Verify SQLite persistence, Django email delivery, RBAC, and inbox isolation."""

    def setUp(self):
        self.admin = User.objects.create_user(
            username="n_admin", email="na@uni.edu", password="StrongPassword!9", role=UserRole.HOSTEL_ADMIN, is_staff=True
        )
        self.s1 = User.objects.create_user(username="n_s1", email="ns1@uni.edu", password="StrongPassword!9")
        self.s2 = User.objects.create_user(username="n_s2", email="ns2@uni.edu", password="StrongPassword!9")

    def test_notify_user_persists_sqlite_and_sends_email_when_enabled(self):
        mail.outbox.clear()
        n = notify_user(
            recipient=self.s1,
            title="Test Alert",
            message="Please review portal.",
            category=NotificationCategory.SYSTEM,
            send_email=True,
        )
        self.assertTrue(n.email_sent)
        self.assertEqual(Notification.objects.filter(recipient=self.s1).count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["ns1@uni.edu"])

        mail.outbox.clear()
        n2 = notify_user(recipient=self.s1, title="In-app Only", message="Silent", send_email=False)
        self.assertFalse(n2.email_sent)
        self.assertEqual(len(mail.outbox), 0)

    def test_inbox_isolation_and_admin_dispatch(self):
        n1 = notify_user(recipient=self.s1, title="For S1", message="Private")
        with self.assertRaises(PermissionDenied):
            mark_notification_read(self.s2, n1)

        self.client.force_login(self.s2)
        self.assertEqual(self.client.post(reverse("notifications:mark_read", args=[n1.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("notifications:manage")).status_code, 403)

        self.client.force_login(self.s1)
        inbox = self.client.get(reverse("notifications:inbox"))
        self.assertContains(inbox, "For S1")
        self.client.post(reverse("notifications:mark_all_read"))
        self.assertEqual(Notification.objects.filter(recipient=self.s1, is_read=False).count(), 0)

        self.client.force_login(self.admin)
        mail.outbox.clear()
        self.client.post(
            reverse("notifications:manage"),
            {
                "audience": "STUDENTS",
                "category": NotificationCategory.SYSTEM,
                "title": "Allotment Notice",
                "message": "Check dashboard.",
                "send_email": "on",
            },
        )
        self.assertEqual(Notification.objects.filter(title="Allotment Notice").count(), 2)
        self.assertEqual(len(mail.outbox), 2)
