# -*- coding: utf-8 -*-
"""Marcas de fluxo do servidor — Python puro, sem modelo (FF3c, 19/10/2026, entrega 1910b).

Uma MARCA DE FLUXO é uma chave de contexto que desliga uma regra, um termo ou o histórico: o
caminho de gravação de sistema do vínculo (`gz_transferencia`), a multa já registrada
(`gz_cancelamento_registrado`), o aceite gravado pelos meios próprios (`gz_aceite_interno`), os
termos automáticos que não nascem (`gz_termo_cascata`, `gz_termos_desligados`, `gz_remessa`), o
rótulo da adesão do autoatendimento (`gz_adesao_nova`) e o arquivamento de quem sai do convênio
(`gz_arquivar_pelo_vinculo`). Obra 0811 (N1a): a troca de contato provada (`gz_contato_troca`, a
única que grava phone/email de titular e o registro da troca — `contato_troca.py`) e a suspensão das
mensagens por falecimento informado (`gz_falecimento`, `paciente_eventos.py`).

**Por quê.** O contexto de uma RPC é do CLIENTE: o JSON da requisição (`odoo/http.py:2012`,
`json.loads`) ou o XML-RPC (`addons/rpc/controllers/xmlrpc.py:133`) vira o contexto dos registros
(`odoo/service/model.py:92-93`, `call_kw`: `recs.with_context(context)`;
`addons/rpc/controllers/json2.py:66`). Até a FF3b as marcas valiam com `True` + `env.su` — e um
BOTÃO que eleva a `sudo` ("Cancelar contrato", a remessa, a aprovação da solicitação do portal, a
aprovação do autoatendimento) leva junto o contexto de quem apertou: a gravação chegava com `su` E
com a marca forjada (casos A–C da FF3b).

**Como.** A marca vale só quando o valor é ESTE objeto. O servidor marca com
`with_context(gz_transferencia=MARCA)`; quem confere usa `gz_marca(env, "gz_transferencia")`. Um
valor vindo do cliente é sempre `str/int/float/bool/None/list/dict` (no XML-RPC também data e
binário) — nunca o objeto: nenhum caminho (gravação direta, botão em `sudo`, assistente,
importação) consegue forjá-lo.

**O objeto passa intacto pelo ORM** (conferido no fonte do Odoo 19, `/opt/odoo19/src`): o
contexto é guardado como `frozendict(context)`, uma cópia rasa (`odoo/orm/environments.py:82`;
`odoo/tools/misc.py:959`, subclasse de `dict`); `with_context` monta `dict(contexto, **novas)` e
pede um ambiente com ele (`odoo/orm/models.py:6052`, `:6068`); `sudo()` e `with_user()` pedem
`env(su=…)`/`env(user=…)`, que reaproveita o mesmo contexto (`environments.py:146-148`) — ao
ELEVAR a `sudo`, `clean_context` tira só as chaves `default_*` (`misc.py:952-956`);
`with_company` é um `with_context(allowed_company_ids=…)` (`models.py:6031`); `with_env` e
`browse` só trocam o ambiente ou os ids (`models.py:5964`, `:5911`); o registro de um campo
relacional nasce no ambiente de quem o lê (`odoo/orm/fields_relational.py:358`). Em nenhum desses
caminhos há serialização: o valor segue o MESMO objeto (`is`).

**Não defina `__eq__`.** O `Environment` reaproveita um ambiente já criado cujo contexto seja
IGUAL ao pedido (`environments.py:75-77`, `env.context == context`): com a igualdade de sempre (a
identidade), `{"gz_transferencia": True} == {"gz_transferencia": MARCA}` é falso, e o ambiente do
cliente nunca é confundido com o do servidor.

As marcas do NÚCLEO (quem as põe é o Odoo, não a suíte): `install_mode` vale só para o usuário do
sistema (`gz_na_carga_do_modulo`, abaixo); `import_file`, só para o administrador do sistema
(`gz_contratos_clinica/models/termos.py`).
"""
from odoo import SUPERUSER_ID, api


class _MarcaDoServidor:
    """O valor que só o servidor põe numa marca de fluxo. Uma instância só (`MARCA`)."""

    __slots__ = ()
    _unica = None

    def __new__(cls):
        if cls._unica is None:
            cls._unica = super().__new__(cls)
        return cls._unica

    def __repr__(self):
        return "<marca do servidor>"

    # Cópia e pickle devolvem a MESMA instância (identidade é o que vale).
    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        return "MARCA"


#: O valor das marcas de fluxo: `with_context(gz_transferencia=MARCA)` — nunca `True`.
MARCA = _MarcaDoServidor()


def gz_marca(env_ou_contexto, chave):
    """A marca de fluxo `chave` foi posta pelo servidor? Recebe o `env` ou o próprio contexto.

    Só a identidade conta: `True`, `"1"`, um texto ou qualquer outro valor que o cliente mande na
    mesma chave não vale."""
    contexto = (env_ou_contexto.context if isinstance(env_ou_contexto, api.Environment)
                else env_ou_contexto)
    return contexto.get(chave) is MARCA


def gz_na_carga_do_modulo(env):
    """A gravação é a carga dos dados de um módulo (`-u`/`-i`)? O `convert.py` põe `install_mode` no
    contexto (`odoo/tools/convert.py:347-352`, `:748`), e o carregamento roda com o usuário
    `SUPERUSER_ID` (`odoo/modules/loading.py:404`). 1710c (C1-3 da auditoria de segurança da c1): o
    contexto de uma RPC é do cliente e também pode trazer `install_mode` — só o usuário do sistema
    conta. Pelo `uid`, e não por `env.su`: no Odoo 19 as restrições rodam SEMPRE em `sudo`
    (`BaseModel._validate_fields`, "run constrains just as sudoed computed-stored fields"), e um
    botão que eleva a `sudo` leva o contexto do cliente; o `sudo` não troca o usuário, e ninguém
    entra por RPC como o usuário do sistema.

    Movido do `gz_clinica_adesao` (`conferencia.py`) na FF3c: os termos automáticos do
    `gz_contratos_clinica` usam a mesma regra."""
    return bool(env.uid == SUPERUSER_ID and env.context.get("install_mode"))
