from __future__ import annotations

import logging

from django.db import connection
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger("mova.health")


class HealthLiveResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    service = serializers.CharField()


class HealthReadyResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    reason = serializers.CharField(required=False)


class HealthLiveView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["health"],
        responses={200: HealthLiveResponseSerializer},
        description="Liveness probe; returns success while the process is running.",
    )
    def get(self, request):
        return Response({"status": "ok", "service": "mova-api"})


class HealthReadyView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["health"],
        responses={200: HealthReadyResponseSerializer, 503: HealthReadyResponseSerializer},
        description="Readiness probe; verifies database connectivity.",
    )
    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception as exc:  # noqa: BLE001 - readiness must not raise
            logger.warning("readiness check failed: %s", exc)
            return Response(
                {"status": "unavailable", "reason": "database_unavailable"}, status=503
            )
        return Response({"status": "ready"})
