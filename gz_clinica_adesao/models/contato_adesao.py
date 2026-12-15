# -*- coding: utf-8 -*-
"""A troca de contato do associado — o lado do autoatendimento (obra 0811, lote N2b).

PLANO §3.4; ENG-CONTATO §2.4, §2.6 (só a prova do pedido), §2.10; SEG-2; BUG-04. A exceção do
"cadastro que nasceu errado" e a troca por telefone SAÍRAM (O7 do dono, 08/11 22:22): antes da
assinatura a recepção corrige o contato do pedido pela correção de sempre
(`_gz_salvar_edicao(celular=…)`, edicao.py); depois, só o "Atualizar contato".

O núcleo (`gz_clinica/models/contato_troca.py`) tem o método único da troca
(`res.partner._gz_atualizar_contato`) e a trava do `write`. Aqui fica o que é do PEDIDO:

* os ganchos do núcleo: `_gz_contato_protegido` (o contato nascido no pedido —
  `gz_cadastro_pendente` — é dado do pedido até a aprovação: não é protegido);
  `_gz_contato_trocado` (em cada pedido aberto do titular os links e códigos caem, o celular e o
  e-mail do pedido passam ao novo, os convites expiram e o termo que esperava a assinatura vai de
  novo, ao contato novo — UM "assinar" por troca: a reentrega do link pela ponte
  `gz_contratos_clinica`, na mesma troca, não põe outro na fila); a unidade como o associado a lê
  (`res.company._gz_contato_*`);
* a prova do pedido (`_gz_prova_do_celular`, `_gz_prova_do_email`) para a aprovação e para a
  "Troca de celular confirmada": sem ela, o cadastro não muda;
* `_gz_revogar_credenciais(motivo)`: os links e os códigos do pedido deixam de valer, sem apagar
  prova (`autenticado_em` fica);
* "Número errado" (item 13): `_gz_marcar_numero_errado(autor)` guarda o número (a chave de
  `chave_celular`) e derruba o que foi a ele; `_gz_numero_bloqueado()` — nada mais sai para esse
  número (fila, código, Reenviar), neste pedido e nos outros da mesma pessoa, até o contato mudar
  (outra chave não bate: a troca solta sozinha).
"""
import logging
from datetime import timedelta

from odoo import fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_clinica.models.contato import celular_valido, chave_celular
# a marca do núcleo com que o `_gz_aplicar` grava o contato: o que o gancho faz no pedido não a leva
# adiante (nenhum `write` de contato passaria pela trava)
from odoo.addons.gz_clinica.models.contato_troca import MARCA_TROCA

from .adesao import celular_do_cadastro, so_digitos
from .codigo_canais import email_normalizado
from .edicao import ESTADOS_ABERTOS
from .mensagens import COM_LINK_PEDIDO, ESTADOS_ENVIO_ABERTOS

_logger = logging.getLogger(__name__)

#: os pedidos "abertos" para a troca de contato: o que ainda tem link, código ou termo a assinar
ABERTOS_PARA_TROCA = ("identificando", "identificada") + ESTADOS_ABERTOS


def _vencido(agora):
    """O "vale até" do convite que deixa de valer AGORA: o convite vale até `expira_em` inclusive
    (`gz.clinica.adesao.convite._gz_achar`: recusa só `expira_em < agora`, em segundos) — um
    segundo antes, para não valer no mesmo segundo."""
    return agora - timedelta(seconds=1)


class GzClinicaAdesaoContato(models.Model):
    _inherit = "gz.clinica.adesao"

    # ── Número errado (item 13, BUG-04; ENG §2.10) ────────────────────
    numero_errado_chave = fields.Char(
        readonly=True, copy=False, groups="base.group_system",
        help="O número marcado como errado pela recepção (DDI + DDD + 8 dígitos): nada mais vai "
             "para ele.")
    numero_errado_em = fields.Datetime(
        "Número marcado como errado em", readonly=True, copy=False,
        help="A recepção registrou que o número deste pedido não é da pessoa: nenhuma mensagem nem "
             "código vai mais a ele. Para seguir, atualize o contato.")
    numero_errado_por_id = fields.Many2one(
        "res.users", "Número marcado como errado por", readonly=True, copy=False)

    # ── O celular do cadastro no pedido de titular ativo (BUG-12) ─────
    def _gz_celular_do_cadastro_atual(self):
        """BUG-12 (obra 0811): no pedido de titular ATIVO, o celular ATUAL do cadastro — o que a
        troca de contato atualiza — vale para as mensagens E para os códigos do pedido, e não a
        cópia que o pedido guardou no dia em que nasceu. Menos na troca de celular a confirmar
        (C1-1: a mensagem e o código são de quem fez o pedido) e no cadastro sem CELULAR (vazio ou
        fixo, `celular_do_cadastro`: aí vale o celular do pedido, o digitado no balcão — revisão
        do N2b, Importante 2 e Menor 6). Devolve o número do cadastro, ou False."""
        self.ensure_one()
        registro = self.sudo()
        cadastro = registro.titular_id.phone
        if celular_do_cadastro(cadastro) and registro.titular_vinculo_id.ativo \
                and not registro._gz_troca_a_confirmar():
            return cadastro
        return False

    # ── As credenciais do pedido (SEG-2; ENG-CONTATO-5) ───────────────
    def _gz_revogar_credenciais(self, motivo):
        """Os links e os códigos deste pedido deixam de valer: o código (identificação, ver/alterar
        e assinar), o acesso da página, os links pessoais, os de documentos, o de retomada, a
        sessão de assinatura do navegador e os convites abertos deste pedido. Nada é apagado do que
        prova (`autenticado_em`, os registros dos envios); o pedido de documentos continua pedido.
        Nota no pedido com `motivo` (texto curto, sem dado pessoal). Devolve o que caiu (os
        rótulos, para o registro da troca)."""
        agora = fields.Datetime.now()
        caiu_tudo = []
        abertos = self.env["gz.clinica.adesao.convite"].sudo().search([
            ("adesao_id", "in", self.ids), ("usado_em", "=", False), ("expira_em", ">", agora)])
        for registro in self.sudo():
            caiu = []
            if registro.codigo_hash and registro.codigo_expira and registro.codigo_expira > agora:
                caiu.append(self.env._("código do pedido"))
            if registro.acesso_hash:
                caiu.append(self.env._("acesso da página do pedido"))
            if registro._gz_acompanhar_validos(agora) or (
                    registro.acompanhar_hash and registro.acompanhar_expira
                    and registro.acompanhar_expira >= agora):
                caiu.append(self.env._("links pessoais do pedido"))
            if registro._gz_docs_tokens_validos(agora) or (
                    registro.docs_hash and registro.docs_expira and registro.docs_expira >= agora):
                caiu.append(self.env._("links de documentos"))
            if registro.retomada_hash and registro.retomada_expira \
                    and registro.retomada_expira >= agora:
                caiu.append(self.env._("link de retomada"))
            if registro.autenticacao_hash:
                caiu.append(self.env._("sessão de assinatura aberta"))
            registro.write({
                "codigo_hash": False, "codigo_expira": False, "edicao_codigo_pendente": False,
                "acesso_hash": False, "acompanhar_tokens": False, "acompanhar_hash": False,
                "acompanhar_expira": False, "docs_tokens": False, "docs_hash": False,
                "docs_expira": False, "retomada_hash": False, "retomada_expira": False,
                "autenticacao_hash": False,
            })
            convites = abertos.filtered(lambda c, r=registro: c.adesao_id == r)
            if convites:
                convites.write({"expira_em": _vencido(agora)})
                caiu.append(self.env._("convite de inclusão"))
            if caiu:
                registro.message_post(
                    body=self.env._("Links e códigos deste pedido deixaram de valer (%(m)s): %(c)s.",
                                    m=motivo, c=", ".join(caiu)),
                    message_type="notification", subtype_xmlid="mail.mt_note",
                    author_id=self.env.ref("base.partner_root").id)
                caiu_tudo += ["%s: %s" % (registro.name, item) for item in caiu]
        return caiu_tudo

    # ── A prova do pedido (ENG §2.6; usada só pelo servidor) ──────────
    def _gz_prova_do_celular(self):
        """A prova de que o celular do pedido é da pessoa, para o método único do núcleo
        (`prova` de `_gz_atualizar_contato`) — só quando o código confirmado neste pedido foi SÓ
        ao celular: aceito pelo WhatsApp para o celular atual (`celular_confirmado_wa`) e sem ir a
        e-mail nenhum (`email_codigo` vazio: senão o código podia ter sido lido no e-mail). Senão
        False. {"ref", "nome", "texto", "celular" (11 dígitos), "email": None}."""
        self.ensure_one()
        registro = self.sudo()
        celular = celular_valido(registro.celular)
        if not celular or registro.estado == "identificando" or not registro.celular_confirmado_wa \
                or registro.celular_nao_confirmado or registro.email_codigo:
            return False
        return {"ref": "%s,%s" % (registro._name, registro.id), "nome": registro.name or "",
                "texto": self.env._("código enviado só a este celular, pelo WhatsApp, e confirmado "
                                    "no pedido %s", registro.name or ""),
                "celular": celular, "email": None}

    def _gz_prova_do_email(self):
        """A prova de que o e-mail do pedido (`t_email`) é da pessoa: o código confirmado neste
        pedido foi a esse e-mail (`email_codigo`) e o servidor de e-mail o aceitou
        (`codigo_email_ok`). Senão False (o e-mail digitado que não recebeu o código não prova nada:
        FW2-M1). {"ref", "nome", "texto", "celular": None, "email"}."""
        self.ensure_one()
        registro = self.sudo()
        email = email_normalizado(registro.t_email)
        if not email or registro.estado == "identificando" or not registro.codigo_email_ok \
                or email_normalizado(registro.email_codigo) != email:
            return False
        return {"ref": "%s,%s" % (registro._name, registro.id), "nome": registro.name or "",
                "texto": self.env._("código enviado a este e-mail e confirmado no pedido %s",
                                    registro.name or ""),
                "celular": None, "email": email}

    # ── Número errado (item 13) ────────────────────────────────────────
    def _gz_chaves_erradas(self):
        """As chaves (`chave_celular`) dos números marcados como errados para a pessoa deste
        pedido: o deste pedido e os dos outros pedidos dela (o índice no contato,
        `gz_adesao_numeros_errados`: sem consulta por pedido nas listas)."""
        self.ensure_one()
        registro = self.sudo()
        chaves = {registro.numero_errado_chave} if registro.numero_errado_chave else set()
        if registro.titular_id:
            chaves |= registro.titular_id._gz_adesao_chaves_erradas()
        return chaves

    def _gz_numero_bloqueado(self):
        """O número para onde as mensagens deste pedido iriam foi marcado como errado (por este
        pedido ou por outro da mesma pessoa)? Enquanto o contato não muda, nada sai para ele."""
        self.ensure_one()
        chave = chave_celular(self._gz_destino_whatsapp_bruto() or "")
        return bool(chave) and chave in self._gz_chaves_erradas()

    def _gz_numero_errado_marca(self):
        """O pedido (este ou outro da mesma pessoa) que marcou como errado o número para onde as
        mensagens deste pedido iriam agora — ou vazio."""
        self.ensure_one()
        registro = self.sudo()
        chave = chave_celular(registro._gz_destino_whatsapp_bruto() or "")
        if not chave:
            return self.browse()
        if registro.numero_errado_chave == chave:
            return registro
        if not registro.titular_id:
            return self.browse()
        return registro.search([("titular_id", "=", registro.titular_id.id),
                                ("numero_errado_chave", "=", chave)],
                               order="numero_errado_em desc, id desc", limit=1)

    def _gz_numero_errado_texto(self):
        """"Número marcado como errado em dd/mm por Fulano. Atualize o contato para reenviar." (H3)
        — ou "" sem marca no destino de agora: a frase para a equipe."""
        self.ensure_one()
        marca = self._gz_numero_errado_marca()
        if not marca:
            return ""
        quando = self._gz_hora_local(marca.numero_errado_em, "%d/%m")
        if marca.numero_errado_por_id:
            return self.env._("Número marcado como errado em %(d)s por %(u)s. Atualize o contato "
                              "para reenviar.", d=quando, u=marca.numero_errado_por_id.name)
        return self.env._("Número marcado como errado em %s. Atualize o contato para reenviar.",
                          quando)

    def _gz_marcar_numero_errado(self, autor):
        """A recepção registrou que o número deste pedido não é da pessoa (ligou e atendeu outra
        pessoa). Guarda o número (a chave), derruba os links e os códigos que foram a ele
        (`_gz_revogar_credenciais`) e descarta o que estava na fila para o associado: nada mais
        sai para esse número, neste pedido nem nos outros da pessoa, até o contato mudar.
        `autor`: `res.users`. Devolve True."""
        self.ensure_one()
        registro = self.sudo()
        chave = chave_celular(registro._gz_destino_whatsapp_bruto() or "")
        if len(chave) < 12:
            raise UserError(self.env._("Este pedido não tem celular para marcar como errado."))
        agora = fields.Datetime.now()
        registro.write({"numero_errado_chave": chave, "numero_errado_em": agora,
                        "numero_errado_por_id": autor.id if autor else False})
        registro.titular_id._gz_adesao_marcar_chaves(acrescentar={chave})
        quem = autor.name if autor else self.env._("a recepção")
        registro._gz_revogar_credenciais(self.env._("número marcado como errado por %s", quem))
        for envio in registro.envio_ids.filtered(
                lambda e: e.destinatario == "solicitante" and e.estado in ESTADOS_ENVIO_ABERTOS):
            envio._gz_descartar(self.env._("número marcado como errado pela recepção"))
        titular = registro.titular_id
        if titular and chave == chave_celular(titular.phone or ""):
            # revisão do N2b (Menor 9): o convite da ficha (sem pedido) foi a este número — o do
            # cadastro — e deixa de valer, como na troca de contato
            convites = self.env["gz.clinica.adesao.convite"].sudo().search([
                ("titular_id", "=", titular.id), ("usado_em", "=", False),
                ("expira_em", ">", agora)])
            if convites:
                convites.write({"expira_em": _vencido(agora)})
            # ... e os links de cópia de termo da pessoa (re-revisão, Importante 3)
            self.env["gz.clinica.adesao.copia"]._gz_revogar_da_pessoa(
                titular, self.env._("número marcado como errado"))
        # sem os dígitos do número (revisão do N2b, Menor 4; CD-2)
        registro.message_post(
            body=self.env._(
                "Número errado, registrado por %(u)s em %(q)s: nada mais vai para este número. "
                "Para seguir, atualize o contato.", u=quem, q=registro._gz_hora_local(agora)),
            message_type="notification", subtype_xmlid="mail.mt_note",
            author_id=autor.partner_id.id if autor else self.env.ref("base.partner_root").id)
        return True

    def _gz_desfazer_numero_errado(self, autor):
        """O "Desfazer" do número errado (PRD padrão 10): a marca sai. Os links e códigos que
        caíram continuam caídos (o reenvio gera outros). Devolve True se havia marca."""
        self.ensure_one()
        registro = self.sudo()
        chave = registro.numero_errado_chave
        if not chave:
            return False
        registro.write({"numero_errado_chave": False, "numero_errado_em": False,
                        "numero_errado_por_id": False})
        titular = registro.titular_id
        # em `sudo` (revisão do N2b, Menor 1): o campo é do servidor e as regras por empresa não
        # podem esconder o pedido de outra unidade que ainda marca o número
        if titular and not registro.search_count([("titular_id", "=", titular.id),
                                                  ("numero_errado_chave", "=", chave)]):
            titular._gz_adesao_marcar_chaves(tirar={chave})
        registro.message_post(
            body=self.env._("Número errado desfeito por %s.",
                            autor.name if autor else self.env._("a recepção")),
            message_type="notification", subtype_xmlid="mail.mt_note",
            author_id=autor.partner_id.id if autor else self.env.ref("base.partner_root").id)
        return True

    # ── A troca de contato chegou ao pedido (gancho `_gz_contato_trocado`) ──
    def _gz_contato_trocado_no_pedido(self, troca):
        """O contato do titular deste pedido foi trocado (`troca`, já confirmada; o contato novo
        já está no cadastro): os links e códigos do pedido caem; o celular e o e-mail do pedido
        passam ao novo quando eram o antigo (ou estavam vazios); a troca de celular que esperava
        a confirmação da equipe (C1-1) fica resolvida se o número novo é o do pedido; o termo que
        esperava a assinatura (sem recusa nem prazo vencido) vai de novo, ao contato novo: UM
        "assinar" por troca, manual (a troca é ato da equipe: sai também no modo restrito) — a
        reentrega do link que a ponte `gz_contratos_clinica` faz na mesma troca não põe outro na
        fila (`_gz_sign_entrega_propria`). Devolve o que caiu ou mudou de destino."""
        self.ensure_one()
        registro = self.sudo()
        troca = troca.sudo()
        resultado = registro._gz_revogar_credenciais(
            self.env._("contato do cadastro atualizado (%s)", troca.name))
        vals, mudou = {}, []
        if troca.trocou_celular:
            novo = celular_valido(troca.novo_telefone)
            antes = so_digitos(registro.celular)[-11:]
            if novo and antes != novo and (not antes or chave_celular(antes) == chave_celular(
                    troca.antigo_telefone or "")):
                vals.update(celular=novo, celular_confirmado_wa=True, celular_nao_confirmado=False,
                            celular_novo_pendente=False)
                mudou.append(self.env._("celular"))
        if troca.trocou_email and troca.novo_email:
            antes = email_normalizado(registro.t_email)
            if antes != email_normalizado(troca.novo_email) and (
                    not antes or antes == email_normalizado(troca.antigo_email)):
                vals["t_email"] = troca.novo_email
                mudou.append(self.env._("e-mail"))
        if vals:
            registro.write(vals)
            registro.message_post(
                body=self.env._("O %(o)s do pedido passou a ser o do cadastro, atualizado em %(t)s.",
                                o=" e o ".join(mudou), t=troca.name),
                message_type="notification", subtype_xmlid="mail.mt_note",
                author_id=self.env.ref("base.partner_root").id)
            resultado.append(self.env._("%(p)s: %(o)s do pedido passou ao novo",
                                        p=registro.name, o=" e ".join(mudou)))
        if registro.estado not in ESTADOS_ABERTOS:
            return resultado
        if registro.tipo == "inclusao" and registro.troca_celular \
                and not registro.troca_confirmada_em and registro.celular \
                and chave_celular(registro.celular) == chave_celular(
                    registro.titular_id.phone or ""):
            # C1-1: o celular novo do pedido virou o do cadastro pelo "Atualizar contato" — a
            # troca de número que a equipe confirmaria está resolvida (o termo nasce e vai a ele).
            registro._gz_troca_de_celular_resolvida(troca.autor_id, troca)
            resultado.append(self.env._("%s: troca de celular do pedido resolvida", registro.name))
            return resultado
        termos = registro._gz_termos_a_assinar()
        if not termos or registro._gz_termo_com_problema()[1]:
            # Recusado ou vencido: nada — o termo novo é da equipe ("Reenviar"), como na ponte.
            return resultado
        na_fila = registro.envio_ids.filtered(
            lambda e: e.destinatario == "solicitante" and e.estado in ESTADOS_ENVIO_ABERTOS
            and e.momento in COM_LINK_PEDIDO)
        bloqueio = next((texto for texto in (t._gz_termo_bloqueio_envio() for t in termos)
                         if texto), "")
        if bloqueio:
            # Revisão do N2b (Importante 3; ENG §2.12): o termo de ALTO IMPACTO na espera de 7
            # dias (ou a pessoa sem mensagens) não vai pelo link ao contato recém-trocado — a regra
            # da ponte (`gz.contrato._gz_termo_bloqueio_envio`). Nada de "assinar"; o que esperava
            # na fila com o link do pedido também não sai; a equipe fica sabendo.
            for envio in na_fila:
                envio._gz_descartar(self.env._("espera de segurança depois da troca de contato"))
            registro.message_post(
                body=self.env._("O contato do titular foi atualizado (%(t)s): o link do pedido não "
                                "foi reenviado. %(b)s", t=troca.name, b=bloqueio),
                message_type="notification", subtype_xmlid="mail.mt_note",
                author_id=self.env.ref("base.partner_root").id)
            resultado.append(self.env._("%s: sem reenvio do termo por segurança", registro.name))
            return resultado
        if not na_fila:
            # O termo que esperava vai de novo, ao contato novo (o que já estava na fila sai
            # para o número de agora, com um link novo: nada a acrescentar).
            registro._gz_avisar("assinar", chave="assinar:troca:%s" % troca.name, manual=True)
            resultado.append(self.env._("%s: termo reenviado ao contato novo", registro.name))
        return resultado


class ResPartnerContatoAdesao(models.Model):
    _inherit = "res.partner"

    gz_adesao_numeros_errados = fields.Char(
        readonly=True, copy=False, groups="base.group_system",
        help="Os números (chave DDI + DDD + 8 dígitos) que a recepção marcou como errados nos "
             "pedidos desta pessoa: nenhuma mensagem do autoatendimento vai a eles.")

    def _gz_contato_protegido(self):
        """O contato nascido no pedido é dado do pedido até a aprovação (a correção do pedido o
        acompanha, `_gz_corrigir_titular`): não é protegido. É ele quando as três coisas valem —
        a marca do servidor `gz_cadastro_pendente`, nenhum vínculo de TITULAR ativo (só o do
        pedido, esperando a aprovação) e um pedido aberto que criou este contato
        (`titular_criado`). Faltou uma, o do núcleo (revisão do N2b, Importante 1: a marca sozinha
        tirava a proteção de um titular ativo)."""
        self.ensure_one()
        pessoa = self.sudo()
        if not pessoa.gz_cadastro_pendente:
            return super()._gz_contato_protegido()
        titular_ativo = self.env["gz.clinica.paciente.convenio"].sudo().search_count([
            ("paciente_id", "=", pessoa.id), ("tipo_titularidade", "=", "titular"),
            ("ativo", "=", True)], limit=1)
        do_pedido = self.env["gz.clinica.adesao"].sudo().search_count([
            ("titular_id", "=", pessoa.id), ("titular_criado", "=", True),
            ("estado", "in", ABERTOS_PARA_TROCA)], limit=1)
        if do_pedido and not titular_ativo:
            return False
        return super()._gz_contato_protegido()

    def _gz_contato_trocado(self, troca):
        """Os pedidos abertos de quem trocou o contato (`titular_id`): cada um derruba as
        credenciais e segue o contato novo (`_gz_contato_trocado_no_pedido`); os convites de
        inclusão abertos para esta pessoa expiram (foram ao contato antigo), e os links de cópia
        de termo também (re-revisão, Importante 3); o número que um pedido marcou como errado e
        agora é o confirmado na troca deixa de ser errado. ANTES de tudo (antes de qualquer
        recálculo), os leads do CRM ligados à pessoa recebem o contato novo sem rastro
        (`_gz_adesao_leads_sem_rastro`)."""
        self._gz_adesao_leads_sem_rastro()
        revogados = list(super()._gz_contato_trocado(troca) or [])
        sem_marca = self.with_context(**{MARCA_TROCA: None}).sudo()
        Adesao = sem_marca.env["gz.clinica.adesao"].sudo()
        agora = fields.Datetime.now()
        pedidos = Adesao.search([("titular_id", "in", sem_marca.ids),
                                 ("estado", "in", ABERTOS_PARA_TROCA)], order="id")
        for pedido in pedidos:
            revogados += pedido._gz_contato_trocado_no_pedido(troca)
        convites = sem_marca.env["gz.clinica.adesao.convite"].sudo().search([
            ("titular_id", "in", sem_marca.ids), ("usado_em", "=", False),
            ("expira_em", ">", agora)])
        if convites:
            convites.write({"expira_em": _vencido(agora)})
            revogados.append(self.env._("convite de inclusão de dependentes"))
        if sem_marca.env["gz.clinica.adesao.copia"]._gz_revogar_da_pessoa(
                sem_marca, self.env._("contato do cadastro atualizado (%s)", troca.sudo().name)):
            revogados.append(self.env._("link de cópia de termo"))
        if troca.sudo().trocou_celular:
            # o número confirmado agora deixa de ser "errado" nos pedidos desta pessoa
            chaves = {chave_celular(parceiro.phone or "") for parceiro in sem_marca} - {""}
            Adesao.search([("titular_id", "in", sem_marca.ids),
                           ("numero_errado_chave", "in", list(chaves))]).write(
                {"numero_errado_chave": False, "numero_errado_em": False,
                 "numero_errado_por_id": False})
            sem_marca._gz_adesao_marcar_chaves(tirar=chaves)
        return revogados

    def _gz_adesao_leads_sem_rastro(self):
        """O CRM e a troca (re-revisão do N2b): o e-mail e o telefone do lead são campos
        RASTREADOS calculados do contato (`crm.lead._compute_email_from` / `_compute_phone`), e o
        recálculo de campo rastreado escreve no histórico do lead "contato anterior → novo"
        (`mail.thread._compute_field_value`, Odoo 19) — o contato anterior à vista de todo
        interno (CD-2). Aqui, antes de qualquer recálculo, os leads desta pessoa são recalculados
        sem rastro (`mail_notrack`): o valor novo entra e o recálculo pendente se cumpre sem
        histórico. Devolve os leads."""
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False, mail_notrack=True,
                                                        tracking_disable=True)
        leads = Lead.search([("partner_id", "in", self.ids)])
        leads.mapped("email_from")
        leads.mapped("phone")
        return leads

    def _gz_contato_conferir_juncao(self, origens):
        """O "Juntar contatos" do Odoo com o contato de um PRÉ-CADASTRO do autoatendimento ainda
        aberto (a marca `gz_cadastro_pendente` e o pedido aberto que o criou): recusa com o
        motivo — o pedido depende desse contato até a aprovação, que o passa ao cadastro certo
        (A1). Re-revisão, Menor 4."""
        pendentes = (self | origens).sudo().filtered("gz_cadastro_pendente")
        if pendentes:
            pedido = self.env["gz.clinica.adesao"].sudo().search([
                ("titular_id", "in", pendentes.ids), ("titular_criado", "=", True),
                ("estado", "in", ABERTOS_PARA_TROCA)], order="id desc", limit=1)
            if pedido:
                raise UserError(self.env._(
                    "%(n)s é o contato de um pré-cadastro do autoatendimento (%(p)s), ainda sem "
                    "aprovação: aprove ou encerre o pedido antes de juntar contatos.",
                    n=pedido.titular_id.name, p=pedido.name))
        return super()._gz_contato_conferir_juncao(origens)

    def _gz_adesao_chaves_erradas(self):
        """As chaves dos números marcados como errados nos pedidos desta pessoa (item 13) — o
        índice `gz_adesao_numeros_errados` (lido junto com o contato: nada de consulta por linha)."""
        self.ensure_one()
        return {chave for chave in (self.sudo().gz_adesao_numeros_errados or "").split(",")
                if chave}

    def _gz_adesao_marcar_chaves(self, acrescentar=(), tirar=()):
        """Mantém o índice dos números errados destas pessoas (só o servidor)."""
        for pessoa in self.sudo():
            atuais = pessoa._gz_adesao_chaves_erradas()
            novas = (atuais | set(acrescentar)) - set(tirar)
            if novas != atuais:
                pessoa.gz_adesao_numeros_errados = ",".join(sorted(novas)) or False
        return True

    def _gz_adesao_numero_errado(self):
        """O celular do cadastro desta pessoa foi marcado como errado num pedido dela? (para as
        mensagens à PESSOA — protocolo, 2ª via — e para as telas: "Número errado")."""
        self.ensure_one()
        chave = chave_celular(self.sudo().phone or "")
        return bool(chave) and chave in self._gz_adesao_chaves_erradas()

    def _gz_adesao_convenio_da_unidade(self, empresa):
        """O convênio de que esta pessoa é titular ativa — o da `empresa` primeiro (cada unidade
        tem o seu) —, ou vazio (dependente, ou sem vínculo ativo)."""
        self.ensure_one()
        vinculos = self.env["gz.clinica.paciente.convenio"].sudo().search([
            ("paciente_id", "=", self.id), ("tipo_titularidade", "=", "titular"),
            ("ativo", "=", True)], order="id desc")
        da_unidade = vinculos.filtered(lambda v: v.convenio_id.convenio_company_id == empresa)
        return (da_unidade or vinculos)[:1].convenio_id


class ResCompanyContatoAdesao(models.Model):
    _inherit = "res.company"

    def _gz_contato_nome_unidade(self):
        """O nome da unidade como o associado o lê nas mensagens e páginas do autoatendimento."""
        self.ensure_one()
        return self._gz_adesao_nome_unidade() or super()._gz_contato_nome_unidade()

    def _gz_contato_telefone_unidade(self):
        """O WhatsApp da recepção DESTA unidade (o mesmo do rodapé das mensagens)."""
        self.ensure_one()
        return self._gz_adesao_recepcao()["numero"] or super()._gz_contato_telefone_unidade()

    def _gz_contato_responsaveis(self):
        """Os responsáveis da unidade no autoatendimento (os que recebem as tarefas dos pedidos).
        Obra 2811 (F2.2, ENG-4/ENG-B2): só os ATIVOS e INTERNOS — a lista é lida sem o filtro de
        arquivados (o `active_test` de quem chama não decide) e o usuário de portal fica de fora:
        a tarefa a quem saiu da clínica ninguém vê. Sem nenhum: a regra do NÚCLEO (os gestores
        ativos e internos da unidade; sem eles, o administrador). Decisão do coordenador (28/11):
        nenhuma das 5 unidades tem responsável cadastrado na produção, e o núcleo já mandava
        falecimento, multa e troca aos gestores — a regra única mantém isso e faz o "Registrar para
        o gestor" chegar a um gestor (a decisão de 09/11 dizia "o administrador" quando a regra
        era recusar; o dono confirma — custo de mudar: uma linha). Com a adesão instalada, esta é a
        regra única de quem recebe a tarefa do gestor (núcleo e autoatendimento)."""
        self.ensure_one()
        return self._gz_adesao_responsaveis_validos() or super()._gz_contato_responsaveis()

    def _gz_adesao_responsaveis_validos(self):
        """Os "Responsáveis" cadastrados na unidade que podem receber tarefa: ativos e internos."""
        self.ensure_one()
        responsaveis = self.sudo().with_context(active_test=False).gz_adesao_responsavel_ids
        return responsaveis.filtered(lambda u: u.active and u._is_internal()).with_env(self.env)
