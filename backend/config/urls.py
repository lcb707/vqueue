from django.urls import path, include

urlpatterns = [
    path("api/queue/", include("queue_app.urls")),
]
