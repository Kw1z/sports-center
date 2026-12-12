"""Bounded replay of rolled-back JSON commands, never files or committed requests."""
import asyncio


class BusinessRetryMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        headers = dict(scope.get('headers', []))
        if (scope['type'] != 'http' or scope.get('method') not in ('POST', 'PATCH', 'PUT', 'DELETE')
                or not scope.get('path', '').startswith('/api/')
                or b'multipart' in headers.get(b'content-type', b'')):
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message['type'] == 'http.disconnect':
                return
            body.extend(message.get('body', b''))
            if not message.get('more_body'):
                break
        for attempt in range(3):
            sent_body = False
            messages = []
            scope.setdefault('state', {})['committed'] = False

            async def replay():
                nonlocal sent_body
                if not sent_body:
                    sent_body = True
                    return {'type': 'http.request', 'body': bytes(body), 'more_body': False}
                return await receive()

            async def capture(message):
                messages.append(message)

            await self.app(scope, replay, capture)
            response = next((m for m in messages if m['type'] == 'http.response.start'), {})
            retry = dict(response.get('headers', [])).get(b'x-bluepulse-retry')
            if retry in (b'40P01', b'40001') and attempt < 2 and not scope['state'].get('committed'):
                await asyncio.sleep(.025 * (attempt + 1))
                continue
            for message in messages:
                if message['type'] == 'http.response.start':
                    message = dict(message, headers=[*message.get('headers', []),
                        (b'x-bluepulse-attempts', str(attempt + 1).encode())])
                await send(message)
            return
