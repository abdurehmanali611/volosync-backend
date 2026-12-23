"""Employee portal routes, mounted under ``api/emp/`` by ``config.urls``.

``/me/`` answers both the session read (GET) and the profile edit (PATCH), so
the portal has one place that describes the signed-in employee.
"""

from django.urls import path

from .views import (
    ApprovalDecisionView,
    ApprovalListView,
    AttendanceListView,
    ChatPeerListView,
    ChatThreadListView,
    ChatUnreadView,
    DirectThreadView,
    GroupThreadView,
    IncidentListView,
    LeaveBalanceListView,
    LeaveRequestListView,
    LeaveTypeListView,
    LoginView,
    ManagerThreadView,
    NotificationListView,
    NotificationReadView,
    OtpChangeView,
    PayslipListView,
    SessionView,
    ShiftListView,
    ThreadMessageView,
    ThreadReadView,
)

urlpatterns = [
    # --- sign-in -----------------------------------------------------------
    path("login/", LoginView.as_view(), name="emp-login"),
    path("me/", SessionView.as_view(), name="emp-me"),
    path("otp/change/", OtpChangeView.as_view(), name="emp-otp-change"),
    # --- inbox -------------------------------------------------------------
    path("notifications/", NotificationListView.as_view(), name="emp-notifications"),
    path(
        "notifications/<int:notification_id>/read/",
        NotificationReadView.as_view(),
        name="emp-notification-read",
    ),
    # --- leave -------------------------------------------------------------
    path("leave/types/", LeaveTypeListView.as_view(), name="emp-leave-types"),
    path(
        "leave/balances/", LeaveBalanceListView.as_view(), name="emp-leave-balances"
    ),
    path("leave/requests/", LeaveRequestListView.as_view(), name="emp-leave-requests"),
    path("approvals/", ApprovalListView.as_view(), name="emp-approvals"),
    path(
        "approvals/<int:request_id>/decide/",
        ApprovalDecisionView.as_view(),
        name="emp-approval-decide",
    ),
    # --- payroll, attendance, rota ----------------------------------------
    path("payslips/", PayslipListView.as_view(), name="emp-payslips"),
    path("attendance/", AttendanceListView.as_view(), name="emp-attendance"),
    path("incidents/", IncidentListView.as_view(), name="emp-incidents"),
    path("shifts/", ShiftListView.as_view(), name="emp-shifts"),
    # --- chat --------------------------------------------------------------
    path("chat/threads/", ChatThreadListView.as_view(), name="emp-chat-threads"),
    path("chat/peers/", ChatPeerListView.as_view(), name="emp-chat-peers"),
    path("chat/unread/", ChatUnreadView.as_view(), name="emp-chat-unread"),
    path("chat/threads/manager/", ManagerThreadView.as_view(), name="emp-chat-manager"),
    path("chat/threads/direct/", DirectThreadView.as_view(), name="emp-chat-direct"),
    path("chat/threads/group/", GroupThreadView.as_view(), name="emp-chat-group"),
    path(
        "chat/threads/<int:thread_id>/messages/",
        ThreadMessageView.as_view(),
        name="emp-chat-messages",
    ),
    path(
        "chat/threads/<int:thread_id>/read/",
        ThreadReadView.as_view(),
        name="emp-chat-read",
    ),
]
