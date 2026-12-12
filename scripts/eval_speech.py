"""Compare two live transcription providers using one short synthetic Spanish recording."""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic
import unicodedata

from dotenv import load_dotenv
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.main import create_app


def main():
    parser = argparse.ArgumentParser(description='Prueba el mismo audio español en dos modelos.')
    parser.add_argument('--live', action='store_true', help='Envía el audio sintético a OpenRouter.')
    if not parser.parse_args().live:
        print('Usa --live para transcribir dos veces el audio de prueba de cuatro segundos.')
        return 0
    load_dotenv(ROOT / '.env')
    sample = (ROOT / 'scripts/fixtures/cotizacion-es.ogg').read_bytes()
    failures = 0
    with TemporaryDirectory() as folder:
        with TestClient(create_app(f'sqlite:///{Path(folder).as_posix()}/voice.db')) as client:
            client.get('/api/session')
            for model in ('openai/whisper-large-v3-turbo', 'openai/gpt-4o-mini-transcribe'):
                os.environ['OPENROUTER_TRANSCRIPTION_MODEL'] = model
                started = monotonic()
                reply = client.post('/api/companies/mercado-andino/transcriptions', content=sample,
                                    headers={'Content-Type': 'audio/ogg'})
                transcript = reply.json().get('text', '')
                normalized = unicodedata.normalize('NFKD', transcript.casefold()).replace('-', ' ')
                passed = reply.is_success and 'coca' in normalized and 'cola' in normalized and (
                    'tres' in normalized or '3' in normalized) and 'cuest' in normalized
                failures += not passed
                print(json.dumps({'model': model, 'status': reply.status_code, 'accepted': passed,
                                  'seconds': round(monotonic() - started, 2),
                                  'text': transcript[:200]}, ensure_ascii=True), flush=True)
    return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
