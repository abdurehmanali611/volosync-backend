"""ATS routes, mounted under ``api/ats/`` by ``config.urls``.

Literal admin paths are declared before the ``<tin>`` careers paths so an
admin segment can never be read as a company code.
"""

from django.urls import path

from .views import (
    ApplicationHireView,
    ApplicationListView,
    ApplicationStatusBulkView,
    ApplicationStatusView,
    HrOrgView,
    MeView,
    OtpChangeView,
    PublicApplicationCreateView,
    PublicVacancyDetailView,
    PublicVacancyListView,
    TenantBrandView,
    UnlockView,
    VacancyDetailView,
    VacancyListView,
)

urlpatterns = [
    # --- Admin workspace ---------------------------------------------------
    path("unlock/", UnlockView.as_view(), name="ats-unlock"),
    path("me/", MeView.as_view(), name="ats-me"),
    path("otp/change/", OtpChangeView.as_view(), name="ats-otp-change"),
    path("vacancies/", VacancyListView.as_view(), name="ats-vacancies"),
    path(
        "vacancies/<int:vacancy_id>/",
        VacancyDetailView.as_view(),
        name="ats-vacancy",
    ),
    path("hr-org/", HrOrgView.as_view(), name="ats-hr-org"),
    path("applications/", ApplicationListView.as_view(), name="ats-applications"),
    path(
        "applications/status/",
        ApplicationStatusBulkView.as_view(),
        name="ats-application-status-bulk",
    ),
    path(
        "applications/<int:application_id>/status/",
        ApplicationStatusView.as_view(),
        name="ats-application-status",
    ),
    path(
        "applications/<int:application_id>/hire/",
        ApplicationHireView.as_view(),
        name="ats-application-hire",
    ),
    # --- Public careers (anonymous, keyed by company TIN) -------------------
    path("<str:tin>/brand/", TenantBrandView.as_view(), name="ats-brand"),
    path(
        "<str:tin>/vacancies/",
        PublicVacancyListView.as_view(),
        name="ats-public-vacancies",
    ),
    path(
        "<str:tin>/vacancies/<int:vacancy_id>/",
        PublicVacancyDetailView.as_view(),
        name="ats-public-vacancy",
    ),
    path(
        "<str:tin>/applications/",
        PublicApplicationCreateView.as_view(),
        name="ats-apply",
    ),
]
