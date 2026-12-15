# -*- coding: utf-8 -*-
"""A porta única da Gestão de Contratos (guia §3, item 2; parecer 07 §6.2; parecer 06 §6.2).

Toda rota sob /recepcao/contratos passa por aqui ANTES de qualquer `sudo` (o decorador `porta` de
`controllers/area.py`). O **Ator** é lido do banco a cada requisição:

* **quem**: `env.user` ativo, PORTAL e com o grupo da área (`res.users._gz_rc_eh_recepcao`). Ser
  portal não basta (o cadastro livre cria portal para qualquer pessoa); interno com o grupo é
  impossível (o núcleo recusa). Falhou: o MESMO 404 neutro, exista o pedido ou não;
* **unidades permitidas**: as `company_ids` do usuário com a chave "Gestão de Contratos ligada" —
  nunca o contexto do cliente (`allowed_company_ids`, que o RPC deixa escolher), nunca parâmetro;
* **unidade escolhida**: a da sessão, se ainda for uma das permitidas; com uma só permitida, ela.
  Tiraram a unidade do usuário com a sessão aberta: a próxima requisição já não a vê.

Os registros são lidos SEMPRE pelo pedido, com `search` e o domínio da unidade e do estado —
nunca `browse(id)` vindo da requisição seguido de leitura. Em `sudo` a regra por empresa não vale:
o domínio explícito é o limite. O contexto é limpo: só a unidade (`with_company` +
`allowed_company_ids`), como pede a FR0 (§0: há fallback para `env.company` no caminho do termo).
"""
from odoo import api, models
from odoo.fields import Domain

from odoo.addons.gz_clinica_adesao.models.edicao import ESTADOS_ABERTOS

#: os estados do pedido que a área mostra numa ficha (a conferência e o "Esperando")
ESTADOS_DA_FICHA = ESTADOS_ABERTOS
#: os encerrados (Resolvidos, só o histórico)
ESTADOS_RESOLVIDOS = ("concluida", "cancelada")


class Ator:
    """Quem está na área agora: o usuário, as unidades permitidas e a escolhida (pode ser vazia
    quando há mais de uma e nenhuma foi escolhida)."""

    __slots__ = ("usuario", "unidades", "unidade")

    def __init__(self, usuario, unidades, unidade):
        self.usuario = usuario
        self.unidades = unidades
        self.unidade = unidade

    def __repr__(self):
        return "<Ator %s unidade=%s de %s>" % (self.usuario.id, self.unidade.id,
                                                self.unidades.ids)


class GzRecepcaoPorta(models.AbstractModel):
    _name = "gz.recepcao.porta"
    _description = "Gestão de Contratos: a porta única do servidor"

    @api.model
    def _gz_ator(self, unidade_sessao=None):
        """O Ator desta requisição, ou None (não é da área). `unidade_sessao`: o id guardado na
        sessão (só preferência: vale se ainda for uma das permitidas)."""
        usuario = self.env.user
        if not usuario or not usuario._gz_rc_eh_recepcao():
            return None
        unidades = usuario.sudo().company_ids.filtered("gz_rc_ligada").sorted(
            lambda empresa: (empresa._gz_adesao_nome_unidade() or "").lower())
        escolhida = unidades.filtered(lambda empresa: empresa.id == unidade_sessao) \
            if isinstance(unidade_sessao, int) else unidades.browse()
        if not escolhida and len(unidades) == 1:
            escolhida = unidades
        return Ator(usuario, unidades, escolhida[:1])

    @api.model
    def _gz_ambiente(self, unidade):
        """O ambiente das leituras da área: `sudo`, só a unidade, nada do contexto do cliente."""
        idioma = self.env.context.get("lang") or self.env.user.sudo().lang or "pt_BR"
        if idioma not in dict(self.env["res.lang"].get_installed()):
            idioma = "en_US"
        return self.env(context={"lang": idioma,
                                 "tz": unidade.partner_id.tz or "America/Sao_Paulo",
                                 "allowed_company_ids": [unidade.id]}, su=True)

    @api.model
    def _gz_pedido(self, ator, pedido_id, estados=ESTADOS_DA_FICHA):
        """O pedido `pedido_id` DA UNIDADE escolhida, num dos `estados` — ou vazio. Pedido sem
        unidade (`company_id` vazio: o campo não é obrigatório) nunca é de nenhuma recepção."""
        env = self._gz_ambiente(ator.unidade)
        Adesao = env["gz.clinica.adesao"]
        if not ator.unidade or not isinstance(pedido_id, int):
            return Adesao.browse()
        return Adesao.search(Domain("id", "=", pedido_id)
                             & Domain("company_id", "=", ator.unidade.id)
                             & Domain("estado", "in", list(estados)), limit=1)

    @api.model
    def _gz_pedido_historico(self, ator, pedido_id):
        """O pedido da gaveta "Histórico e notas": aberto (a ficha) ou da aba "Resolvidos" (30 dias)
        — o mesmo domínio da aba, nunca o pedido resolvido mais antigo nem o de outra unidade."""
        aberto = self._gz_pedido(ator, pedido_id)
        if aberto or not ator.unidade or not isinstance(pedido_id, int):
            return aberto
        env = self._gz_ambiente(ator.unidade)
        return env["gz.clinica.adesao"].search(
            Domain("id", "=", pedido_id)
            & env["gz.recepcao.consulta"]._gz_dominio_aba(ator.unidade, "resolvidos"), limit=1)
