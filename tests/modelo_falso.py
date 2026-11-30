"""Modelo falso para testar agentes Agno sem rede nem chave de API (A2 e A3).

Segue um roteiro: cada chamada ao modelo consome um passo.

- ``{"tool": "nome"}``: o modelo pede para chamar a tool ``nome`` (sem argumentos);
- uma string: o modelo responde esse texto (por exemplo, o JSON da saída estruturada);
- uma exceção: o modelo falha com ela, como uma queda de rede.

Guarda as mensagens recebidas em cada chamada (``recebidas``) para os testes conferirem o
que chegou ao modelo: o resultado da tool, o histórico das rodadas anteriores...
"""

from dataclasses import dataclass, field
from typing import Any

from agno.models.base import Model
from agno.models.response import ModelResponse


@dataclass
class ModeloFalso(Model):
    id: str = "modelo-falso"
    name: str = "ModeloFalso"
    provider: str = "testes"
    roteiro: list[Any] = field(default_factory=list)
    recebidas: list[list[tuple[str, str]]] = field(default_factory=list)

    def invoke(self, messages, assistant_message, *args, **kwargs) -> ModelResponse:
        self.recebidas.append([(m.role, str(m.content)) for m in messages])
        if not self.roteiro:
            raise AssertionError("o modelo falso foi chamado mais vezes do que o roteiro prevê")
        passo = self.roteiro.pop(0)
        if isinstance(passo, Exception):
            raise passo
        resposta = ModelResponse(role="assistant")
        if isinstance(passo, dict):
            chamada = {"name": passo["tool"], "arguments": "{}"}
            resposta.tool_calls = [{"id": f"chamada-{len(self.recebidas)}", "type": "function", "function": chamada}]
        else:
            resposta.content = passo
        return resposta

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
