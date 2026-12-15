# -*- coding: utf-8 -*-
"""O ATOR do motor de família (obra ARQ, F3, E1 — `05_desenho_motor.md` §1.2).

Quem pede a ação e de onde. Só o SERVIDOR constrói um `Ator`: uma RPC não transporta objeto
Python e o `safe_eval` não importa esta classe. O motor (`familia_motor.py`) recebe o `Ator` em
vez de um texto "canal" que qualquer chamador forjaria; o canal é atributo do ator e vai no evento
do histórico (`gz.clinica.vinculo.evento.canal`) e na chave do clique duplo (`gz.clinica.ato`) —
não decide permissão.

**Sem `__eq__`/`__hash__` próprios** (a mesma razão da `MARCA`, `gz_marcas.py`): o motor põe o
ator no contexto (`gz_motor_ator`) para o evento saber o canal, e o `Environment` reaproveita um
ambiente cujo contexto seja IGUAL ao pedido. Com a igualdade por identidade, o contexto do cliente
nunca é confundido com o do servidor.
"""

#: os tipos de ator (quem pede)
TIPOS = ("interno", "balcao", "publico", "termo", "sistema")
#: os canais (de onde veio; vão no evento e na chave)
CANAIS = ("backend", "balcao", "site", "portal", "extensao", "mcp", "termo", "rotina",
          "migracao", "teste")


class Ator:
    """Quem pede a ação ao motor de família. Construa pelos métodos de classe."""

    __slots__ = ("tipo", "usuario", "unidades", "escopo", "acoes", "contrato", "rotina", "canal")

    def __init__(self, tipo, usuario, canal, unidades=None, escopo=None, acoes=None,
                 contrato=None, rotina=None):
        if tipo not in TIPOS:
            raise ValueError("tipo de ator desconhecido: %r" % (tipo,))
        if canal not in CANAIS:
            raise ValueError("canal desconhecido: %r" % (canal,))
        self.tipo = tipo
        self.usuario = usuario            # res.users
        self.canal = canal
        self.unidades = unidades          # res.company (as unidades em que o ator age)
        self.escopo = escopo              # público: o res.partner titular da prova
        self.acoes = tuple(acoes or ())   # público: as ações que a prova permite
        self.contrato = contrato          # termo: o gz.contrato assinado
        self.rotina = rotina              # sistema: o nome da rotina/migração/teste

    def __repr__(self):
        return "<Ator %s/%s uid=%s>" % (self.tipo, self.canal,
                                        self.usuario.id if self.usuario else None)

    # ── construtores ──────────────────────────────────────────────────────────────────────
    @classmethod
    def interno(cls, usuario, canal="backend"):
        """Usuário interno do Odoo (recepção, gestor, administrador). As unidades são as do
        usuário (`company_ids`)."""
        return cls("interno", usuario, canal, unidades=usuario.company_ids)

    @classmethod
    def balcao(cls, usuario, unidades):
        """O usuário da Gestão de Contratos (`gz_portal_recepcao`): as unidades vêm do balcão."""
        return cls("balcao", usuario, "balcao", unidades=unidades)

    @classmethod
    def publico(cls, env, prova, canal):
        """Site, portal, link: SÓ a prova. O titular (o escopo) e as ações permitidas SAEM DELA
        (REV-1), pelo despacho `_gz_motor_prova` — nunca do pedido HTTP. Prova inválida: ator sem
        escopo (toda chamada responde `nao_encontrado`)."""
        achado = env["gz.clinica.familia"]._gz_motor_prova(prova, canal) or {}
        titular = env["res.partner"].browse(achado.get("titular_id") or [])
        return cls("publico", env.user, canal, escopo=titular.exists(),
                   acoes=achado.get("acoes") or ())

    @classmethod
    def termo(cls, contrato):
        """O termo (`gz.contrato`) assinado que dispara o efeito."""
        return cls("termo", contrato.env.user, "termo", contrato=contrato)

    @classmethod
    def sistema(cls, env, rotina):
        """Rotina, migração ("migracao:19.0.x") ou a fábrica de testes ("teste")."""
        canal = "teste" if rotina == "teste" else (
            "migracao" if str(rotina).startswith("migracao") else "rotina")
        return cls("sistema", env.user, canal, rotina=rotina)
