"""Aplicación pública de prueba. Un proceso y una tienda temporal por visitante."""
import secrets
from contextlib import asynccontextmanager, AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from starlette.applications import Starlette
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles

from .limits import Window
from .main import create_app

IDLE = 1800
CAPACITY = 48
STATIC = Path(__file__).resolve().parents[1] / 'dist'


@dataclass
class Shop:
    api: object
    stack: AsyncExitStack
    last: float
    writes: Window
    busy: int = 0


class Demo:
    def __init__(self):
        self.shops = {}
        self.starts = Window(25, 60)
        self.writes = Window(100, 60)
        self.site = StaticFiles(directory=STATIC, html=True, check_dir=False)

    @asynccontextmanager
    async def lifespan(self, _app):
        try:
            yield
        finally:
            for shop in self.shops.values():
                await shop.stack.aclose()
            self.shops.clear()

    async def expire(self):
        for token, shop in list(self.shops.items()):
            if not shop.busy and monotonic() - shop.last >= IDLE and token in self.shops:
                del self.shops[token]
                await shop.stack.aclose()

    async def new_shop(self):
        async with AsyncExitStack() as stack:
            folder = stack.enter_context(TemporaryDirectory(prefix='orvia-'))
            api = create_app('sqlite:///' + Path(folder, 'tienda.db').as_posix())
            api.state.demo_id = secrets.token_hex(10)
            await stack.enter_async_context(api.router.lifespan_context(api))
            token = secrets.token_urlsafe(32)
            self.shops[token] = Shop(api, stack.pop_all(), monotonic(), Window(20, 600))
            return token

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await send({'type': 'websocket.close'})
        req = Request(scope)
        path = scope['path']
        method = scope['method']

        async def respond(message):
            if message['type'] == 'http.response.start':
                headers = MutableHeaders(scope=message)
                headers['X-Content-Type-Options'] = 'nosniff'
                headers['X-Frame-Options'] = 'DENY'
                headers['Referrer-Policy'] = 'no-referrer'
                headers['Permissions-Policy'] = 'microphone=(), camera=(), geolocation=()'
                if path.startswith('/api/') or path == '/':
                    headers['Cache-Control'] = 'private, no-store'
            await send(message)

        async def error(code, detail):
            await JSONResponse({'detail': detail}, status_code=code)(scope, receive, respond)

        if not path.startswith('/api/'):
            return await self.site(scope, receive, respond)
        await self.expire()
        if path == '/api/health':
            return await JSONResponse({'status':'ok'})(scope, receive, respond)
        if path.rstrip('/').endswith('/transcriptions'):
            return await error(403, 'La demo pública solo admite texto.')
        if method not in ('GET', 'HEAD'):
            if req.headers.get('origin') not in (None, 'http://' + req.headers.get('host', '')):
                return await error(403, 'Origen no permitido.')
            if req.headers.get('content-type', '').split(';')[0].strip() != 'application/json':
                return await error(415, 'La demo solo recibe datos JSON.')
            size = req.headers.get('content-length', '')
            if not size.isdigit() or len(size) > 5 or int(size) > 32768 or 'transfer-encoding' in req.headers:
                return await error(413, 'Solicitud demasiado grande para la demo.')

        token = req.cookies.get('orvia_space')
        if token not in self.shops:
            if method != 'GET' or path != '/api/session':
                return await error(401, 'La sesión de prueba terminó. Recarga para abrir otra tienda.')
            if len(self.shops) >= CAPACITY or not self.starts.take():
                return await error(429, 'La demo está ocupada. Vuelve a intentarlo en unos minutos.')
            token = await self.new_shop()
        shop = self.shops[token]
        if method not in ('GET', 'HEAD') and (not shop.writes.take() or not self.writes.take()):
            return await error(429, 'Has enviado varias instrucciones. Espera unos minutos antes de continuar.')

        async def deliver(message):
            if message['type'] == 'http.response.start':
                headers = MutableHeaders(scope=message)
                headers.append('set-cookie', f'orvia_space={token}; Path=/api; HttpOnly; SameSite=Strict')
            await respond(message)

        shop.busy += 1
        try:
            await shop.api(scope, receive, deliver)
        finally:
            shop.last = monotonic()
            shop.busy -= 1


def public_app():
    demo = Demo()
    site = Starlette(lifespan=demo.lifespan)
    site.mount('/', demo)
    return site


app = public_app()
