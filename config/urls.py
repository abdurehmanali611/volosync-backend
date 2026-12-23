from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from rest_framework_simplejwt.views import TokenRefreshView

from tenants.chat_views import (
    ChatBroadcastView,
    ChatThreadDirectoryView,
    ChatThreadView,
)
from tenants.crystal_names import (
    CrystalNameDetailView,
    CrystalNameListCreateView,
    CrystalProposalApproveView,
    CrystalProposalListView,
    CrystalProposalMergeView,
)
from tenants.excel_views import ExcelKindListView
from tenants.payment_views import (
    SetupPaymentSubmitView,
    SubscriptionDecisionView,
    SubscriptionSubmitView,
)
from tenants.platform_views import (
    ModulesCatalogView,
    PlatformReportsView,
    PricingPlanDetailView,
    PricingPlanListCreateView,
    PricingPreviewView,
)
from tenants.sales_agents import (
    PlatformSalesAgentDetailView,
    PlatformSalesAgentListCreateView,
)
from user.views import CustomTokenObtainPairView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/login/", CustomTokenObtainPairView.as_view(), name="login"),
    path("api/auth/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("api/user/", include("user.urls")),
    path("api/tenants/", include("tenants.urls")),
    path("api/apex-chat/", include("apexchat.urls")),
    path("api/inventory/", include("inventory.urls")),
    path("api/sales/", include("sales.urls")),
    path("api/assets/", include("assets.urls")),
    path("api/expenses/", include("expenses.urls")),
    path("api/hr/", include("hr.urls")),
    path("api/emp/", include("emp.urls")),
    path("api/ats/", include("ats.urls")),
    path("api/payments/subscription/", SubscriptionSubmitView.as_view()),
    path("api/payments/subscription/<int:pk>/decision/", SubscriptionDecisionView.as_view()),
    path("api/payments/setup/submit/", SetupPaymentSubmitView.as_view()),
    path("api/pricing/", PricingPlanListCreateView.as_view()),
    path("api/pricing/preview/", PricingPreviewView.as_view()),
    path("api/pricing/<int:pk>/", PricingPlanDetailView.as_view()),
    path("api/excel/kinds/", ExcelKindListView.as_view()),
    path("api/chat/threads/", ChatThreadDirectoryView.as_view()),
    path("api/chat/threads/<int:pk>/", ChatThreadView.as_view()),
    path("api/chat/broadcast/", ChatBroadcastView.as_view()),
    path("api/modules/catalog/", ModulesCatalogView.as_view()),
    path("api/reports/platform/", PlatformReportsView.as_view()),
    path("api/sales-agents/", PlatformSalesAgentListCreateView.as_view()),
    path("api/sales-agents/<int:pk>/", PlatformSalesAgentDetailView.as_view()),
    path("api/crystal-names/", CrystalNameListCreateView.as_view()),
    path("api/crystal-names/proposals/", CrystalProposalListView.as_view()),
    path("api/crystal-names/proposals/<int:pk>/approve/", CrystalProposalApproveView.as_view()),
    path("api/crystal-names/proposals/<int:pk>/merge/", CrystalProposalMergeView.as_view()),
    path("api/crystal-names/<int:pk>/", CrystalNameDetailView.as_view()),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
