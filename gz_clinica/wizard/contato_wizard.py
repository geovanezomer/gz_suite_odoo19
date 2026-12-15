# -*- coding: utf-8 -*-
"""O "Atualizar contato" do backend (obra 0811, lote N1a): o gestor (ou o administrador) troca o
celular e/ou o e-mail de um titular pela MESMA porta da Gestão de Contratos
(`res.partner._gz_atualizar_contato`), em duas etapas:

1. confere o documento original com foto, digita o contato novo e toca "Enviar o código";
2. "Esperando a confirmação…": a pessoa abre a mensagem no PRÓPRIO celular e digita o código lá (a
   recepção nunca pede nem digita o código — veto `codigo_digitado_pela_recepcao`). "Ver se já
   confirmou" atualiza; "Reenviar" manda código e link novos; "Cancelar a troca" desiste.

É também a saída do gestor para a 2ª troca em 90 dias e para quem tem falecimento informado
(`so_gestor`), e o lugar onde o gestor TIRA o celular que não é mais da pessoa ou o troca por um
telefone fixo, com motivo e sem código (conselho V3, BUG-02 — `_gz_tirar_celular`).

A unidade da troca é a do vínculo de titular ativo (BUG-07), não a empresa ativa no seletor.
"""
import pytz
from markupsafe import Markup

from odoo import api, fields, models

from ..models.contato import celular_para_tela, primeiro_nome
from ..models.contato_troca import MOTIVO_NAO_PEDI

ETAPAS = [("inicio", "Contato novo"), ("esperando", "Esperando a confirmação"),
          ("pronto", "Pronto"), ("fim", "Nada foi trocado")]
MODOS = [("trocar", "Trocar o celular ou o e-mail (código no contato novo)"),
         ("tirar", "Tirar o celular: o número não é mais da pessoa")]


class GzClinicaContatoWizard(models.TransientModel):
    _name = "gz.clinica.contato.wizard"
    _description = "Atualizar contato do associado"

    partner_id = fields.Many2one("res.partner", "Pessoa", required=True, readonly=True,
                                 ondelete="cascade")
    etapa = fields.Selection(ETAPAS, default="inicio", required=True, readonly=True)
    titulo = fields.Char(compute="_compute_titulo")
    contato_atual = fields.Char("Hoje no cadastro", compute="_compute_titulo")
    documento_conferido = fields.Boolean(
        "Conferi o documento original com foto, com a pessoa aqui no balcão")
    modo = fields.Selection(MODOS, "O que fazer", default="trocar", required=True)
    celular_novo = fields.Char("Celular novo (com WhatsApp)")
    email_novo = fields.Char("E-mail novo")
    fixo_novo = fields.Char("Telefone fixo (se houver)",
                            help="Fica no lugar do celular. Sem código: fixo não recebe WhatsApp.")
    motivo = fields.Char("Motivo", help="Por que o número não é mais da pessoa. Fica no registro.")
    troca_id = fields.Many2one("gz.clinica.contato.troca", "Troca", readonly=True)
    mensagem = fields.Html("Situação", compute="_compute_mensagem", sanitize=False)

    @api.depends("partner_id")
    def _compute_titulo(self):
        for wizard in self:
            pessoa = wizard.partner_id.sudo()
            wizard.titulo = "%s · %s" % (pessoa.name or "", self.env._("titular"))
            celular = celular_para_tela(pessoa.phone) if pessoa.phone else self.env._(
                "Sem celular")
            wizard.contato_atual = "%s %s · %s %s" % (
                self.env._("Celular"), celular, self.env._("E-mail"),
                pessoa.email or self.env._("Sem e-mail")) if pessoa.phone or pessoa.email \
                else self.env._("Sem celular · Sem e-mail")

    @api.depends("troca_id", "etapa")
    def _compute_mensagem(self):
        for wizard in self:
            wizard.mensagem = wizard._gz_mensagem()

    def _gz_mensagem(self):
        """B9 (esperando), B10 (pronto), B11/B12 (nada trocado) — o caderno do PRD §5-B."""
        self.ensure_one()
        troca = self.troca_id.sudo()
        if not troca:
            return False
        nome = primeiro_nome(self.partner_id.name) or self.env._("a pessoa")
        fuso = troca.company_id._gz_fuso()

        def hora(momento):
            return pytz.UTC.localize(momento).astimezone(fuso).strftime("%H:%M") if momento \
                else ""

        destinos = []
        if troca.trocou_celular:
            destinos.append(celular_para_tela(troca.novo_telefone))
        if troca.trocou_email:
            destinos.append(troca.novo_email)
        linhas = []
        if troca.estado == "aguardando":
            if troca.codigo_validade and troca.codigo_validade < fields.Datetime.now():
                linhas.append(self.env._("O código venceu (10 minutos). Nada foi trocado. Toque "
                                         "em \"Reenviar\" para mandar outro."))
            else:
                linhas.append(self.env._(
                    "Código enviado para %(d)s às %(h)s. Peça para %(n)s abrir a mensagem da "
                    "Convsul e digitar o código no celular dela.",
                    d=self.env._(" e ").join(destinos), h=hora(troca.codigo_enviado_em), n=nome))
                linhas.append(self.env._("Esperando a confirmação…"))
            if troca.compartilhado:
                linhas.append(troca.compartilhado)
        elif troca.estado == "confirmada" and troca.como == "gestor":
            if troca.novo_telefone:
                linhas.append(self.env._("Pronto. %(n)s agora tem só o telefone fixo %(f)s.",
                                         n=nome, f=troca.novo_telefone))
            else:
                linhas.append(self.env._("Pronto. O celular de %s saiu do cadastro.", nome))
            linhas.append(self.env._("Os lembretes e os códigos não vão mais ao número tirado. "
                                     "Ficou no registro de trocas de contato, com o motivo."))
            linhas.extend((troca.revogados or "").splitlines())
        elif troca.estado == "confirmada":
            linhas.append(self.env._("Pronto. O contato de %s foi atualizado.", nome))
            if troca.trocou_celular:
                linhas.append(self.env._("Celular agora: %s.",
                                         celular_para_tela(troca.novo_telefone)))
            if troca.trocou_email:
                linhas.append(self.env._("E-mail agora: %s.", troca.novo_email))
            linhas.append(self.env._("O contato antigo recebeu um aviso, sem dados pessoais."))
            linhas.append(self.env._("Links e códigos enviados ao contato antigo deixaram de "
                                     "valer."))
            linhas.extend((troca.revogados or "").splitlines())
            espera = troca._gz_espera_dias()
            if espera:
                linhas.append(self.env._(
                    "Até %s, o cancelamento é só aqui no balcão, e o portal e o aplicativo só se "
                    "liberam pela equipe.", espera["ultimo_dia"].strftime("%d/%m")))
        elif troca.motivo_fim == MOTIVO_NAO_PEDI:
            linhas.append(self.env._("A pessoa tocou em \"Não pedi esta troca\" no celular. Nada "
                                     "foi trocado. Confira o número com ela."))
        else:
            linhas.append(troca.motivo_fim or self.env._("Nada foi trocado."))
        return Markup("").join(Markup("<p>%s</p>") % linha for linha in linhas)

    # ── Ações ─────────────────────────────────────────────────────────────────────────────────
    def _gz_exigir(self):
        self.ensure_one()
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(("admin",), "Atualizar contato")
        self.partner_id.check_access("read")

    def _gz_reabrir(self):
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": self.id,
                "view_mode": "form", "target": "new", "name": self.env._("Atualizar contato")}

    def action_enviar(self):
        self._gz_exigir()
        troca = self.partner_id.sudo().with_context(gz_contato_origem=self.env._("Odoo"))\
            ._gz_atualizar_contato(
                celular=self.celular_novo or None, email=self.email_novo or None,
                autor=self.env.user, unidade=self.partner_id._gz_contato_unidade_do_titular(),
                como="presente", documento_conferido=self.documento_conferido)
        self.write({"troca_id": troca.id, "etapa": "esperando"})
        return self._gz_reabrir()

    def action_tirar(self):
        """BUG-02: o gestor tira o celular (ou o troca pelo fixo), com motivo, sem código."""
        self._gz_exigir()
        troca = self.partner_id.sudo().with_context(gz_contato_origem=self.env._("Odoo"))\
            ._gz_tirar_celular(self.env.user, self.partner_id._gz_contato_unidade_do_titular(),
                               self.motivo, fixo=self.fixo_novo or None)
        self.write({"troca_id": troca.id, "etapa": "pronto"})
        return self._gz_reabrir()

    def action_ver(self):
        self._gz_exigir()
        estado = self.troca_id.sudo().estado
        if estado == "confirmada":
            self.etapa = "pronto"
        elif estado in ("cancelada", "expirada"):
            self.etapa = "fim"
        return self._gz_reabrir()

    def action_reenviar(self):
        self._gz_exigir()
        resposta = self.troca_id.sudo()._gz_reenviar_codigo()
        if not resposta["ok"] and resposta["erro"]:
            return {"type": "ir.actions.client", "tag": "display_notification",
                    "params": {"type": "warning", "message": resposta["erro"], "sticky": False,
                               "next": self._gz_reabrir()}}
        return self._gz_reabrir()

    def action_cancelar_troca(self):
        self._gz_exigir()
        self.troca_id.sudo()._gz_cancelar(self.env._("Cancelada no Odoo por %s.",
                                                    self.env.user.name))
        self.etapa = "fim"
        return self._gz_reabrir()
