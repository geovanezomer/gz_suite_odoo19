# -*- coding: utf-8 -*-
"""Cancelar o contrato (com a prévia da multa) e transferir a titularidade.

Assistentes finos: a regra mora no vínculo (`vinculo_contrato.py`), para
valer também quando a remessa da cooperativa cancela sozinha.
"""
from odoo import _, api, fields, models

from odoo.addons.gz_clinica.models.vinculo_cancelamento_familia import (
    CHAVE_DESMARCAR, ESCOLHAS_CONSULTA, EscolhasConsultas)
from ..models.vinculo_transferencia import MOTIVOS_TRANSFERENCIA


class GzContratoCancelarWizard(models.TransientModel):
    _name = "gz.clinica.contrato.cancelar.wizard"
    _description = "Cancelar contrato do convênio"

    vinculo_id = fields.Many2one(
        "gz.clinica.paciente.convenio", required=True, readonly=True, help="Vínculo do titular — o contrato da família inteira.")
    data = fields.Date(default=lambda s: s._default_data(), required=True, help="Data do cancelamento. Define os meses restantes da permanência.")
    motivo = fields.Text(required=True, help="Fica no histórico do contrato de cada pessoa da família.")
    permanencia_ate = fields.Date(related="vinculo_id.gz_permanencia_ate", help="Fim da permanência mínima da família.")
    aceite_estado = fields.Selection(
        related="vinculo_id.aceite_estado",
        help="Sem aceite registrado, a multa não é cobrada.")
    multa = fields.Monetary(compute="_compute_multa", help="Valor da saída antecipada pelo plano. Gera fatura separada — nunca na conta de energia.")
    meses_restantes = fields.Integer(compute="_compute_multa", help="Meses que faltavam para cumprir a permanência.")
    currency_id = fields.Many2one(
        "res.currency", default=lambda s: s.env.company.currency_id)
    reajuste_id = fields.Many2one(
        "gz.clinica.reajuste", compute="_compute_reajuste",
        help="Reajuste programado cuja janela de saída sem multa está aberta.")
    reajuste_aviso = fields.Char(compute="_compute_reajuste", help='Aviso do reajuste programado.')
    isentar_multa = fields.Boolean(
        string="Saída sem multa",
        compute="_compute_isentar_multa", store=True, readonly=False,
        help="Marcado sozinho quando há reajuste programado e a data está "
             "dentro da janela de saída sem multa. Fora dela, isentar a multa "
             "é do gestor (a regra é conferida no contrato, não só aqui).")
    # C4 (SEG-3; D7 do dono): a caixa só é editável por quem pode isentar. A regra mora no
    # contrato (`gz_cancelar_contrato` → `_gz_conferir_isencao`): a tela só não oferece o que o
    # servidor recusaria.
    gz_pode_isentar = fields.Boolean(compute="_compute_gz_pode_isentar")
    # S2 (popup do dono, 24/11; O2A): "o que vai acontecer", calculado no SERVIDOR pela mesma conta
    # do cancelamento (`gz_previa_cancelamento`), antes do "Sim, prosseguir".
    gz_resumo = fields.Text(
        string="O que vai acontecer", compute="_compute_gz_resumo",
        help="Calculado pelo servidor: quem sai junto, a multa (ou por que não há), as consultas "
             "marcadas e o que estava aberto e será encerrado.")
    gz_abertos = fields.Text(string="Será encerrado", compute="_compute_gz_resumo")
    # D3: as consultas marcadas de quem perde o convênio — a escolha de cada uma
    consulta_linha_ids = fields.One2many(
        "gz.clinica.contrato.cancelar.consulta", "wizard_id", string="Consultas marcadas",
        compute="_compute_consulta_linha_ids", store=True, readonly=False,
        help="Perdem o convênio e continuam pacientes: a consulta fica como particular (o "
             "padrão) ou é desmarcada.")

    @api.model
    def _default_data(self):
        """R1 (obra ARQ F3, E2): o dia de hoje da UNIDADE do contrato, não o fuso do usuário."""
        vinculo = self.env["gz.clinica.paciente.convenio"].browse(
            self.env.context.get("default_vinculo_id") or [])
        return vinculo.exists()._gz_hoje_do_vinculo()

    @api.depends("vinculo_id", "data", "isentar_multa")
    def _compute_gz_resumo(self):
        for wiz in self:
            if not wiz.vinculo_id or not wiz.vinculo_id.ativo:
                wiz.gz_resumo = wiz.gz_abertos = False
                continue
            previa = wiz.vinculo_id.gz_previa_cancelamento(wiz.data, wiz.isentar_multa)
            wiz.gz_resumo = previa["texto"]
            wiz.gz_abertos = "\n".join(previa["abertos"]) or False

    @api.depends("vinculo_id")
    def _compute_consulta_linha_ids(self):
        for wiz in self:
            comandos = [fields.Command.clear()]
            if wiz.vinculo_id and wiz.vinculo_id.ativo:
                for consulta in wiz.vinculo_id._gz_consultas_da_saida():
                    comandos.append(fields.Command.create(
                        {"consulta_id": consulta.id, "escolha": "particular"}))
            wiz.consulta_linha_ids = comandos

    @api.depends("vinculo_id", "data")
    def _compute_reajuste(self):
        Reajuste = self.env["gz.clinica.reajuste"].sudo()
        for wiz in self:
            reajuste = Reajuste.gz_janela_sem_multa(
                wiz.vinculo_id.convenio_id, wiz.data) \
                if wiz.vinculo_id else Reajuste
            wiz.reajuste_id = reajuste
            wiz.reajuste_aviso = reajuste and _(
                "Há um reajuste programado para %s.") % \
                reajuste.vigencia.strftime("%d/%m/%Y")

    @api.depends_context("uid")
    def _compute_gz_pode_isentar(self):
        pode = self.env["gz.clinica.paciente.convenio"]._gz_pode_isentar()
        for wiz in self:
            wiz.gz_pode_isentar = pode

    @api.depends("vinculo_id", "data")
    def _compute_isentar_multa(self):
        Reajuste = self.env["gz.clinica.reajuste"].sudo()
        for wiz in self:
            wiz.isentar_multa = bool(Reajuste.gz_janela_sem_multa(
                wiz.vinculo_id.convenio_id, wiz.data)) \
                if wiz.vinculo_id else False

    @api.depends("vinculo_id", "data", "isentar_multa")
    def _compute_multa(self):
        for wiz in self:
            wiz.multa, wiz.meses_restantes = (0.0, 0) if wiz.isentar_multa \
                else (wiz.vinculo_id.gz_calcular_multa(wiz.data)
                      if wiz.vinculo_id else (0.0, 0))

    def action_confirmar(self):
        self.ensure_one()
        motivo = self.motivo
        if self.isentar_multa:
            motivo = "%s — %s" % (motivo, _(
                "multa isenta: discordância do reajuste")
                if self.reajuste_id else _("multa isenta por %s") % self.env.user.name)
        # D3: só valem as consultas que o SERVIDOR acha para este cancelamento (as linhas do
        # assistente são do cliente); a escolha vai à cascata pelo contexto do servidor
        validas = set(self.vinculo_id._gz_consultas_da_saida().ids)
        desmarcar = EscolhasConsultas(
            linha.consulta_id.id for linha in self.consulta_linha_ids
            if linha.escolha == "desmarcar" and linha.consulta_id.id in validas)
        self.vinculo_id.with_context(**{CHAVE_DESMARCAR: desmarcar}).gz_cancelar_contrato(
            motivo, self.data, isentar_multa=self.isentar_multa)
        return {"type": "ir.actions.act_window_close"}


class GzContratoCancelarConsulta(models.TransientModel):
    """D3: uma consulta marcada de quem perde o convênio, com a escolha (padrão: particular)."""
    _name = "gz.clinica.contrato.cancelar.consulta"
    _description = "Consulta marcada no cancelamento do contrato"
    _order = "data_hora, id"

    wizard_id = fields.Many2one("gz.clinica.contrato.cancelar.wizard", required=True,
                                ondelete="cascade")
    consulta_id = fields.Many2one("gz.clinica.consulta", string="Consulta", readonly=True)
    paciente_id = fields.Many2one(related="consulta_id.paciente_id", string="Paciente")
    data_hora = fields.Datetime(related="consulta_id.data_hora", string="Quando", store=True)
    escolha = fields.Selection(ESCOLHAS_CONSULTA, string="O que fazer", required=True,
                               default="particular",
                               help="Manter como particular (o padrão: sem o desconto do "
                                    "convênio) ou desmarcar.")


class GzContratoTransferirWizard(models.TransientModel):
    """Transferir a titularidade (O2B; C5, D7, S6). A regra mora no vínculo
    (`gz_transferir_titularidade`, `vinculo_transferencia.py`); aqui só a janela:

    * o gestor (ou o administrador) conclui — "Sim, prosseguir" depois de ler "o que vai acontecer",
      calculado no SERVIDOR (`gz_transferencia_previa`);
    * a recepção prepara — "Enviar ao gestor" grava o pedido "a conferir" (`gz.clinica.transferencia`)
      e a tarefa vai aos gestores da unidade;
    * aberto a partir de um pedido (`pedido_id`), os dados e os documentos são os do pedido."""
    _name = "gz.clinica.contrato.transferir.wizard"
    _description = "Transferir titularidade do convênio"

    vinculo_id = fields.Many2one(
        "gz.clinica.paciente.convenio", required=True, readonly=True, help="Vínculo do titular atual.")
    pedido_id = fields.Many2one(
        "gz.clinica.transferencia", readonly=True,
        help="O pedido preparado pela recepção que o gestor está concluindo.")
    titular_atual_id = fields.Many2one(
        related="vinculo_id.paciente_id", string="Titular atual", help="Quem deixa de ser titular.")
    novo_id = fields.Many2one(
        "gz.clinica.paciente.convenio", string="Novo titular",
        required=True,
        domain="[('titular_id', '=', titular_atual_id), ('ativo', '=', True)]", help="Dependente ativo que passa a responder pela família.")
    antigo_fica = fields.Selection([
        ("sai", "Sai do convênio (falecimento, saída da família)"),
        ("dependente", "Continua como dependente"),
    ], default="sai", required=True, string="O titular atual", help="Falecimento ou saída da família: sai. Separação amigável ou troca de responsável: pode continuar como dependente.")
    motivo_tipo = fields.Selection(
        MOTIVOS_TRANSFERENCIA, string="Motivo", required=True,
        help="Óbito: anexe a certidão. Separação: anexe a declaração. Outro: só o gestor, com o "
             "texto do porquê.")
    motivo = fields.Text(help="Fica no histórico de todos da família. Obrigatório no motivo "
                              "\"outro\".")
    prova = fields.Binary(string="Certidão / declaração",
                          help="Óbito: a certidão de óbito. Separação: a declaração de separação.")
    prova_nome = fields.Char()
    termo_novo = fields.Binary(
        string="Termo assinado pelo novo titular",
        help="O novo titular assina ANTES: o termo de adesão impresso, assinado e digitalizado. Ele "
             "vira o aceite do contrato (a permanência e a multa passam a ele).")
    termo_novo_nome = fields.Char()
    resumo = fields.Text(string="O que vai acontecer", compute="_compute_resumo",
                         help="Calculado pelo sistema, com a mesma regra da transferência.")
    gz_pode_transferir = fields.Boolean(compute="_compute_gz_pode_transferir")

    @api.depends_context("uid")
    def _compute_gz_pode_transferir(self):
        pode = self.env["gz.clinica.paciente.convenio"]._gz_pode_transferir()
        for wiz in self:
            wiz.gz_pode_transferir = pode

    @api.depends("vinculo_id", "novo_id", "antigo_fica")
    def _compute_resumo(self):
        for wiz in self:
            wiz.resumo = wiz.vinculo_id.gz_transferencia_previa(
                wiz.novo_id, wiz.antigo_fica)["texto"] \
                if wiz.vinculo_id and wiz.novo_id else False

    def action_confirmar(self):
        """"Sim, prosseguir" — só o gestor (a regra é do vínculo; aqui só não se oferece)."""
        self.ensure_one()
        if self.pedido_id:
            self.pedido_id._gz_concluir()
        else:
            self.vinculo_id.gz_transferir_titularidade(
                self.novo_id, self.antigo_fica, self.motivo, motivo_tipo=self.motivo_tipo,
                prova=self.prova, prova_nome=self.prova_nome, termo_novo=self.termo_novo,
                termo_novo_nome=self.termo_novo_nome)
        return {"type": "ir.actions.act_window_close"}

    def action_enviar_gestor(self):
        """A recepção prepara: o pedido fica "a conferir" e o gestor conclui."""
        self.ensure_one()
        self.env["gz.clinica.transferencia"]._gz_preparar(
            self.vinculo_id, self.novo_id, self.antigo_fica, self.motivo_tipo, self.motivo,
            self.prova, self.prova_nome, self.termo_novo, self.termo_novo_nome)
        return {"type": "ir.actions.act_window_close"}
