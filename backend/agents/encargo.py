"""Encargo individual que un responsable de área entrega a un subagente."""
from dataclasses import dataclass
from typing import TYPE_CHECKING
from fastapi import HTTPException

if TYPE_CHECKING:
    from .role import Specialist


@dataclass(frozen=True)
class Encargo:
    supervisor: 'Specialist'
    numero: int
    texto: str

    @property
    def nombre(self):
        return f'{self.supervisor.name} {self.numero}'

    def avance(self, progress, phase, label, tool=None):
        task = {'worker':self.nombre, 'text':self.texto, 'phase':phase}
        if tool:
            task['tool'] = tool
        progress(self.supervisor.name, label, task)

    def preparar(self, text, catalog, allowed, history, model, references, progress):
        self.avance(progress, 'planning', f'{self.nombre} está preparando «{self.texto}»')
        decision = self.supervisor.interpret(text, catalog, allowed, history, model=model, recent=references)
        intent, _, info = decision
        if intent and intent.kind not in self.supervisor.tools:
            return None, 'La herramienta solicitada corresponde a otra área.', {**info, 'outcome':'unsupported'}
        self.avance(progress, 'ready' if intent else 'waiting', f'{self.nombre} entregó su propuesta al coordinador', intent.kind if intent else None)
        return decision

    def ejecutar(self, context, intent, tool):
        if intent.kind not in self.supervisor.tools:
            raise HTTPException(403, f'{self.nombre} no tiene acceso a esa herramienta.')
        self.avance(context.progress, 'running', f'{self.nombre} está ejecutando «{self.texto}»', intent.kind)
        return tool(context, intent)
