# -*- coding: utf-8 -*-
"""V4 (conselho V3, OPS-1): a "Saída" do dependente num lugar só, para o gestor que atende a
reclamação ("eu não pedi para sair").

No vínculo do dependente (backend, onde está o botão "Exceções"), o botão "Saída" abre um bloco SÓ
LEITURA com o que já está gravado em lugares diferentes: a data da saída e quem registrou (o evento
`exclusao` do núcleo), o termo que fez a saída (com o papel assinado, quando foi em papel), o pedido
de desistência/cancelamento registrado na família, se a saída constou em relatório marcado como
enviado à cooperativa e se a saída foi desfeita. Nada novo é gravado; nada é calculado à parte.
"""
import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.gz_base.models.gz_extensao import gz_despacho


class GzClinicaVinculoSaidaFicha(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    gz_rc_sai_evento_id = fields.Many2one(
        "gz.clinica.vinculo.evento", "Saída (registro)", compute="_compute_gz_rc_sai",
        compute_sudo=True)
    gz_rc_sai_em = fields.Datetime("Saiu em", compute="_compute_gz_rc_sai", compute_sudo=True)
    gz_rc_sai_por = fields.Char("Registrada por", compute="_compute_gz_rc_sai",
                                compute_sudo=True)
    gz_rc_sai_motivo = fields.Char("Motivo registrado", compute="_compute_gz_rc_sai",
                                   compute_sudo=True)
    gz_rc_sai_termo_id = fields.Many2one("gz.contrato", "Termo da saída",
                                         compute="_compute_gz_rc_sai", compute_sudo=True)
    gz_rc_sai_termo_meio = fields.Char("Assinatura do termo", compute="_compute_gz_rc_sai",
                                       compute_sudo=True)
    gz_rc_sai_papel = fields.Binary("Papel assinado (foto ou PDF)", compute="_compute_gz_rc_sai",
                                    compute_sudo=True)
    gz_rc_sai_papel_nome = fields.Char(compute="_compute_gz_rc_sai", compute_sudo=True)
    gz_rc_sai_desistencia_id = fields.Many2one(
        "gz.recepcao.desistencia", "Pedido de desistência/cancelamento",
        compute="_compute_gz_rc_sai", compute_sudo=True)
    gz_rc_sai_relatorio = fields.Char("Relatório à cooperativa", compute="_compute_gz_rc_sai",
                                      compute_sudo=True)
    gz_rc_sai_desfeita = fields.Char("Saída desfeita", compute="_compute_gz_rc_sai",
                                     compute_sudo=True)

    def _gz_rc_sai_local(self, momento):
        if not momento:
            return ""
        fuso = self.convenio_id.convenio_company_id._gz_fuso() \
            if self.convenio_id.convenio_company_id else pytz.timezone("America/Sao_Paulo")
        return pytz.utc.localize(momento).astimezone(fuso).strftime("%d/%m/%Y às %H:%M")

    @api.depends_context("uid")
    def _compute_gz_rc_sai(self):
        Evento = self.env["gz.clinica.vinculo.evento"]
        Relatorio = self.env["gz.recepcao.relatorio"]
        for vinculo in self:
            saida = Evento.search([("vinculo_id", "=", vinculo.id), ("tipo", "=", "exclusao")],
                                  order="data desc, id desc", limit=1) if vinculo.id else Evento
            titular = Relatorio._gz_vinculo_titular(vinculo.convenio_id, vinculo.titular_id) \
                if saida and vinculo.titular_id else self.env["gz.clinica.paciente.convenio"]
            termo = Relatorio._gz_termo_saida("exclusao", titular, vinculo, saida.data) \
                if saida and titular else self.env["gz.contrato"]
            desistencia = self.env["gz.recepcao.desistencia"].search(
                [("vinculo_id", "=", titular.id)], order="data_pedido desc, id desc",
                limit=1) if titular else self.env["gz.recepcao.desistencia"]
            ciclo = self.env["gz.recepcao.cooperativa"].search(
                [("evento_id", "=", saida.id)], limit=1) if saida else False
            if ciclo and ciclo.enviado_em:
                relatorio = _("Constou no relatório marcado como enviado em %(d)s, por %(q)s.") % {
                    "d": vinculo._gz_rc_sai_local(ciclo.enviado_em),
                    "q": ciclo.enviado_por_id.name or "-"}
            elif saida:
                relatorio = _("Ainda não constou em relatório marcado como enviado.")
            else:
                relatorio = ""
            if termo.gz_rc_saida_coop_em:
                relatorio += " " + _("Lembrete \"avise a cooperativa\" respondido em %(d)s, por "
                                     "%(q)s.") % {
                    "d": vinculo._gz_rc_sai_local(termo.gz_rc_saida_coop_em),
                    "q": termo.gz_rc_saida_coop_por_id.name or "-"}
            anulacao = saida.anulacao_ids[:1] if saida else Evento
            papel = termo.assinatura_meio == "papel" if termo else False
            vinculo.update({
                "gz_rc_sai_evento_id": saida.id or False,
                "gz_rc_sai_em": saida.data or False,
                "gz_rc_sai_por": saida.create_uid.name or "" if saida else "",
                "gz_rc_sai_motivo": saida.motivo or "" if saida else "",
                "gz_rc_sai_termo_id": termo.id or False,
                "gz_rc_sai_termo_meio": (_("Em papel") if papel else _("No celular"))
                if termo else _("Sem termo assinado da saída (registrada direto no Odoo)")
                if saida else "",
                "gz_rc_sai_papel": termo.papel_documento if papel else False,
                "gz_rc_sai_papel_nome": termo.papel_nome or "" if papel else "",
                "gz_rc_sai_desistencia_id": desistencia.id or False,
                "gz_rc_sai_relatorio": relatorio.strip(),
                "gz_rc_sai_desfeita": (anulacao.motivo or _("Sim")) if anulacao else "",
            })

    def action_gz_rc_ver_saida(self):
        """O bloco "Saída" (só leitura) do dependente — do gestor (e do administrador)."""
        self.ensure_one()
        if not self.env.user.has_group("gz_clinica.group_gestor"):
            raise AccessError(_("A ficha da saída é do gestor da unidade ou do administrador."))
        self.check_access("read")
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": self.id,
                "view_mode": "form", "target": "new", "name": _("Saída"),
                "views": [(self.env.ref("gz_portal_recepcao.view_gz_rc_vinculo_saida").id,
                           "form")]}


class GzClinicaVinculoSaidaPorTermo(models.Model):
    """Q57 (correção 1 da obra 0512): o "Tirar do contrato" do backend usa o MESMO termo de exclusão
    do balcão (FR14): `gz.recepcao.saida._gz_criar_do_titular` — o titular assina (papel ou
    celular) e a saída vale na assinatura (`editar_r4._gz_efeito_exclusao`). Nenhum terceiro
    caminho."""
    _inherit = "gz.clinica.paciente.convenio"

    @gz_despacho
    def _gz_pedir_saida_por_termo(self, motivo=None):
        self.ensure_one()
        dependente = self.sudo()
        titular = dependente._gz_vinculo_titular_da_familia()
        unidade = dependente._gz_empresa_do_vinculo()
        Saida = self.env["gz.recepcao.saida"]
        achado = dict(Saida._gz_dados_titular(unidade, "exclusao", titular), tipo="exclusao")
        rotulo = dict(Saida._gz_motivos("exclusao"))["pedido_titular"]
        texto = " ".join(("%s — %s" % (rotulo, motivo) if motivo else rotulo).split())
        termo = Saida._gz_criar_do_titular(unidade, achado, texto, [dependente.id])
        termo.sudo().action_gerar_documento()
        Saida._gz_nota(termo, _("Termo %(t)s gerado no cadastro (Tirar do contrato) por %(u)s: "
                                "%(p)s sai quando o titular assinar.") % {
            "t": termo.name, "u": self.env.user.sudo().name or "",
            "p": dependente.paciente_id.name or ""})
        return termo
