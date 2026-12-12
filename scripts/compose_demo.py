"""Compose the measured screen recording, Spanish captions and optional narration."""
import json
from pathlib import Path
import subprocess

WORK = Path('.runtime/video')
RAW = WORK / 'tienda.webm'


def duration(path):
    return float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                          '-of', 'csv=p=0', str(path)], text=True).strip())


def stamp(seconds):
    centis = round(seconds * 100)
    return f'{centis // 360000}:{centis // 6000 % 60:02}:{centis // 100 % 60:02}.{centis % 100:02}'


length = duration(RAW)
marks = json.loads((WORK / 'tomas.json').read_text(encoding='utf-8'))
captions = [
    'ORVIA para quien atiende una tienda',
    'La persona cuenta lo que pasó en el mostrador.',
    'Dos Coca-Colas. Un comprobante por Bs 17.',
    'Comercial calcula el importe, Inventario descuenta y Financiero registra el ingreso.',
    'La conversación recuerda el producto y muestra las existencias actuales.',
    'Al cerrar la tienda, la persona pide el detalle de sus ventas.',
    'El CSV descargado incluye el comprobante que acabamos de ver.',
]
header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Leyenda,Segoe UI,36,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,2,60,60,34,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
for i, (start, _) in enumerate(marks):
    end = marks[i+1][0] if i+1 < len(marks) else length
    header += f'Dialogue: 0,{stamp(start)},{stamp(end)},Leyenda,,0,0,0,,{captions[i]}\n'
(WORK / 'narracion.ass').write_text(header, encoding='utf-8')
output = Path('docs/demo-orvia.mp4')
command = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(RAW)]
audio = WORK / 'voz.mp3'
if audio.exists() and audio.stat().st_size:
    command += ['-i', str(audio), '-af', f'atempo={duration(audio) / (length - .8):.5f},apad',
                '-map', '0:v', '-map', '1:a', '-c:a', 'aac', '-b:a', '128k']
command += ['-vf', 'scale=-2:968,pad=1920:1080:(ow-iw)/2:0:color=0x241c30,ass=.runtime/video/narracion.ass',
            '-t', f'{length:.3f}', '-r', '30', '-c:v', 'libx264', '-crf', '18', '-preset', 'veryfast',
            '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(output)]
subprocess.run(command, check=True)
print(output, duration(output), 's')
