# -*- coding: utf-8 -*-
"""O que falta configurar — o ponto único da suíte (B2 0811r: UX-3 = CLI-6 = ARQ-4, PRD-7).

Antes a lista só existia pela ferramenta MCP `configuracao_pendente`, com a regra presa no gz_mcp
(que é só gateway). O dono de uma unidade nova não via na tela o que impede operar.

Agora:

* ``res.company._gz_pendencias()`` é o ponto de contribuição. Cada módulo soma as verificações
  do assunto que é dele (fiscal no gz_emissao_notas_focus; diários, produtos, impostos e comissão
  no gz_financeiro_br; clínica no gz_clinica; profissional PJ no gz_addons) com
  ``_gz_pendencias_somar``, que isola a falha (``gz.extensivel._gz_contribuir``) e, quando uma
  verificação quebra, põe na lista um item dizendo o que não deu para conferir — log não é aviso.
* A tela "O que falta configurar" (``gz.configuracao.pendencia``) lista por unidade e para as
  cinco, "impede" antes de "atrapalha", com o atalho para onde se configura.
* A ferramenta MCP passa a só ler o mesmo ponto.

Cada item é um dicionário::

    {"chave": "fiscal.focus_token",     # estável, identifica o item
     "area": "Fiscal",                  # agrupa na tela (e na resposta do MCP)
     "texto": "Sem token da Focus…",    # o que falta, dito ao dono
     "onde": "Configurações → …",       # o caminho de menu (o MCP devolve este texto)
     "gravidade": "impede",             # "impede" (não opera) ou "atrapalha"
     "acao": "base.action_res_company_form",  # atalho (xmlid de ação), opcional
     "sequencia": 20}                   # ordem entre os módulos (a do MCP de antes)
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

GRAVIDADES = [("impede", "Impede operar"), ("atrapalha", "Atrapalha")]


class ResCompanyPendencias(models.Model):
    _inherit = "res.company"

    gz_pendencias_total = fields.Integer(
        "Pendências de configuração", compute="_compute_gz_pendencias",
        groups="base.group_system")
    gz_pendencias_impedem = fields.Integer(
        "Pendências que impedem operar", compute="_compute_gz_pendencias",
        groups="base.group_system")

    # ── o ponto ──────────────────────────────────────────────────────

    def _gz_pendencias(self):
        """Ponto de extensão: o que falta configurar NESTA empresa (lista de itens; ver o
        docstring do arquivo). Quem estende::

            def _gz_pendencias(self):
                return self._gz_pendencias_somar(
                    super()._gz_pendencias(), self._gz_pendencias_do_x, "verificações do X")
        """
        self.ensure_one()
        return []

    @api.model
    def _gz_pendencia(self, chave, area, texto, onde, gravidade="impede", acao=None,
                      sequencia=100):
        """Monta um item no formato do ponto."""
        return {"chave": chave, "area": area, "texto": texto, "onde": onde,
                "gravidade": gravidade, "acao": acao, "sequencia": sequencia}

    def _gz_pendencias_somar(self, base, funcao, descricao):
        """Soma a contribuição de um módulo isolando a falha.

        Se ``funcao`` quebrar, ``base`` volta intacta (``_gz_contribuir``) e ganha um item
        "Não deu para verificar: <descricao>" — numa lista de implantação, verificação que some
        calada é pior que a falta dela.
        """
        somou = []

        def combinar(anterior, extra):
            somou.append(True)
            return anterior + list(extra)

        resultado = self.env["gz.extensivel"]._gz_contribuir(
            base, lambda: list(funcao() or []), descricao=descricao, combinar=combinar)
        if somou:
            return resultado
        return list(base) + [self._gz_pendencia(
            "sistema.verificacao_falhou", _("Sistema"),
            _("Não deu para verificar: %s (o detalhe está no log do servidor)", descricao),
            _("Avise o suporte"), "atrapalha", sequencia=1000)]

    def _gz_pendencias_lista(self):
        """O ponto, na ordem das verificações (``sequencia``; empate = ordem de chegada)."""
        self.ensure_one()
        return sorted(self._gz_pendencias() or [], key=lambda p: p.get("sequencia", 100))

    # ── a faixa no cadastro da empresa ───────────────────────────────

    def _compute_gz_pendencias(self):
        for empresa in self:
            itens = empresa._gz_pendencias_lista() if empresa.id else []
            empresa.gz_pendencias_total = len(itens)
            empresa.gz_pendencias_impedem = len(
                [p for p in itens if p["gravidade"] == "impede"])

    # ── a tela ───────────────────────────────────────────────────────

    def action_gz_pendencias(self):
        """O que falta nesta(s) unidade(s) (botão na empresa)."""
        return self.env["gz.configuracao.pendencia"]._gz_abrir(self)

    @api.model
    def _gz_abrir_pendencias(self):
        """As unidades de quem abre (as cinco), como a ferramenta MCP no modo consolidado."""
        return self.env["gz.configuracao.pendencia"]._gz_abrir(self.env.user.company_ids)


class GzConfiguracaoPendencia(models.TransientModel):
    """Uma linha da tela "O que falta configurar".

    Transitória de propósito: a lista é calculada na hora (as verificações leem a configuração
    viva), não há o que guardar. Cada abertura gera as linhas de quem abriu.
    """
    _name = "gz.configuracao.pendencia"
    _description = "O que falta configurar"
    _order = "company_id, prioridade, sequencia, id"
    _rec_name = "texto"

    company_id = fields.Many2one("res.company", "Unidade", readonly=True)
    area = fields.Char("Área", readonly=True)
    texto = fields.Char("O que falta", readonly=True)
    onde = fields.Char("Onde configurar", readonly=True)
    gravidade = fields.Selection(GRAVIDADES, "Gravidade", readonly=True)
    prioridade = fields.Integer(readonly=True)  # 1 = impede, 2 = atrapalha (ordena a lista)
    sequencia = fields.Integer(readonly=True)
    acao = fields.Char("Atalho", readonly=True)  # xmlid da ação

    @api.model
    def _gz_abrir(self, empresas):
        """Gera as linhas das ``empresas`` e devolve a lista.

        As verificações rodam com ``sudo()`` na EMPRESA (domínio = a unidade): o gestor não tem
        direito de ler diário, imposto ou o token da Focus, e sem isso a verificação quebraria e
        a unidade pareceria pronta. A lista só traz o que falta (textos de configuração, sem
        dado de pessoa). Quem pode abrir é quem tem acesso a este modelo (administrador; o
        gz_clinica dá ao gestor).
        """
        self.check_access("create")
        valores = []
        for empresa in empresas:
            for item in empresa.sudo()._gz_pendencias_lista():
                valores.append({
                    "company_id": empresa.id,
                    "area": item.get("area"),
                    "texto": item.get("texto"),
                    "onde": item.get("onde"),
                    "gravidade": item.get("gravidade"),
                    "prioridade": 1 if item.get("gravidade") == "impede" else 2,
                    "sequencia": item.get("sequencia", 100),
                    "acao": item.get("acao") or False,
                })
        linhas = self.create(valores)
        por_unidade = len(empresas) == 1
        return {
            "type": "ir.actions.act_window",
            "name": (_("O que falta configurar — %s", empresas.name) if por_unidade
                     else _("O que falta configurar")),
            "res_model": self._name,
            "view_mode": "list",
            "views": [(self.env.ref("gz_base.gz_configuracao_pendencia_list").id, "list")],
            "search_view_id": self.env.ref("gz_base.gz_configuracao_pendencia_search").id,
            "domain": [("id", "in", linhas.ids)],
            "context": {"create": False, "delete": False,
                        **({} if por_unidade else {"search_default_por_unidade": 1})},
            "help": _(
                '<p class="o_view_nocontent_smiling_face">Nada falta configurar</p>'
                "<p>Tudo o que os aplicativos instalados pedem está configurado nas unidades "
                "abertas. Unidade que não aparece aqui está pronta para operar.</p>"),
        }

    def action_gz_abrir(self):
        """O atalho: abre onde se configura. A empresa abre no cadastro DA LINHA (não na ativa)."""
        self.ensure_one()
        registro = self.env.ref(self.acao, raise_if_not_found=False) if self.acao else None
        if not registro or not registro._name.startswith("ir.actions."):
            raise UserError(_("Abra pelo menu: %s", self.onde))
        acao = registro._get_action_dict()
        if acao.get("res_model") == "res.company":
            acao.update({"res_id": self.company_id.id, "view_mode": "form",
                         "views": [(False, "form")], "target": "current"})
        return acao
