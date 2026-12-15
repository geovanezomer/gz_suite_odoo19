# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Contadores e ações de documentos no contato.

O botão "Documentos" aparece no formulário do contato e abre uma view
kanban/list com todos os anexos daquele contato — mesmo os que foram
subidos pelo chatter, porque tudo é ir.attachment.
"""
from odoo import _, api, fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    gz_documento_count = fields.Integer(
        string="Documentos",
        compute="_compute_gz_documento_count",
        help="Total de documentos anexados ao contato.",
    )
    gz_documentos_vencidos_count = fields.Integer(
        string="Documentos vencidos",
        compute="_compute_gz_documento_count",
    )
    gz_documentos_faltando = fields.Char(
        string="Documentos obrigatórios pendentes",
        compute="_compute_gz_documentos_faltando",
        help="Lista de tipos obrigatórios que ainda não foram anexados.",
    )

    @api.depends()
    def _compute_gz_documento_count(self):
        """Contadores via _read_group — uma query só, N registros.

        ``@api.depends()`` vazio de propósito: não há campo relacional em
        res.partner apontando para os anexos (o vínculo é o par
        res_model/res_id em ir.attachment), então não existe dependência
        que o ORM possa rastrear. Vazio e não-armazenado significa
        recalcular a cada leitura, que é o comportamento desejado — e
        silencia o aviso de registry sobre compute sem depends.

        Diferente do módulo de referência que faz um search_count por
        linha (500 pacientes = 500 queries), aqui usamos read_group e
        contamos ambas as métricas em uma passada.
        """
        # Zera antes — read_group não retorna partners sem anexos
        for parceiro in self:
            parceiro.gz_documento_count = 0
            parceiro.gz_documentos_vencidos_count = 0

        if not self.ids:
            return

        # Total de anexos por parceiro
        total = self.env["ir.attachment"].sudo()._read_group(
            domain=[("res_model", "=", "res.partner"),
                    ("res_id", "in", self.ids)],
            groupby=["res_id"],
            aggregates=["__count"],
        )
        contagem = {res_id: n for res_id, n in total}

        # Vencidos por parceiro
        vencidos = self.env["ir.attachment"].sudo()._read_group(
            domain=[("res_model", "=", "res.partner"),
                    ("res_id", "in", self.ids),
                    ("gz_status_validade", "=", "vencido")],
            groupby=["res_id"],
            aggregates=["__count"],
        )
        contagem_vencidos = {res_id: n for res_id, n in vencidos}

        for parceiro in self:
            parceiro.gz_documento_count = contagem.get(parceiro.id, 0)
            parceiro.gz_documentos_vencidos_count = contagem_vencidos.get(parceiro.id, 0)

    @api.depends("is_company")
    def _compute_gz_documentos_faltando(self):
        """Lista os tipos obrigatórios ainda não enviados.

        Cruza os tipos marcados como 'obrigatório' (aplicáveis ao tipo
        do contato) com os anexos existentes. Só considera anexos com
        tipo_documento_id preenchido.
        """
        # DUAS buscas para o conjunto todo, não duas por parceiro.
        #
        # A versão anterior fazia, dentro do laço, um `search` de tipos
        # de documento e outro de anexos. Numa listagem de cem contatos
        # eram duzentas consultas — e compute roda a cada leitura, a
        # cada paginação.
        #
        # Os tipos obrigatórios não dependem do parceiro: dependem só de
        # ser pessoa física ou jurídica. Duas buscas resolvem os dois
        # casos, para qualquer número de contatos.
        self.gz_documentos_faltando = ""
        reais = self.filtered("id")
        if not reais:
            return

        Tipos = self.env["gz.tipo.documento"].sudo()
        por_natureza = {
            True: Tipos.search([("obrigatorio", "=", True),
                                ("aplica_a_pessoa_juridica", "=", True)]),
            False: Tipos.search([("obrigatorio", "=", True),
                                 ("aplica_a_pessoa_fisica", "=", True)]),
        }
        todos_os_tipos = por_natureza[True] | por_natureza[False]
        if not todos_os_tipos:
            return

        enviados = {}
        for anexo in self.env["ir.attachment"].sudo().search([
                ("res_model", "=", "res.partner"),
                ("res_id", "in", reais.ids),
                ("gz_tipo_documento_id", "in", todos_os_tipos.ids)]):
            enviados.setdefault(anexo.res_id, set()).add(
                anexo.gz_tipo_documento_id.id)

        for parceiro in reais:
            obrigatorios = por_natureza[bool(parceiro.is_company)]
            if not obrigatorios:
                continue
            ja = enviados.get(parceiro.id, set())
            faltando = obrigatorios.filtered(lambda t: t.id not in ja)
            parceiro.gz_documentos_faltando = ", ".join(
                faltando.mapped("name"))

    def action_gz_abrir_documentos(self):
        """Abre a view de documentos do contato.

        default_res_model/default_res_id no contexto pré-preenche o
        campo ao anexar novo, e permite subir arquivo direto pelo botão
        'Novo' — diferente do módulo de referência que travava create.
        """
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Documentos — %s", self.display_name),
            "res_model": "ir.attachment",
            "view_mode": "kanban,list,form",
            "domain": [("res_model", "=", "res.partner"),
                       ("res_id", "=", self.id)],
            "context": {
                "default_res_model": "res.partner",
                "default_res_id": self.id,
                "searchpanel_default_gz_status_validade": False,
            },
            "help": _(
                "<p class='o_view_nocontent_smiling_face'>Nenhum documento "
                "anexado ainda</p><p>Clique em 'Novo' para enviar. Se marcar "
                "o tipo (ex.: CPF, RG), o documento entra na base "
                "centralizada e o painel do paciente destaca pendências.</p>"
            ),
        }
