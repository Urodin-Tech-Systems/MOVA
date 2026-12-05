from django.apps import AppConfig


class IdentityConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "platform_core.identity"
    label = "identity"
    verbose_name = "Identity and membership"
