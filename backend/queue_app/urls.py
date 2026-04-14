from django.urls import path
from .views import (
    EnqueueView,
    StatusView,
    ClaimView,
    HeartbeatView,
    CompleteView,
    CancelView,
    StatsView,
)

urlpatterns = [
    path("enqueue/", EnqueueView.as_view(), name="queue-enqueue"),
    path("status/<str:job_id>/", StatusView.as_view(), name="queue-status"),
    path("claim/<str:job_id>/", ClaimView.as_view(), name="queue-claim"),
    path("heartbeat/<str:job_id>/", HeartbeatView.as_view(), name="queue-heartbeat"),
    path("complete/<str:job_id>/", CompleteView.as_view(), name="queue-complete"),
    path("cancel/<str:job_id>/", CancelView.as_view(), name="queue-cancel"),
    path("stats/", StatsView.as_view(), name="queue-stats"),
]
