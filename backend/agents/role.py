from dataclasses import dataclass
from .encargo import Encargo


@dataclass(frozen=True)
class Specialist:
    name: str
    tools: frozenset[str]
    instructions: str

    def subtareas(self, texto, catalog):
        return [texto]

    def delegar(self, textos):
        return [Encargo(self, index, text) for index, text in enumerate(textos, start=1)]

    def interpret(self, text, catalog, allowed, clarification, *, model, recent):
        from ..ai import interpret

        scope = sorted(set(allowed) & self.tools)
        return interpret(text, catalog, scope, clarification, model=model, recent=recent, agent=self.name)
