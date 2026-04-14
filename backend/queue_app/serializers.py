from rest_framework import serializers


class QueueStatusSerializer(serializers.Serializer):
    """표준 상태 모델 직렬화 (기능명세서 §11.2, §8.3.3)."""

    job_id = serializers.CharField()
    status = serializers.ChoiceField(
        choices=["waiting", "invited", "active", "completed", "expired", "cancelled"]
    )
    position = serializers.IntegerField(allow_null=True)
    total_waiting = serializers.IntegerField()
    eta_seconds = serializers.IntegerField(allow_null=True)
    recommended_poll_interval_ms = serializers.IntegerField()
    expires_at = serializers.CharField(allow_null=True)
    claim_available = serializers.BooleanField(required=False)
    last_updated_at = serializers.CharField()


class StatsSerializer(serializers.Serializer):
    total_waiting = serializers.IntegerField()
    total_invited = serializers.IntegerField()
    total_active = serializers.IntegerField()
    max_active_sessions = serializers.IntegerField()
    admit_rate_per_sec = serializers.IntegerField()
    available_slots = serializers.IntegerField()
