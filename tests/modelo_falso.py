"""Modelo falso para o Agno: testa o agente sem chave de API e sem rede.

A cada rodada, o modelo primeiro chama as tools (``ler_observacao`` e ``ler_historico``),
como as instruções pedem, e depois devolve a próxima resposta do roteiro: um dict (vira JSON),
um texto qualquer ou uma exceção (simula o provedor falhando).

Por padrão ele se comporta como o Groq: sem saída estruturada nativa. Aí o agente usa uma cópia
dele como parser, chamada sem tools; nesse papel, o falso só devolve a resposta que recebeu.
``ModeloFalsoNativo`` se comporta como o Claude: saída estruturada nativa, sem parser.
"""

import json
from dataclasses import dataclass, field

from agno.models.base import Model
from agno.models.response import ModelResponse

TOOLS = ["ler_observacao", "ler_historico"]


@dataclass
class ModeloFalso(Model):
    id: str = "modelo-falso"
    name: str = "ModeloFalso"
    provider: str = "Falso"
    roteiro: list = field(default_factory=list)
    chamar_tools: bool = True
    conversas: list = field(default_factory=list)  # as mensagens recebidas em cada chamada
    resultados_tools: list = field(default_factory=list)  # o que as tools devolveram

    def invoke(self, messages=None, tools=None, **kwargs) -> ModelResponse:
        ultima = messages[-1]
        if not tools:  # papel de parser: a resposta do modelo principal já é o JSON
            return ModelResponse(role="assistant", content=str(ultima.content))
        self.conversas.append([(m.role, str(m.content)) for m in messages])
        if ultima.role == "tool":
            self.resultados_tools.append(str(ultima.content))
        if self.chamar_tools and ultima.role == "user":
            chamadas = [
                {"id": f"t{len(self.conversas)}-{n}", "type": "function", "function": {"name": nome, "arguments": "{}"}}
                for n, nome in enumerate(TOOLS)
            ]
            return ModelResponse(role="assistant", tool_calls=chamadas)
        resposta = self.roteiro.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        conteudo = resposta if isinstance(resposta, str) else json.dumps(resposta, ensure_ascii=False)
        return ModelResponse(role="assistant", content=conteudo)

    async def ainvoke(self, *args, **kwargs) -> ModelResponse:
        return self.invoke(*args, **kwargs)

    def invoke_stream(self, *args, **kwargs):
        yield self.invoke(*args, **kwargs)

    async def ainvoke_stream(self, *args, **kwargs):
        yield self.invoke(*args, **kwargs)

    def _parse_provider_response(self, response, **kwargs) -> ModelResponse:
        return response

    def _parse_provider_response_delta(self, response) -> ModelResponse:
        return response


@dataclass
class ModeloFalsoNativo(ModeloFalso):
    supports_native_structured_outputs: bool = True

