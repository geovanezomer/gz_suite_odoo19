# -*- coding: utf-8 -*-
"""As janelas "O que vai acontecer" das ações sensíveis do convênio (S1, S4, D9) e do falecimento
(S9) — onda 2 do ciclo do contrato, tarefa O2F (24/11/2026).

Assistentes finos: o texto vem do servidor (`gz_previa_confirmacao`, `gz_previa_falecimento`, em
`models/vinculo_confirmacao.py`) e "Sim, prosseguir" chama o caminho de sempre do modelo, que
confere tudo de novo. "Não" (special="cancel") fecha sem gravar."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.familia_ator import Ator


#: obra ARQ F3: a ação da janela → o pedido ao motor de família ("volta", o "Incluir de novo", não
#: passa pelo motor: o desenho o tira — quem saiu entra por "Incluir dependente", decisão 5)
ACAO_DO_MOTOR = {"saida": ("excluir", {}), "obito": ("cancelar", {"falecimento": True})}


class GzClinicaVinculoConfirmarWizard(models.TransientModel):
    _name = "gz.clinica.vinculo.confirmar.wizard"
    _inherit = ["gz.clinica.familia.janela"]
    _description = "Convênio: o que vai acontecer (confirmar)"

    vinculo_id = fields.Many2one("gz.clinica.paciente.convenio", "Vínculo", required=True,
                                 readonly=True, ondelete="cascade")
    acao = fields.Selection([("saida", "Tirar do contrato"), ("volta", "Incluir de novo"),
                             ("obito", "Cancelar por falecimento")],
                            required=True, readonly=True)
    texto = fields.Text("O que vai acontecer", compute="_compute_texto")
    erro = fields.Text("Não é possível", compute="_compute_texto")
    motivo = fields.Char(
        "Motivo", help="Fica no histórico do vínculo (o evento de saída ou de cancelamento).")
    # Decisão 7 do dono (15/12, F3 etapa 3c): a isenção da multa de quem sai é do GESTOR, aqui no
    # backend (o balcão só tem usuários portal). Quem pode e o motivo obrigatório: o motor
    # (`_gz_pode_isentar_multa`, a recusa `isencao_sem_motivo`); a janela só mostra e repassa.
    isentar_multa = fields.Boolean(
        "Isentar a multa (gestor)",
        help="O gestor isenta a multa de quem sai. O motivo é obrigatório e vai ao termo e ao "
             "histórico.")
    isentar_motivo = fields.Char(
        "Motivo da isenção", help="Obrigatório para isentar: vai ao termo e ao histórico.")
    gz_pode_isentar_multa = fields.Boolean(
        compute="_compute_gz_pode_isentar_multa",
        help="Quem abriu a janela pode isentar a multa (a regra do motor de família).")

    @api.model
    def _gz_motor_dependencias(self):
        return ["vinculo_id", "acao", "isentar_multa", "isentar_motivo"]

    @api.depends("acao")
    @api.depends_context("uid")
    def _compute_gz_pode_isentar_multa(self):
        pode = self.env["gz.clinica.familia"]._gz_pode_isentar_multa(
            Ator.interno(self.env.user))
        for wiz in self:
            wiz.gz_pode_isentar_multa = pode and wiz.acao == "saida"

    def _gz_motor_pedido(self):
        acao, dados = ACAO_DO_MOTOR.get(self.acao, (None, None))
        if not (acao and self.vinculo_id):
            return None, None, None
        dados = dict(dados, motivo=self.motivo or "")
        if self.acao == "saida" and self.isentar_multa:
            # o `excluir` do motor com `isentar` (o motivo): o motor confere quem pode e o motivo
            dados["isentar"] = " ".join((self.isentar_motivo or "").split())
        return acao, self.vinculo_id, dados

    @api.depends("vinculo_id", "acao", "isentar_multa", "isentar_motivo")
    def _compute_texto(self):
        for wiz in self:
            wiz.texto = wiz.erro = False
            if not wiz.vinculo_id or not wiz.acao:
                continue
            previa = wiz._gz_motor_previa()
            if previa is not None:      # o motor de família (obra ARQ F3)
                linhas = previa["frases"] if previa["pode"] else []
                erro = (previa["recusa"] or {}).get("texto") or ""
            else:
                legado = wiz.vinculo_id.gz_previa_confirmacao(wiz.acao)
                linhas, erro = legado["linhas"], legado["erro"]
            wiz.texto = "\n".join("• %s" % linha for linha in linhas) or False
            wiz.erro = erro or False

    def action_sim(self):
        """"Sim, prosseguir": o motor de família (Tirar do contrato, Cancelar por falecimento) com
        a versão que a janela mostrou; "Incluir de novo", o caminho de sempre do modelo."""
        self.ensure_one()
        if self.acao in ACAO_DO_MOTOR:
            resultado = self._gz_motor_efetivar()
            if self.acao == "saida" and resultado["termo_ids"]:
                # Q57: abre o termo de exclusão gerado (imprimir / enviar ao titular)
                termo = self.env["gz.contrato"].browse(resultado["termo_ids"][0])
                return {"type": "ir.actions.act_window", "res_model": termo._name,
                        "res_id": termo.id, "view_mode": "form", "target": "current"}
        elif self.acao == "volta":
            self.vinculo_id.gz_incluir_de_novo()
        else:
            raise UserError(_("Ação desconhecida."))
        return {"type": "ir.actions.act_window_close"}


class GzClinicaFalecimentoConfirmarWizard(models.TransientModel):
    _name = "gz.clinica.falecimento.confirmar.wizard"
    _description = "Confirmar falecimento: o que vai acontecer"

    partner_id = fields.Many2one("res.partner", "Pessoa", required=True, readonly=True,
                                 ondelete="cascade")
    texto = fields.Text("O que vai acontecer", compute="_compute_texto")

    @api.depends("partner_id")
    def _compute_texto(self):
        for wiz in self:
            wiz.texto = "\n".join(
                "• %s" % linha for linha in wiz.partner_id.gz_previa_falecimento()) \
                if wiz.partner_id else False

    def action_sim(self):
        """"Sim, prosseguir": o "Confirmar falecimento" de sempre (o papel conferido lá)."""
        self.ensure_one()
        self.partner_id.action_gz_confirmar_falecimento()
        return {"type": "ir.actions.act_window_close"}


class GzClinicaFalecimentoWizardPrevia(models.TransientModel):
    """S9 também no "Registrar falecimento" do gestor (registra E confirma): a mesma janela."""
    _inherit = "gz.clinica.falecimento.wizard"

    texto = fields.Text("O que vai acontecer", compute="_compute_texto")

    @api.depends("partner_id")
    def _compute_texto(self):
        for wiz in self:
            wiz.texto = "\n".join(
                "• %s" % linha for linha in wiz.partner_id.gz_previa_falecimento()) \
                if wiz.partner_id else False
