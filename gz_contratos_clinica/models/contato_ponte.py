# -*- coding: utf-8 -*-
"""Ponte `gz_clinica` × `gz_contratos`/`gz_sign`: o contato do titular que mudou e a espera de 7 dias
nos termos (obra 0811 — ENG-CONTATO-5/-6 e §2.4/§2.12, SEG-2, BUG-08; PLANO §3.5).

Só esta ponte conhece o termo e o titular ao mesmo tempo:

* **a troca do contato** (`res.partner._gz_contato_trocado`, o gancho do `gz_clinica`, chamado
  DEPOIS da gravação — o contato novo já está no cadastro): as partes do titular nos termos ainda
  não assinados (`rascunho`, `gerado`, `em_assinatura`) e os signatários dele que ainda vão assinar
  passam ao contato novo; o link e o código que foram ao contato antigo morrem
  (`gz.sign.signer._gz_trocar_contato`). O link novo vai ao contato novo — menos o do termo de
  ALTO IMPACTO durante a espera de 7 dias, que fica sem reenvio, com a nota à equipe;
* **o alto impacto** (`gz.contrato._gz_acao_alto_impacto`): o cancelamento, a exclusão e o aditivo
  que troca a conta de luz — as ações que o golpista faria à distância;
* **o bloqueio** (`gz.contrato._gz_sign_bloqueio`, o gancho que o `gz_sign` ouve em
  `_gz_link_valido`, na página e na autenticação prévia, e na entrega do link): a pessoa com as
  mensagens suspensas não assina pelo link; o termo de alto impacto do titular que trocou o contato
  há menos de 7 dias também não (o texto é o do `gz_clinica`, `_gz_contato_conferir_carencia`) —
  desde o conselho V3 só o CANCELAMENTO espera (`ACOES_CARENCIA` do núcleo); a exclusão e a troca de
  UC seguem pelo link na hora.
  O mesmo vale antes de criar o pedido de assinatura (`_gz_termo_enviar_agora`, `envio_erro`);
* **quem não recebe mensagens** (`gz.sign.signer._gz_recebe_mensagens`): o signatário cujo
  contato tem as mensagens suspensas (`res.partner._gz_recebe_mensagens`) não recebe link, aviso
  nem cópia do `gz_sign`.

No balcão, com a pessoa presente, nada espera: o termo em papel (`_gz_assinar_em_papel`) não passa
por aqui.
"""
from odoo import _, models
from odoo.exceptions import UserError

from odoo.addons.gz_clinica.models.contato_troca import ACOES_CARENCIA
from odoo.addons.gz_sign.models.gz_sign_signer import TEXTO_LINK_SUSPENSO, TEXTO_SUSPENSO_EQUIPE

#: o termo ainda não assinado: o envio vai acontecer ou está em curso
ESTADOS_A_ASSINAR = ("rascunho", "gerado", "em_assinatura")
#: o pedido de assinatura em que o signatário ainda vai assinar
PEDIDOS_ABERTOS = ("rascunho", "enviado", "vencido")
#: o efeito do tipo de termo → a ação de alto impacto (as chaves de `_gz_contato_conferir_carencia`)
ACAO_DO_EFEITO = {"cancelamento": "cancelar", "exclusao": "excluir"}
#: o motivo da espera de 7 dias para a TRILHA do `gz_sign` (sem nome nem contato da pessoa)
TEXTO_ESPERA_TRILHA = ("Espera de segurança depois da troca de contato: até %(ate)s, %(acao)s só no "
                       "balcão, com a pessoa presente.")


class GzContratoContato(models.Model):
    _inherit = "gz.contrato"

    def _gz_acao_alto_impacto(self):
        """A ação de alto impacto deste termo — `"cancelar"` (efeito cancelamento), `"excluir"`
        (exclusão), `"trocar_uc"` (aditivo que troca a conta de luz, `gz_aditivo_dados["uc"]`) —
        ou `False`."""
        self.ensure_one()
        contrato = self.sudo()
        if contrato.efeito in ACAO_DO_EFEITO:
            return ACAO_DO_EFEITO[contrato.efeito]
        if contrato.efeito == "aditivo" and isinstance(contrato.gz_aditivo_dados, dict) \
                and contrato.gz_aditivo_dados.get("uc"):
            return "trocar_uc"
        return False

    def _gz_contratante(self):
        """O contato do contratante do termo (o titular, nos termos da clínica), ou vazio."""
        self.ensure_one()
        return self.sudo().parte_ids.filtered(lambda p: p.papel == "contratante")[:1].partner_id

    def _gz_espera_de_seguranca(self, para="pagina"):
        """O texto da espera de 7 dias (Q10) quando o termo é de alto impacto e o contratante trocou
        o contato há menos de 7 dias, ou "". `para`:
        * `"pagina"`: o texto PÚBLICO do `gz_clinica` (`_gz_contato_conferir_carencia(acao,
          publico=True)`);
        * `"balcao"`: o texto da equipe do `gz_clinica` (`publico=False`) — `envio_erro`, nota;
        * `"trilha"`: a frase da trilha do `gz_sign`, sem nome nem contato da pessoa."""
        self.ensure_one()
        acao = self._gz_acao_alto_impacto()
        # só as ações que o núcleo faz esperar (conselho V3: o cancelamento) — também na trilha,
        # que decide se o link é retido
        if acao not in ACOES_CARENCIA:
            return ""
        contratante = self._gz_contratante()
        if not contratante:
            return ""
        if para == "trilha":
            # O ÚLTIMO dia de espera, no fuso da unidade da troca (núcleo). O `carencia_ate` é o 1º
            # instante LIVRE (00:00 local do 8º dia): mostrá-lo como "até" dava um dia a mais.
            espera = contratante._gz_contato_espera_dias()
            if not espera:
                return ""
            return _(TEXTO_ESPERA_TRILHA) % {"ate": espera["ultimo_dia"].strftime("%d/%m"),
                                             "acao": _(ACOES_CARENCIA[acao])}
        try:
            contratante._gz_contato_conferir_carencia(acao, publico=para == "pagina")
        except UserError as recusa:
            return str(recusa.args[0] if recusa.args else recusa)
        return ""

    def _gz_sem_mensagens_sem_signatario(self, signatario):
        """O contratante não recebe mensagens, quando não há signatário com contato ligado — o
        `gz_sign` já perguntou pelo signatário (`gz.sign.signer._gz_recebe_mensagens`, abaixo):
        aqui fica só o recurso ao contratante, sem repetir a pergunta."""
        if signatario and signatario.sudo().partner_id:
            return False
        contratante = self._gz_contratante()
        return bool(contratante) and not contratante._gz_recebe_mensagens()

    def _gz_sign_bloqueio(self, pedido, signatario):
        """O gancho do `gz_sign` (`gz.sign.signer._gz_bloqueio`): por que `signatario` não assina
        este termo pelo link agora — o texto vai à página pública —, ou "".

        * signatário sem contato ligado e contratante sem mensagens: o texto neutro do `gz_sign`
          (`TEXTO_LINK_SUSPENSO`, a mesma constante);
        * o termo é de alto impacto e o contratante trocou o contato há menos de 7 dias: o texto
          público do `gz_clinica`.
        `pedido` é o pedido de assinatura deste termo (o `gz_sign` só chama a origem reconhecida
        dele)."""
        self.ensure_one()
        if self._gz_sem_mensagens_sem_signatario(signatario):
            return _(TEXTO_LINK_SUSPENSO)
        return self._gz_espera_de_seguranca("pagina")

    def _gz_sign_bloqueio_equipe(self, pedido, signatario):
        """O mesmo bloqueio de `_gz_sign_bloqueio`, com o motivo para a EQUIPE (a trilha do
        `gz_sign`: "Link não entregue"), sem nome nem contato da pessoa."""
        self.ensure_one()
        if self._gz_sem_mensagens_sem_signatario(signatario):
            return _(TEXTO_SUSPENSO_EQUIPE)
        return self._gz_espera_de_seguranca("trilha")

    def _gz_termo_bloqueio_envio(self):
        """Por que o termo não vai agora ao associado pelo link — texto para a EQUIPE, gravado em
        `envio_erro` e nas notas do termo —, ou "": o contratante com as mensagens suspensas, ou o
        termo de alto impacto na espera de 7 dias (o texto do balcão do `gz_clinica`)."""
        self.ensure_one()
        contratante = self._gz_contratante()
        if contratante and not contratante._gz_recebe_mensagens():
            return _("As mensagens para %s estão suspensas: o termo não foi enviado pelo "
                     "link.") % (contratante.name or "")
        return self._gz_espera_de_seguranca("balcao")


class GzSignSignerClinica(models.Model):
    _inherit = "gz.sign.signer"

    def _gz_recebe_mensagens(self):
        """O signatário recebe mensagens do `gz_sign` (link, aviso, cópia)? Não, quando o contato
        dele está com as mensagens suspensas (`res.partner._gz_recebe_mensagens`: falecimento
        informado). Signatário sem contato ligado: como sempre."""
        self.ensure_one()
        pessoa = self.sudo().partner_id
        return super()._gz_recebe_mensagens() and (not pessoa or pessoa._gz_recebe_mensagens())


class ResPartnerContatoTermos(models.Model):
    _inherit = "res.partner"

    def _gz_contato_trocado(self, troca):
        """O gancho do `gz_clinica` (ENG-CONTATO §2.4): o que caiu ou mudou de destino com a troca
        do contato — aqui, os termos e as assinaturas pendentes do titular."""
        revogados = super()._gz_contato_trocado(troca)
        return revogados + self._gz_contato_trocado_termos(troca)

    def _gz_contato_trocado_termos(self, troca):
        """Os termos ainda não assinados e as assinaturas pendentes deste contato passam ao contato
        NOVO (o que já está no cadastro: a troca grava antes de chamar o gancho), só nos canais que
        a troca mudou. Devolve uma linha por termo, sem contato nenhum (vai ao registro da troca).

        * partes (qualquer papel) em termos `rascunho`/`gerado`/`em_assinatura`: o contato novo — o
          termo ainda não enviado sai para ele (o `gerado` volta a rascunho: o PDF é refeito);
        * signatários que ainda vão assinar (`pendente`, `visualizado`) em pedido aberto: link e
          código antigos morrem (`_gz_trocar_contato`); o link novo vai ao contato novo no pedido
          `enviado` — menos quando o `gz_sign` diz que o link não serviria agora (`_gz_bloqueio`:
          o termo de alto impacto na espera de 7 dias, ou a pessoa sem mensagens): sem reenvio e
          com a nota à equipe no termo."""
        self.ensure_one()
        novo = {}
        if troca.trocou_celular:
            novo["telefone"] = self.phone or False
        if troca.trocou_email:
            novo["email"] = self.email or False
        if not novo:
            return []
        linhas = {}
        partes = self.env["gz.contrato.parte"].sudo().search([
            ("partner_id", "=", self.id), ("contrato_id.estado", "in", ESTADOS_A_ASSINAR)])
        if partes:
            partes.with_context(gz_contrato_interno=True).write(novo)
            for contrato in partes.contrato_id:
                linhas[contrato.display_name] = _("%s: o envio vai ao contato novo") \
                    % contrato.display_name
        signatarios = self.env["gz.sign.signer"].sudo().search([
            ("partner_id", "=", self.id), ("state", "in", ("pendente", "visualizado")),
            ("request_id.state", "in", PEDIDOS_ABERTOS)])
        motivo = _("Contato atualizado no cadastro (%s).") % (troca.name or "")
        for pedido in signatarios.request_id:
            deste = signatarios.filtered(lambda s, p=pedido: s.request_id == p)
            termo = pedido._gz_origem_reconhecida()
            rotulo = termo.display_name if termo is not None else pedido.name
            enviado = pedido.state == "enviado"
            # o motivo para a equipe (uma pergunta por signatário: decide o reenvio e vai à nota)
            retido = next((m for m in (s._gz_bloqueio(equipe=True) for s in deste) if m), "") \
                if enviado else ""
            falhas = []
            deste._gz_trocar_contato(telefone=novo.get("telefone") if "telefone" in novo else None,
                                     email=novo.get("email") if "email" in novo else None,
                                     motivo=motivo, reenviar=enviado and not retido,
                                     falhas=falhas)
            contrato = termo if termo is not None and termo._name == "gz.contrato" else None
            if retido:
                nota = _("O contato do titular foi atualizado (%(t)s): o link anterior deste "
                         "termo deixou de valer e ele não foi reenviado. %(b)s") % {
                    "t": troca.name or "", "b": retido}
                (contrato or pedido).message_post(body=nota, subtype_xmlid="mail.mt_note")
                linhas[rotulo] = _("%s: link anterior cancelado; sem reenvio por segurança") % rotulo
            elif falhas:
                if contrato:
                    contrato.message_post(body=_(
                        "O contato do titular foi atualizado (%s): o link anterior deste termo "
                        "deixou de valer, mas o link novo não saiu. Use \"Reenviar termo\".")
                        % (troca.name or ""), subtype_xmlid="mail.mt_note")
                linhas[rotulo] = _("%s: link anterior cancelado; o link novo NÃO saiu (reenvie)") \
                    % rotulo
            elif enviado:
                linhas[rotulo] = _("%s: link anterior cancelado; link novo ao contato novo") % rotulo
            elif pedido.state == "vencido":
                linhas[rotulo] = _("%s: link anterior cancelado (prazo vencido)") % rotulo
            else:
                linhas[rotulo] = _("%s: o envio vai ao contato novo") % rotulo
        return list(linhas.values())
