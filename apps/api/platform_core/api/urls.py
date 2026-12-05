from django.urls import path

from platform_core.api.health import HealthLiveView, HealthReadyView
from platform_core.api.sites import SiteListCreateView

urlpatterns = [
    path("health/live", HealthLiveView.as_view(), name="health-live"),
    path("health/ready", HealthReadyView.as_view(), name="health-ready"),
    path("sites", SiteListCreateView.as_view(), name="site-list-create"),
]
