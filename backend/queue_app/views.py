"""
API 뷰 (기능명세서 §11.1, §11.4)

엔드포인트:
  POST   /api/queue/enqueue/          – 입장 대기 요청
  GET    /api/queue/status/{job_id}/  – Job 상태 조회
  POST   /api/queue/claim/{job_id}/   – invited -> active 전환
  POST   /api/queue/heartbeat/{job_id}/ – active 유지(만료 연장)
  POST   /api/queue/complete/{job_id}/  – active 완료 처리
  DELETE /api/queue/cancel/{job_id}/  – 취소/이탈
  GET    /api/queue/stats/            – 대기열 통계 (모니터링)
"""

import logging

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import QueueStatusSerializer, StatsSerializer
from .services import queue_service

logger = logging.getLogger(__name__)


class EnqueueView(APIView):
    """POST /api/queue/enqueue/ – 입장 대기 요청, Job ID 발급"""

    def post(self, request):
        try:
            result = queue_service.enqueue()
            serializer = QueueStatusSerializer(result)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        except Exception as exc:
            logger.exception("enqueue 실패")
            return Response(
                {"error": "internal_error", "message": str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class StatusView(APIView):
    """GET /api/queue/status/{job_id}/ – Job 상태 조회 (폴링 대상)"""

    def get(self, request, job_id: str):
        try:
            result = queue_service.get_status(job_id)
        except Exception as exc:
            logger.exception("status 조회 실패 job_id=%s", job_id)
            return Response(
                {"error": "internal_error", "message": str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if result is None:
            return Response(
                {"error": "not_found", "message": "Job을 찾을 수 없거나 만료되었습니다."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = QueueStatusSerializer(result)
        return Response(serializer.data)


class CancelView(APIView):
    """DELETE /api/queue/cancel/{job_id}/ – 취소/이탈"""

    def delete(self, request, job_id: str):
        try:
            result = queue_service.cancel(job_id)
        except Exception as exc:
            logger.exception("cancel 실패 job_id=%s", job_id)
            return Response(
                {"error": "internal_error", "message": str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if result is None:
            return Response(
                {"error": "not_found", "message": "Job을 찾을 수 없거나 만료되었습니다."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if result.get("error") == "invalid_state":
            return Response(
                {
                    "error": "invalid_state",
                    "message": f"현재 상태({result['status']})에서는 취소할 수 없습니다.",
                },
                status=status.HTTP_409_CONFLICT,
            )

        return Response(result)


class ClaimView(APIView):
    """POST /api/queue/claim/{job_id}/ – invited 상태를 active로 전환"""

    def post(self, request, job_id: str):
        try:
            result = queue_service.claim(job_id)
        except Exception as exc:
            logger.exception("claim 실패 job_id=%s", job_id)
            return Response(
                {"error": "internal_error", "message": str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if result is None:
            return Response(
                {"error": "not_found", "message": "Job을 찾을 수 없거나 만료되었습니다."},
                status=status.HTTP_404_NOT_FOUND,
            )
        if result.get("error") == "expired":
            return Response(
                {"error": "expired", "message": "입장 요청이 만료되었습니다."},
                status=status.HTTP_409_CONFLICT,
            )
        if result.get("error") == "capacity_full":
            return Response(
                {"error": "capacity_full", "message": "현재 활성 세션이 가득 찼습니다."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        if result.get("error") == "invalid_state":
            return Response(
                {"error": "invalid_state", "message": f"현재 상태({result['status']})에서는 claim할 수 없습니다."},
                status=status.HTTP_409_CONFLICT,
            )

        serializer = QueueStatusSerializer(result)
        return Response(serializer.data)


class HeartbeatView(APIView):
    """POST /api/queue/heartbeat/{job_id}/ – active 세션 만료 연장"""

    def post(self, request, job_id: str):
        try:
            result = queue_service.heartbeat(job_id)
        except Exception as exc:
            logger.exception("heartbeat 실패 job_id=%s", job_id)
            return Response(
                {"error": "internal_error", "message": str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if result is None:
            return Response(
                {"error": "not_found", "message": "Job을 찾을 수 없거나 만료되었습니다."},
                status=status.HTTP_404_NOT_FOUND,
            )
        if result.get("error") == "invalid_state":
            return Response(
                {"error": "invalid_state", "message": f"현재 상태({result['status']})에서는 heartbeat를 보낼 수 없습니다."},
                status=status.HTTP_409_CONFLICT,
            )

        serializer = QueueStatusSerializer(result)
        return Response(serializer.data)


class CompleteView(APIView):
    """POST /api/queue/complete/{job_id}/ – active 세션 완료"""

    def post(self, request, job_id: str):
        try:
            result = queue_service.complete(job_id)
        except Exception as exc:
            logger.exception("complete 실패 job_id=%s", job_id)
            return Response(
                {"error": "internal_error", "message": str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if result is None:
            return Response(
                {"error": "not_found", "message": "Job을 찾을 수 없거나 만료되었습니다."},
                status=status.HTTP_404_NOT_FOUND,
            )
        if result.get("error") == "invalid_state":
            return Response(
                {"error": "invalid_state", "message": f"현재 상태({result['status']})에서는 complete할 수 없습니다."},
                status=status.HTTP_409_CONFLICT,
            )

        serializer = QueueStatusSerializer(result)
        return Response(serializer.data)


class StatsView(APIView):
    """GET /api/queue/stats/ – 대기열 통계"""

    def get(self, request):
        try:
            stats = queue_service.get_stats()
            serializer = StatsSerializer(stats)
            return Response(serializer.data)
        except Exception as exc:
            logger.exception("stats 조회 실패")
            return Response(
                {"error": "internal_error", "message": str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
