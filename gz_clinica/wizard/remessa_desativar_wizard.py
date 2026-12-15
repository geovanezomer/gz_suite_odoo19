# -*- coding: utf-8 -*-
"""S7 (plano do ciclo do contrato, 2011): "Desativar convênio" da remessa pede confirmação.

Antes, o botão da linha cancelava direto: multa e cascata dos dependentes. Agora ele abre esta
janela, "O que vai acontecer", com as frases da conta (quem sai, a multa, a competência da linha ×
o início do contrato atual). "Sim, prosseguir" executa EXATAMENTE o caminho de sempre
(`action_gz_desativar_carteirinha`: mesma regra, mesmo papel — o gestor); "Não" fecha sem gravar.
A regra mora no modelo (a recusa da linha anterior ao contrato atual também está lá); o assistente
só mostra e chama."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


def _reais(valor):
    texto = "{:,.2f}".format(valor or 0.0)
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _mes_ano(competencia):
    """'2026-10' -> '10/2026' (o que não for AAAA-MM volta como veio)."""
    if competencia and len(competencia) == 7 and competencia[4] == "-":
        return "%s/%s" % (competencia[5:], competencia[:4])
    return competencia or "?"


class GzClinicaRemessaDesativarWizard(models.TransientModel):
    _name = "gz.clinica.remessa.desativar.wizard"
    _description = "Desativar convênio pela remessa: o que vai acontecer"

    linha_id = fields.Many2one("gz.clinica.convenio.remessa.linha", "Linha da remessa",
                               required=True, readonly=True, ondelete="cascade")
    acao_texto = fields.Text("O que vai acontecer", compute="_compute_texto")
    saem_texto = fields.Text("Quem sai junto", compute="_compute_texto")
    competencia_texto = fields.Text("Competência", compute="_compute_texto")
    anterior = fields.Boolean("Linha anterior ao contrato atual", compute="_compute_texto")

    @api.depends("linha_id")
    def _compute_texto(self):
        for rec in self:
            linha = rec.linha_id
            rec.acao_texto = rec.saem_texto = rec.competencia_texto = False
            rec.anterior = False
            if not linha or not linha.carteirinha_id:
                continue
            linha.check_access("read")
            Vinculo = self.env["gz.clinica.paciente.convenio"]
            cadastro = linha.carteirinha_id
            titular, inicio = linha._gz_contrato_atual(cadastro)
            anterior = linha._gz_anterior_ao_contrato(cadastro)[0]
            rec.anterior = anterior
            nome = cadastro.sudo().paciente_id.name
            if cadastro.tipo_titularidade == "titular" and cadastro.ativo:
                multa, meses = cadastro.gz_calcular_multa()
                if multa:
                    rec.acao_texto = _(
                        "Cancela o contrato de %(nome)s com multa de %(multa)s "
                        "(%(meses)s mês(es) restante(s) da permanência).",
                        nome=nome, multa=_reais(multa), meses=meses)
                else:
                    rec.acao_texto = _(
                        "Cancela o contrato de %(nome)s sem multa (dentro dos 7 dias da adesão, "
                        "sem permanência a cumprir ou plano sem multa).", nome=nome)
                deps = Vinculo._gz_vinculos_familia(
                    cadastro.paciente_id, cadastro.convenio_id).sudo().mapped("paciente_id.name")
                rec.saem_texto = (
                    _("Saem junto, com o titular: %s.") % ", ".join(deps) if deps
                    else _("Não há dependentes ativos na família."))
            else:
                titular_nome = cadastro.sudo().titular_id.name
                rec.acao_texto = _(
                    "Desativa só %(nome)s, dependente de %(titular)s. Não há multa.",
                    nome=nome, titular=titular_nome or "?")
                rec.saem_texto = _("O titular e os demais dependentes continuam no contrato.")
            if inicio:
                rec.competencia_texto = _(
                    "Competência da linha: %(comp)s. Contrato atual desde %(inicio)s.",
                    comp=_mes_ano(linha.remessa_id._gz_normalizar_competencia(linha.competencia)
                                  or linha.competencia),
                    inicio=_mes_ano(inicio.strftime("%Y-%m")))
            else:
                rec.competencia_texto = _(
                    "Competência da linha: %s.", _mes_ano(
                        linha.remessa_id._gz_normalizar_competencia(linha.competencia)
                        or linha.competencia))
            if anterior:
                rec.competencia_texto += " " + _(
                    "A linha é ANTERIOR ao contrato atual: é do contrato que já acabou. "
                    "Não é possível desativar o contrato novo por ela.")

    def action_sim(self):
        """"Sim, prosseguir": o caminho de sempre (papel conferido lá, antes do `sudo`)."""
        self.ensure_one()
        self.linha_id.check_access("write")
        if not self.linha_id.carteirinha_id:
            raise UserError(_("Esta linha não tem cadastro na clínica: não há o que desativar."))
        self.linha_id.action_gz_desativar_carteirinha()
        return {"type": "ir.actions.act_window_close"}
