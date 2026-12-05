from django.apps import AppConfig


class AuthorizationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "platform_core.authorization"
    label = "authorization"
    verbose_name = "Authorization"
