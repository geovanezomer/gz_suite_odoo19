# -*- coding: utf-8 -*-
from . import models


def post_init_hook(env):
    """Semeia os acessos depois que os dois módulos existem.

    Hook e não `<record>` no XML porque `ai.tool.access` tem
    `unique(model_id)`: um `<record>` para modelo já configurado aborta
    a instalação com `UniqueViolation`.
    """
    env["ai.tool.access"]._gz_semear_clinica()

# data/mcp_acesso_data.xml apagado em 06/09/2026. Semeava as mesmas 14
# regras que `_gz_semear_clinica()` abaixo — mas via XML, que sobrescreve
# a cada upgrade e desfaz ajuste do administrador. Nunca esteve no
# manifesto. O Python é a fonte: idempotente, respeita o que existe.
