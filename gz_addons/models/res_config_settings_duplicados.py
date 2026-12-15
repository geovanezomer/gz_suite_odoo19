# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Configurações da detecção de contatos duplicados.

A peça que faltava para ligar uma funcionalidade inteira.

O res_partner_duplicados.py — 351 linhas, com normalização de documento,
e-mail, telefone e nome, verificação no create, no write e dentro do
próprio lote de importação — estava pronto e lia toda a configuração de
ir.config_parameter. A view de Configurações também estava escrita,
referenciando oito campos de res.config.settings.

Esses oito campos nunca foram criados. Sem eles a view quebraria ao
abrir, então nem o model nem as views foram declarados no manifest — e
a funcionalidade ficou inerte, invisível, sem gerar erro nenhum.

Encontrado pela varredura de arquivos não declarados, feita durante a
consolidação de módulos.

Por que config_parameter e não campo em res.company
---------------------------------------------------
A verificação de duplicidade é comportamento do sistema, não dado de
empresa: numa base multiempresa, permitir regras diferentes por empresa
criaria o caso em que o mesmo CPF é duplicado numa e não noutra. O
parâmetro global evita essa incoerência. Quem precisa de recorte por
empresa tem o gz_dup_por_empresa, que muda o ESCOPO da busca, não a
regra.
"""
from odoo import _, api, fields, models

PREFIXO = "gz_addons."


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    gz_dup_ativo = fields.Boolean(
        string="Verificar contatos duplicados",
        config_parameter=PREFIXO + "dup_ativo",
        help="Compara CPF/CNPJ, e-mail, telefone e nome de forma "
             "normalizada — ignora pontuação, acentos, maiúsculas e o "
             "formato do telefone.",
    )
    gz_dup_modo = fields.Selection(
        [("aviso", "Avisar quem está cadastrando"),
         ("bloquear", "Bloquear o cadastro")],
        string="Ao encontrar duplicidade",
        default="aviso",
        config_parameter=PREFIXO + "dup_modo",
        help="Aviso aparece no formulário e não impede salvar. Bloqueio "
             "impede a criação, inclusive por importação de planilha.\n\n"
             "Comece em Aviso: bloqueio numa base com duplicidades "
             "antigas trava o operador em cadastros legítimos.",
    )

    # ── Quais chaves comparar ──────────────────────────────────────────
    #
    # O model lê uma lista em 'dup_chaves'. A tela expõe três booleanos,
    # que são mais claros para quem configura, e o compute os traduz para
    # a lista. Um inverse grava; sem ele o config_parameter não persiste.
    gz_dup_por_doc = fields.Boolean(
        string="CPF/CNPJ", default=True,
        compute="_compute_gz_dup_chaves", inverse="_inverse_gz_dup_chaves",
        readonly=False, store=False)
    gz_dup_por_email = fields.Boolean(
        string="E-mail", default=True,
        compute="_compute_gz_dup_chaves", inverse="_inverse_gz_dup_chaves",
        readonly=False, store=False)
    gz_dup_por_fone = fields.Boolean(
        string="Telefone", default=True,
        compute="_compute_gz_dup_chaves", inverse="_inverse_gz_dup_chaves",
        readonly=False, store=False)
    gz_dup_chaves = fields.Char(
        config_parameter=PREFIXO + "dup_chaves",
        help="Lista interna, derivada das três opções acima.")

    gz_dup_incluir_arquivados = fields.Boolean(
        string="Comparar também com contatos arquivados",
        config_parameter=PREFIXO + "dup_incluir_arquivados",
        help="Contato arquivado costuma ser justamente a duplicata que "
             "alguém já resolveu. Ligado, o sistema avisa antes de "
             "recriá-la.",
    )
    gz_dup_ignorar_filhos = fields.Boolean(
        string="Ignorar contatos filhos (endereços de entrega, contatos "
               "de empresa)",
        default=True,
        config_parameter=PREFIXO + "dup_ignorar_filhos",
        help="Endereços e contatos de uma mesma empresa repetem telefone "
             "e e-mail com frequência, e isso é normal. Desligue só se "
             "quiser rigor máximo.",
    )
    gz_dup_por_empresa = fields.Boolean(
        string="Comparar apenas dentro da mesma empresa",
        config_parameter=PREFIXO + "dup_por_empresa",
        help="Em base multiempresa, permite que o mesmo contato exista "
             "em empresas diferentes.",
    )

    # ------------------------------------------------------------------
    # Booleanos ↔ lista de chaves
    # ------------------------------------------------------------------
    @api.depends("gz_dup_chaves")
    def _compute_gz_dup_chaves(self):
        for reg in self:
            atual = reg.gz_dup_chaves
            if atual is None:
                # Primeira abertura da tela: o parâmetro ainda não existe
                # e o default do model é comparar as três.
                atual = "gz_doc_norm,gz_email_norm,gz_fone_norm"
            chaves = {c.strip() for c in (atual or "").split(",") if c.strip()}
            reg.gz_dup_por_doc = "gz_doc_norm" in chaves
            reg.gz_dup_por_email = "gz_email_norm" in chaves
            reg.gz_dup_por_fone = "gz_fone_norm" in chaves

    def _inverse_gz_dup_chaves(self):
        for reg in self:
            chaves = []
            if reg.gz_dup_por_doc:
                chaves.append("gz_doc_norm")
            if reg.gz_dup_por_email:
                chaves.append("gz_email_norm")
            if reg.gz_dup_por_fone:
                chaves.append("gz_fone_norm")
            reg.gz_dup_chaves = ",".join(chaves)

    # ------------------------------------------------------------------
    # Atalho para a auditoria
    # ------------------------------------------------------------------
    def action_gz_listar_duplicados(self):
        """Botão "Auditar base existente" da tela de Configurações.

        A verificação impede duplicidades NOVAS; não resolve as que já
        estão cadastradas. Sem este atalho, ligar a opção deixaria o
        operador com a impressão de base limpa enquanto as antigas
        continuam lá.
        """
        self.ensure_one()
        return self.env["res.partner"].action_gz_listar_duplicados()
