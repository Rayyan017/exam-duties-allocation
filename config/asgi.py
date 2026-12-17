import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

# Must run before importing anything that uses Django models.
django_asgi_app = get_asgi_application()

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402

import notifications.routing  # noqa: E402

application = ProtocolTypeRouter({
    'http': django_asgi_app,
    # Session login + origin check, then route to the consumers.
    'websocket': AllowedHostsOriginValidator(
        AuthMiddlewareStack(URLRouter(notifications.routing.websocket_urlpatterns))
    ),
})