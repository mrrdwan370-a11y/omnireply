from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views as v

r = DefaultRouter()
r.register("conversations", v.ConversationViewSet, basename="conversation")
r.register("customers", v.CustomerViewSet, basename="customer")
r.register("orders", v.OrderViewSet, basename="order")
r.register("leads", v.LeadViewSet, basename="lead")
r.register("knowledge", v.DocViewSet, basename="knowledge")
r.register("automations", v.AutomationViewSet, basename="automation")
r.register("team/members", v.MemberViewSet, basename="member")
r.register("team/invitations", v.InviteViewSet, basename="invitation")
r.register("audit-logs", v.AuditView, basename="audit")

urlpatterns = [
    path("auth/token/", v.obtain_token),
    path("me/", v.MeView.as_view()),
    path("channels/", v.ChannelView.as_view()),
    path("channels/<str:ctype>/", v.ChannelView.as_view()),
    path("notifications/", v.NotificationView.as_view()),
    path("analytics/", v.AnalyticsView.as_view()),
    path("usage/", v.UsageView.as_view()),
    path("ai/analyze-text/", v.AITextView.as_view()),
    path("", include(r.urls)),
]
