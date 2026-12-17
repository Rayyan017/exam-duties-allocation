from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .services import user_group


class NotificationConsumer(AsyncJsonWebsocketConsumer):
    """One open WebSocket per browser tab of a logged-in user."""

    async def connect(self):
        user = self.scope['user']
        if not user.is_authenticated:
            await self.close()  # refuse anonymous connections
            return
        # The group comes from the authenticated user, never from the browser.
        self.group_name = user_group(user.pk)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if hasattr(self, 'group_name'):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive_json(self, content, **kwargs):
        pass  # the browser never sends commands; only the server sends

    async def notification_message(self, event):
        await self.send_json({
            'id': event['id'],
            'message': event['message'],
            'created': event['created'],
        })