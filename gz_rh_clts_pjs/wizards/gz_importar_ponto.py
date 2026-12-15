# -*- coding: utf-8 -*-
"""Importa as batidas do PontoWeb num período."""
from odoo import _, fields, models


class GzImportarPonto(models.TransientModel):
    _name = "gz.importar.ponto.wizard"
    _description = "Importar batidas do PontoWeb"

    data_inicio = fields.Date(
        string="De", required=True,
        default=lambda s: fields.Date.today().replace(day=1))
    data_fim = fields.Date(
        string="Até", required=True,
        default=lambda s: fields.Date.today())
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda s: s.env.company,
        help="Cada empresa tem seu banco no PontoWeb. Importar na "
             "empresa errada traria as batidas de outra unidade.")

    def action_testar(self):
        self.ensure_one()
        return self.env["gz.ponto.fechamento"].gz_testar_conexao()

    def action_importar(self):
        """Importa batidas E afastamentos.

        Os dois juntos, e é decisão: importar batida sem afastamento
        faz o dia de férias entrar como falta. Quem clica em
        "Importar" espera o mês correto, não metade dele.
        """
        self.ensure_one()
        Fech = self.env["gz.ponto.fechamento"]
        r = Fech.gz_importar_pontoweb(
            self.data_inicio, self.data_fim, self.company_id.id)
        msg = _("%(c)s batida(s) importada(s). %(p)s já existiam.") % {
            "c": r["criadas"], "p": r["puladas"]}

        # Afastamentos: falha aqui não perde as batidas já gravadas.
        try:
            a = Fech.gz_importar_afastamentos(
                self.data_inicio, self.data_fim, self.company_id.id)
            if a["criados"] or a["pulados"]:
                msg += _("\n%(c)s afastamento(s) importado(s) "
                         "(férias, atestado). %(p)s já existiam.") % {
                    "c": a["criados"], "p": a["pulados"]}
            if a["sem_funcionario"]:
                msg += _("\n%s afastamento(s) sem funcionário "
                         "correspondente.") % a["sem_funcionario"]
        except Exception as exc:  # noqa: BLE001
            msg += _("\n\nAtenção: os afastamentos NÃO foram "
                     "importados (%s). Férias e atestados vão contar "
                     "como falta até você importá-los ou lançá-los "
                     "à mão.") % str(exc)[:120]
        if r["sem_cadastro"]:
            # Documento sem funcionário NÃO é erro da API — é cadastro
            # faltando aqui. Dizer QUAIS documentos é o que permite
            # corrigir; "alguns não foram encontrados" não ajuda.
            msg += _("\n\n%(n)s documento(s) sem funcionário "
                     "correspondente: %(l)s") % {
                "n": len(r["sem_cadastro"]),
                "l": ", ".join(r["sem_cadastro"][:8])}
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Importação do ponto"),
                "message": msg,
                "type": "warning" if r["sem_cadastro"] else "success",
                "sticky": bool(r["sem_cadastro"]),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
