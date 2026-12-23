from django.urls import path

from billing.views import TenantPaymentSubmitView, TenantSubscriptionView
from user.platform import is_platform_admin

from .branch_views import BranchPaymentRequestListView, BranchRequestListView
from .console_tenant_views import (
    AdminDashboardView,
    BranchCreateView as ConsoleBranchCreateView,
    StaffListView,
    StaffResetPasswordView,
    SubscriptionListCreateView,
    TenantDetailView as ConsoleTenantDetailView,
    TenantListView as ConsoleTenantListView,
    TenantOwnerView,
    TenantPaymentsView,
    TenantStaffView,
)
from .console_views import (
    OwnerCandidateView,
    StaffLoginToggleView,
    TenantAccessView,
    TenantBillingView,
    TenantModulesView,
    TenantOwnerLinkView,
    TenantReportingView,
    TenantWithoutOwnerView,
)
from .excel_views import ExcelImportView, ExcelTemplateView
from .owner_views import (
    BranchDetailView,
    BranchListView,
    BranchManagerPasswordView,
    OwnerReportsView,
    OwnerSessionView,
    SubscriptionEntryView,
)
from .platform_views import (
    AuditLogListView,
    FeedbackListView,
    MonthlySignupsView,
    SetupPaymentListView,
)
from .signup_views import (
    SignupAgentsView,
    SignupPricingView,
    SignupResubmitView,
    SignupStatusView,
    SignupView,
)
from .views import (
    BranchCreateView,
    TenantDetailView,
    TenantListView,
    TenantMeView,
)


def _console(request):
    return is_platform_admin(getattr(request, "user", None))


class TenantCollectionDispatch:
    """GET/POST /api/tenants/ — console list for Apex, branch picker otherwise."""

    def __new__(cls):
        from rest_framework.views import APIView

        class View(APIView):
            def get(self, request):
                if _console(request):
                    return ConsoleTenantListView().get(request)
                return TenantListView().get(request)

            def post(self, request):
                return ConsoleTenantListView().post(request)

        return View.as_view()


class TenantDetailDispatch:
    def __new__(cls):
        from rest_framework.views import APIView

        class View(APIView):
            def get(self, request, pk):
                return ConsoleTenantDetailView().get(request, pk)

            def patch(self, request, pk):
                if _console(request):
                    return ConsoleTenantDetailView().patch(request, pk)
                return TenantDetailView().patch(request, pk)

        return View.as_view()


class BranchCreateDispatch:
    def __new__(cls):
        from rest_framework.views import APIView

        class View(APIView):
            def get(self, request, pk):
                return ConsoleBranchCreateView().get(request, pk)

            def post(self, request, pk):
                if _console(request):
                    return ConsoleBranchCreateView().post(request, pk)
                return BranchCreateView().post(request, pk)

        return View.as_view()


urlpatterns = [
    path("", TenantCollectionDispatch()),
    path("dashboard/", AdminDashboardView.as_view()),
    path("signups/", MonthlySignupsView.as_view()),
    path("subscriptions/", SubscriptionListCreateView.as_view()),
    path("staff/", StaffListView.as_view()),
    path("staff/<int:pk>/reset-password/", StaffResetPasswordView.as_view()),
    path("staff/<int:pk>/login/", StaffLoginToggleView.as_view()),
    path("feedback/", FeedbackListView.as_view()),
    path("audit/", AuditLogListView.as_view()),
    path("setup-payments/", SetupPaymentListView.as_view()),
    path("branch-requests/", BranchRequestListView.as_view()),
    path("branch-requests/<int:pk>/", BranchRequestListView.as_view()),
    path("branch-payments/", BranchPaymentRequestListView.as_view()),
    path("branch-payments/<int:pk>/", BranchPaymentRequestListView.as_view()),
    path("without-owner/", TenantWithoutOwnerView.as_view()),
    path("owner/session/", OwnerSessionView.as_view()),
    path("owner/reports/", OwnerReportsView.as_view()),
    path("owner/subscription/", SubscriptionEntryView.as_view()),
    path("owner/branches/", BranchListView.as_view()),
    path("owner/branches/<int:pk>/", BranchDetailView.as_view()),
    path("owner/branches/<int:pk>/manager/password/", BranchManagerPasswordView.as_view()),
    path("<int:pk>/", TenantDetailDispatch()),
    path("<int:pk>/payments/", TenantPaymentsView.as_view()),
    path("<int:pk>/access/", TenantAccessView.as_view()),
    path("<int:pk>/billing/", TenantBillingView.as_view()),
    path("<int:pk>/modules/", TenantModulesView.as_view()),
    path("<int:pk>/reporting/", TenantReportingView.as_view()),
    path("<int:pk>/staff/", TenantStaffView.as_view()),
    path("<int:pk>/owner/", TenantOwnerView.as_view()),
    path("<int:pk>/owner/candidates/", OwnerCandidateView.as_view()),
    path("<int:pk>/owner/link/", TenantOwnerLinkView.as_view()),
    path("<int:pk>/branches/", BranchCreateDispatch()),
    path("<int:pk>/excel/template/", ExcelTemplateView.as_view()),
    path("<int:pk>/excel/import/", ExcelImportView.as_view()),
    path("me/", TenantMeView.as_view()),
    path("signup/agents/", SignupAgentsView.as_view()),
    path("signup/pricing/", SignupPricingView.as_view()),
    path("signup/status/", SignupStatusView.as_view()),
    path("signup/payment/", SignupResubmitView.as_view()),
    path("signup/", SignupView.as_view()),
    path("subscription/", TenantSubscriptionView.as_view()),
    path("subscription/payment/", TenantPaymentSubmitView.as_view()),
]
