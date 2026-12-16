from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.authorization.models import Permission
from platform_core.authorization.registry import get_permission


class PermissionRowSerializer(serializers.Serializer):
    code = serializers.CharField()
    module = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField()
    is_sensitive = serializers.BooleanField()
    requires_organization = serializers.BooleanField()
    is_platform = serializers.BooleanField()
    inheritance = serializers.CharField(required=False)


class PermissionCatalogResponseSerializer(serializers.Serializer):
    results = PermissionRowSerializer(many=True)


class PermissionCatalogView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["authorization"],
        responses={200: PermissionCatalogResponseSerializer},
        description="List every permission code in the platform catalogue.",
    )
    def get(self, request):
        rows = []
        for permission in Permission.objects.all():
            definition = get_permission(permission.code)
            rows.append(
                {
                    "code": permission.code,
                    "module": permission.module,
                    "name": permission.name,
                    "description": permission.description,
                    "is_sensitive": permission.is_sensitive,
                    "requires_organization": bool(definition and definition.requires_organization),
                    "is_platform": bool(definition and definition.is_platform),
                    "inheritance": getattr(permission, "inheritance", "none") or "none",
                }
            )
        return Response({"results": rows})
