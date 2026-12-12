import base64
import os

import httpx
from fastapi import HTTPException, Request


TRANSCRIPTIONS = 'https://openrouter.ai/api/v1/audio/transcriptions'
DEFAULT_SPEECH_MODEL = 'openai/whisper-large-v3-turbo'
MAX_AUDIO_BYTES = 2 * 1024 * 1024
FORMATS = {'audio/webm': 'webm', 'audio/mp4': 'mp4', 'audio/ogg': 'ogg',
           'audio/wav': 'wav', 'audio/x-wav': 'wav', 'audio/mpeg': 'mp3'}


async def transcribe(request: Request) -> dict:
    key = os.getenv('OPENROUTER_API_KEY', '').strip()
    if not key:
        raise HTTPException(503, 'Configura OpenRouter para usar el dictado con IA.')
    file_format = FORMATS.get(request.headers.get('content-type', '').split(';')[0].strip().lower())
    if file_format is None:
        raise HTTPException(415, 'El formato de audio no es compatible con el dictado.')
    audio = bytearray()
    async for chunk in request.stream():
        if len(audio) + len(chunk) > MAX_AUDIO_BYTES:
            raise HTTPException(413, 'El audio es demasiado grande. Graba una instrucción más corta.')
        audio.extend(chunk)
    if not audio:
        raise HTTPException(422, 'La grabación está vacía. Intenta dictar de nuevo.')

    payload = {'model': os.getenv('OPENROUTER_TRANSCRIPTION_MODEL') or DEFAULT_SPEECH_MODEL,
               'language': 'es', 'input_audio': {'format': file_format,
               'data': base64.b64encode(audio).decode('ascii')}}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(25, connect=5)) as client:
            response = await client.post(TRANSCRIPTIONS, headers={'Authorization': 'Bearer ' + key}, json=payload)
    except httpx.RequestError:
        raise HTTPException(503, 'No se pudo conectar con el servicio de dictado. Puedes escribir la instrucción.') from None
    if response.status_code in (400, 413, 415, 422):
        raise HTTPException(422, 'OpenRouter no pudo leer la grabación. Vuelve a grabar la instrucción.')
    if response.status_code == 402:
        raise HTTPException(503, 'OpenRouter informa que el saldo es insuficiente para el dictado.')
    if response.status_code != 200:
        raise HTTPException(503, 'El servicio de dictado no está disponible. Puedes escribir la instrucción.')
    try:
        result = response.json()['text']
    except (ValueError, TypeError, KeyError):
        raise HTTPException(502, 'El servicio de dictado devolvió una respuesta inesperada.') from None
    if not isinstance(result, str) or not result.strip():
        raise HTTPException(422, 'No se detectó voz. Acércate al micrófono e inténtalo otra vez.')
    return {'text': result.strip()}
