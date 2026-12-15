# -*- coding: utf-8 -*-
"""Envio dos contatos a fazer pelo WhatsApp (upgrade clínico, R2, Q3).

A lista (`gz.clinica.contato.pendente`) é do `gz_clinica`; o ENVIO é daqui,
que conhece o provedor. Duas portas, e a LGPD decide qual:

* **Operacional** (confirmação, desmarcou, retorno, falta, orçamento,
  tratamento): sai por clique, um paciente por vez, por `send_text_safe` —
  que SEMPRE respeita o opt-out do `wl.consent`, o modo teste e o teto por
  hora. É o equivalente a um telefonema da recepção: não exige o aceite de
  lembretes automáticos (`gz_wa_opt_in`, que continua valendo para a régua).
* **Relacionamento** (em risco, inativo, aniversário): tem cara de
  marketing e só sai para quem deu aceite expresso
  (`wl.consent.state = 'opted_in'`), esteja ou não ligado o "exigir opt-in"
  das campanhas.

Em lote, nada é enviado daqui: nasce uma `wl.campaign` em RASCUNHO só com
quem pode receber, e a recepção revisa e dispara pela tela da campanha.

Os textos vêm dos 9 modelos `wl.message.template` (dados `noupdate`,
`data/contato_templates.xml`), um por motivo, e NUNCA citam procedimento,
exame ou diagnóstico.
"""
from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import plaintext2html

from odoo.addons.gz_clinica.models.gz_selecoes import (
    CONTATO_RELACIONAMENTO, MOTIVOS_CONTATO)
from odoo.addons.whatsapp_mkt.models.wl_provider import send_text_safe

from .gz_whatsapp_rule import gz_substituir_variaveis, gz_texto_link_agenda

MODOS_ENVIO = [("linha", "Um paciente"), ("lote", "Em lote (campanha)")]

#: `source` do `wl.send.log`: quem consumiu o teto por hora.
ORIGEM_ENVIO = "gz_clinica_contatos"

#: xmlid do modelo de mensagem de cada motivo.
XMLID_MODELO = "gz_clinica_whatsapp.contato_template_%s"

#: Variáveis que só o envio de UM paciente preenche (a campanha conhece o
#: contato, não a consulta).
VARIAVEIS_SO_DA_LINHA = ("data", "hora", "clinica", "link_agenda")


def _gz_texto_da_campanha(texto):
    """O modelo do motivo pronto para a campanha.

    Sai a linha que é SÓ uma variável que a campanha não preenche — o
    `{link_agenda}` do "Confirmar consulta de amanhã" (auditoria A-05): sem
    isso, o lote da confirmação abriria com um texto que a própria
    campanha recusa. Variável no meio de uma frase fica, e a conferência
    da campanha pede para tirar.
    """
    so_da_linha = {"{%s}" % v for v in VARIAVEIS_SO_DA_LINHA}
    return "\n".join(linha for linha in (texto or "").split("\n")
                     if linha.strip() not in so_da_linha)


class GzClinicaContatoPendenteWhatsapp(models.Model):
    _inherit = "gz.clinica.contato.pendente"

    # ── Texto ───────────────────────────────────────────────────────────
    @api.model
    def _gz_modelo_do_motivo(self, motivo):
        """O `wl.message.template` do motivo (vazio se foi apagado ou
        arquivado: a recepção escreve o texto)."""
        modelo = self.env.ref(XMLID_MODELO % motivo, raise_if_not_found=False)
        if modelo and modelo._name == "wl.message.template" and modelo.active:
            return modelo
        return self.env["wl.message.template"]

    def _gz_renderizar_whatsapp(self, texto):
        """Troca as variáveis do texto pelos dados DESTE contato.

        {nome}, {nome_completo} e {telefone} (as mesmas da campanha), e
        {clinica}, {data}, {hora} e {link_agenda} quando a origem é uma
        consulta. Só calcula o que o texto usa (o link custa um token).
        `{link_agenda}` é o mesmo texto da régua (Google + .ics); sem
        consulta ou com os links desligados, a linha dele sai.
        """
        self.ensure_one()
        if not texto or "{" not in texto:
            return texto or ""
        nome = (self.paciente_id.name or "").strip()
        empresa = (self.company_id or self.env.company).sudo()
        valores = {
            "nome": nome.split()[0].title() if nome else "",
            "nome_completo": nome,
            "telefone": self.telefone or "",
            "clinica": empresa.gz_agenda_nome_publico or empresa.name or "",
        }
        if "{link_agenda}" in texto:
            valores["link_agenda"] = ""
        consulta = self.env["gz.clinica.consulta"]
        if self.origem_model == consulta._name:
            consulta = consulta.browse(self.origem_id).exists()
        if consulta:
            local = consulta._gz_local(consulta.data_hora)
            valores.update(data=local.strftime("%d/%m/%Y"),
                           hora=local.strftime("%H:%M"))
            if "{link_agenda}" in texto:
                valores["link_agenda"] = gz_texto_link_agenda(
                    self.env, consulta.gz_links_agenda())
        return gz_substituir_variaveis(texto, valores)

    # ── Quem pode receber ───────────────────────────────────────────────
    def _gz_conferir_envio_linha(self):
        """Recusa, com o motivo, o envio a ESTE contato (UserError)."""
        self.ensure_one()
        if not self.paciente_id._gz_recebe_mensagens():
            # Obra 0811 (BUG-08): falecimento informado — nada sai para esta pessoa.
            raise UserError(self.env._(
                "As mensagens para %(paciente)s estão suspensas. Nada foi enviado.",
                paciente=self.paciente_id.display_name))
        if not self.telefone:
            raise UserError(self.env._(
                "%(paciente)s não tem telefone no cadastro. Fale no balcão "
                "e use \"Marcar como contatado\".",
                paciente=self.paciente_id.display_name))
        Consentimento = self.env["wl.consent"]
        if Consentimento.is_blocked(self.telefone):
            raise UserError(self.env._(
                "%(paciente)s pediu para não receber WhatsApp (opt-out). "
                "Ligue para o paciente.",
                paciente=self.paciente_id.display_name))
        if (self.motivo in CONTATO_RELACIONAMENTO
                and Consentimento.get_state(self.telefone) != "opted_in"):
            raise UserError(self.env._(
                "\"%(motivo)s\" é mensagem de relacionamento e só vai para "
                "quem deu aceite expresso de receber mensagens (opt-in). "
                "%(paciente)s não deu esse aceite: ligue para o paciente.",
                motivo=dict(MOTIVOS_CONTATO)[self.motivo],
                paciente=self.paciente_id.display_name))

    # ── Botões da lista ─────────────────────────────────────────────────
    def action_gz_whatsapp(self):
        """Botão da linha: abre o assistente com o texto do motivo pronto."""
        self.ensure_one()
        self._gz_conferir_envio_linha()
        texto = self._gz_renderizar_whatsapp(
            self._gz_modelo_do_motivo(self.motivo).body)
        return self._gz_abrir_assistente("linha", texto)

    def action_gz_whatsapp_lote(self):
        """Botão do cabeçalho: assistente para montar a campanha."""
        contatos = self.exists()
        if not contatos:
            raise UserError(self.env._("Selecione ao menos um contato."))
        motivos = set(contatos.mapped("motivo"))
        if len(motivos) > 1:
            raise UserError(self.env._(
                "Uma campanha leva um texto só: selecione contatos de um "
                "motivo por vez (use o painel lateral)."))
        texto = self._gz_modelo_do_motivo(motivos.pop()).body or ""
        return contatos._gz_abrir_assistente(
            "lote", _gz_texto_da_campanha(texto))

    def _gz_abrir_assistente(self, modo, texto):
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Enviar WhatsApp"),
            "res_model": "gz.clinica.contato.whatsapp.wizard",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
            "context": {
                "default_contato_ids": [Command.set(self.ids)],
                "default_modo": modo,
                "default_texto": texto,
            },
        }


class GzClinicaContatoWhatsappWizard(models.TransientModel):
    _name = "gz.clinica.contato.whatsapp.wizard"
    _description = "Enviar contatos a fazer pelo WhatsApp"

    # Tabela de relação com nome explícito: o automático passa do limite
    # de 63 caracteres do PostgreSQL e a instalação aborta.
    contato_ids = fields.Many2many(
        "gz.clinica.contato.pendente", "gz_contato_whatsapp_wizard_rel",
        "wizard_id", "contato_id", string="Contatos",
        help="Contatos a fazer selecionados na lista.")
    texto = fields.Text(
        string="Mensagem",
        help="Vem do modelo de mensagem do motivo e pode ser editada antes "
             "de enviar. Nunca leva procedimento nem exame. Na campanha "
             "valem {nome}, {nome_completo} e {telefone}.")
    modo = fields.Selection(
        MODOS_ENVIO, string="Modo", default="linha",
        help="Um paciente: envia agora, pelo canal operacional. Em lote: "
             "monta uma campanha em rascunho só com quem pode receber.")
    motivo = fields.Selection(
        MOTIVOS_CONTATO, string="Motivo", compute="_compute_gz_resumo",
        help="Motivo dos contatos selecionados.")
    qtd_permitidos = fields.Integer(
        string="Recebem", compute="_compute_gz_resumo",
        help="Pacientes que podem receber: com telefone, sem opt-out e, em "
             "relacionamento ou com \"exigir opt-in\" ligado, com aceite "
             "expresso.")
    qtd_sem_aceite = fields.Integer(
        string="Ficam de fora", compute="_compute_gz_resumo",
        help="Pacientes selecionados que não recebem (sem telefone, opt-out, "
             "sem aceite ou com as mensagens suspensas). Continuam na lista para "
             "um telefonema.")

    @api.depends("contato_ids", "modo")
    def _compute_gz_resumo(self):
        for assistente in self:
            contatos = assistente.contato_ids.exists()
            motivos = set(contatos.mapped("motivo"))
            assistente.motivo = motivos.pop() if len(motivos) == 1 else False
            permitidos = assistente._gz_pacientes_permitidos(contatos)
            assistente.qtd_permitidos = len(permitidos)
            assistente.qtd_sem_aceite = len(contatos.paciente_id - permitidos)

    def _gz_pacientes_permitidos(self, contatos):
        """Pacientes dos contatos que podem entrar numa campanha.

        A mesma regra que a campanha aplica no disparo
        (`wl.consent.filter_allowed_phones`: nunca opt-out; com "exigir
        opt-in", só opt-in) e, no relacionamento, opt-in SEMPRE (Q3).
        """
        Lead = self.env["wl.lead"]
        Consentimento = self.env["wl.consent"]
        # Obra 0811 (BUG-08): quem não recebe mensagens (falecimento informado) fica de fora.
        pacientes = contatos.paciente_id.filtered(
            lambda p: p.phone and p._gz_recebe_mensagens())
        fones = {p: Lead.normalize_phone(p.phone) for p in pacientes}
        permitidos = Consentimento.filter_allowed_phones(
            [f for f in fones.values() if f])
        if permitidos and set(contatos.mapped("motivo")) & set(
                CONTATO_RELACIONAMENTO):
            com_aceite = Consentimento.search([
                ("phone", "in", list(permitidos)),
                ("state", "=", "opted_in")])
            permitidos = set(com_aceite.mapped("phone"))
        return pacientes.filtered(lambda p: fones[p] in permitidos)

    # ── Confirmar ───────────────────────────────────────────────────────
    def action_enviar(self):
        self.ensure_one()
        if self.modo == "lote":
            return self._gz_criar_campanha()
        return self._gz_enviar_linha()

    def _gz_enviar_linha(self):
        contato = self.contato_ids.exists()
        if not contato:
            raise UserError(self._gz_mensagem_saiu_da_lista())
        if len(contato) > 1:
            raise UserError(self.env._(
                "O envio direto é de um paciente por vez. Para vários, use "
                "\"Enviar WhatsApp em lote\"."))
        contato._gz_conferir_envio_linha()
        texto = contato._gz_renderizar_whatsapp((self.texto or "").strip())
        if not texto:
            raise UserError(self.env._("Escreva a mensagem."))
        # FW1: o "Enviar" de UM paciente é clique da equipe — envio manual (sai no modo
        # restrito; o lote vira campanha, que no restrito não sai).
        resultado = send_text_safe(self.env, contato.telefone, texto,
                                   source=ORIGEM_ENVIO, manual=True) or {}
        situacao = resultado.get("status")
        if situacao != "sent":
            raise UserError(self._gz_mensagem_falha(situacao, resultado))
        contato._gz_registrar_contato("whatsapp")
        rotulo = dict(MOTIVOS_CONTATO)[contato.motivo]
        if resultado.get("test_mode"):
            rotulo = self.env._("%(motivo)s — modo teste", motivo=rotulo)
        # `_message_log`: nota do sistema, sem notificar seguidores e sem
        # exigir escrita no cadastro (é o log de WhatsApp do próprio Odoo).
        contato.paciente_id._message_log(body=Markup(
            "<p>%s</p>%s") % (
                self.env._("WhatsApp enviado pelos Contatos a fazer "
                           "(%(motivo)s):", motivo=rotulo),
                plaintext2html(texto)))
        return {"type": "ir.actions.act_window_close"}

    def _gz_mensagem_saiu_da_lista(self):
        return self.env._(
            "Os contatos selecionados saíram da lista (alguém já os procurou "
            "ou o motivo deixou de valer). Atualize a lista e tente de novo.")

    def _gz_mensagem_falha(self, situacao, resultado):
        if resultado.get("ocupado"):
            # BUG-04: um lote (os lembretes da fila, uma campanha) está saindo agora.
            return self.env._(
                "O WhatsApp está enviando outras mensagens agora. Nada foi "
                "enviado: tente de novo em um minuto.")
        mensagens = {
            "opted_out": self.env._(
                "O paciente pediu para não receber WhatsApp (opt-out). "
                "Nada foi enviado."),
            "rate_limited": self.env._(
                "O limite de mensagens por hora do número foi atingido. "
                "Nada foi enviado: tente de novo mais tarde."),
            "skipped_test": self.env._(
                "O WhatsApp está em modo teste e não há número de teste "
                "configurado. Nada foi enviado."),
        }
        return mensagens.get(situacao) or self.env._(
            "O WhatsApp não enviou a mensagem: %(erro)s",
            erro=resultado.get("error") or situacao or "")

    def _gz_criar_campanha(self):
        contatos = self.contato_ids.exists()
        if not contatos:
            raise UserError(self._gz_mensagem_saiu_da_lista())
        motivos = set(contatos.mapped("motivo"))
        if len(motivos) > 1:
            raise UserError(self.env._(
                "Uma campanha leva um texto só: selecione contatos de um "
                "motivo por vez."))
        texto = (self.texto or "").strip()
        if not texto:
            raise UserError(self.env._("Escreva a mensagem."))
        so_da_linha = ["{%s}" % v for v in VARIAVEIS_SO_DA_LINHA
                       if "{%s}" % v in texto]
        if so_da_linha:
            raise UserError(self.env._(
                "Na campanha só valem {nome}, {nome_completo} e {telefone}. "
                "Tire do texto: %(variaveis)s.",
                variaveis=", ".join(so_da_linha)))
        permitidos = self._gz_pacientes_permitidos(contatos)
        if not permitidos:
            raise UserError(self.env._(
                "Nenhum dos pacientes selecionados pode receber a campanha "
                "(sem telefone, opt-out, sem aceite ou com as mensagens suspensas). "
                "Ligue para eles."))
        motivo = motivos.pop()
        # Dia no fuso da filial, não no do navegador de quem clicou.
        hoje = self.env.company._gz_hoje().strftime("%d/%m/%Y")
        campanha = self.env["wl.campaign"].create({
            "name": self.env._("Contatos a fazer — %(motivo)s — %(data)s",
                               motivo=dict(MOTIVOS_CONTATO)[motivo],
                               data=hoje),
            "company_id": self.env.company.id,
            "template_id": self.env["gz.clinica.contato.pendente"]
                ._gz_modelo_do_motivo(motivo).id or False,
            "body": texto,
            "recipient_type": "partners",
            # O filtro é a própria seleção: um recálculo do campo não traz
            # ninguém de fora.
            "partner_domain": repr([("id", "in", permitidos.ids)]),
            "partner_ids": [Command.set(permitidos.ids)],
        })
        contatos.filtered(lambda c: c.paciente_id in permitidos) \
            ._gz_registrar_contato("whatsapp", observacao=self.env._(
                "Incluído na campanha \"%(campanha)s\" (rascunho).",
                campanha=campanha.name))
        return {
            "type": "ir.actions.act_window",
            "res_model": "wl.campaign",
            "res_id": campanha.id,
            "views": [(False, "form")],
            "view_mode": "form",
            "target": "current",
        }
