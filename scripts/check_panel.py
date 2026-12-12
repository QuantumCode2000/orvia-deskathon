"""Run the browser regression against a fresh temporary database and the built SPA."""
import argparse
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.main import create_app


def main():
    parser = argparse.ArgumentParser(description="Comprueba el panel en una empresa temporal.")
    parser.add_argument('--live-voice', action='store_true',
                        help="Prueba una venta hablada usando Whisper y el modelo configurado en OpenRouter.")
    parser.add_argument('--demo', action='store_true', help='Graba el recorrido del jurado con IA en una tienda temporal.')
    parser.add_argument('--live-team', action='store_true',
                        help='Verifica delegación, exclusiones e informe con IA real y datos de tienda sintéticos.')
    args = parser.parse_args()
    if args.live_voice or args.demo or args.live_team:
        load_dotenv(ROOT / '.env')
    else:
        os.environ.pop('OPENROUTER_API_KEY', None)
    if not (ROOT / "dist" / "index.html").exists():
        raise SystemExit("Primero ejecuta npm run build.")
    with tempfile.TemporaryDirectory() as folder, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        app = create_app(f"sqlite:///{Path(folder).as_posix()}/browser.db")
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 30
            while not server.started:
                if not thread.is_alive() or time.monotonic() >= deadline:
                    raise SystemExit("No se pudo iniciar el servidor de prueba.")
                time.sleep(0.1)
            script = ('scripts/record_demo.mjs' if args.demo else
                      'scripts/check_team.mjs' if args.live_team else
                      'scripts/check_voice_sale.mjs' if args.live_voice else 'scripts/check_panel.mjs')
            subprocess.run(["node", script, f"http://127.0.0.1:{port}"], cwd=ROOT, check=True)
        finally:
            server.should_exit = True
            thread.join(10)


if __name__ == "__main__":
    main()
