# -*- coding: utf-8 -*-
"""Aceite do contrato de adesão (23/09/2026).

A permanência e a multa só se sustentam se a clínica PROVAR que o
associado conheceu as condições antes de aderir. Não havia registro disso.

Três meios, um registro só (`gz_registrar_aceite`):

* **assinatura eletrônica** — o termo em PDF vai pelo `gz_sign`; ao
  concluir, o aceite é gravado sozinho (`_gz_sign_concluido`). Ligação
  suave, o padrão do consentimento: sem o `gz_sign`, a clínica segue;
* **código** — 6 dígitos ao celular e ao e-mail do CADASTRO do titular,
  que os informa à recepção. Guardado só o HASH, com validade e teto de
  tentativas. O WhatsApp mora na ponte `gz_clinica_whatsapp`. Obra 0811
  (ENG-CONTATO-8): o destino é sempre o contato do cadastro, nunca um
  número digitado pela equipe — quem digitava o próprio celular recebia o
  código e registrava o aceite (a base da multa) no lugar do titular. E o
  método diz o que aconteceu (Q12): pelos dois canais é "codigo", não
  "whatsapp";
* **presencial** — termo impresso, assinado e anexado.

**Obra 2811 (F3.1, conselho ENG-1/ODO-3/PRD-2, dono 28/11/2026): o aceite paralelo do vínculo está
CONGELADO.** Em produção, 0 aceites por código (62 presenciais, todos pelo termo; 282 por
assinatura). O assistente "Registrar aceite" fica só com o termo impresso e assinado; o código e a
assinatura antiga (`action_gz_aceite_assinatura`, o pedido do `gz_sign` sobre o vínculo) saem da
tela. O servidor recusa o código (`ACEITE_POR_CODIGO_CONGELADO`, `TEXTO_CODIGO_CONGELADO`). Os
campos `aceite_codigo_*` e os valores de `aceite_metodo` ficam: são o histórico. O caminho que tem
uso — `gz_registrar_aceite`, chamado pelo efeito do termo (`gz_contratos_clinica`), pela troca de
cooperativa e pela transferência — não muda. Remoção do código congelado: numa obra futura, se o
uso continuar em 0 por 60 dias.

**Sem aceite, a multa não é cobrada.** É o que o direito exige, e o
sistema impede a cobrança indevida em vez de depender de alguém lembrar.

A readesão abre contrato novo e pede aceite novo; a transferência de
titularidade também — quem passa a responder pela família precisa ter
aceitado.
"""
import hashlib
import secrets
from datetime import timedelta

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import codigo_dois_canais as canais
from .gz_marcas import MARCA, gz_marca

VALIDADE_CODIGO_MIN = 30
TENTATIVAS_MAX = 5
#: FW2b: códigos do aceite por contrato por dia, e o mesmo destino em menos que isto = o mesmo
#: envio (duplo clique, "Reenviar" em seguida)
CODIGOS_POR_DIA = 5
INTERVALO_S = 30
#: Obra 2811 (F3.1): o aceite por código está congelado — o servidor recusa enviar e confirmar.
#: Os testes do código congelado (que sai numa obra futura) o descongelam com `patch`.
ACEITE_POR_CODIGO_CONGELADO = True
TEXTO_CODIGO_CONGELADO = (
    "O aceite por código foi desativado. O contrato é aceito pelo termo: assinado "
    "eletronicamente ou impresso e assinado à mão. Os aceites por código já registrados "
    "continuam valendo.")
#: os dois formatos da prova do aceite por código ANTES da obra 0811 (com o contato no texto)
PREFIXO_ANTIGO_ENVIADO = "Código enviado a "
PREFIXO_ANTIGO_CONFIRMADO = "Código confirmado — "
CAMPOS_DO_ACEITE = {"aceite_estado", "aceite_em", "aceite_metodo",
                    "aceite_evidencia", "aceite_evidencia_contato", "aceite_documento",
                    "aceite_documento_nome"}


class VinculoAceite(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    aceite_estado = fields.Selection(
        [("pendente", "Pendente"), ("aceito", "Aceito")],
        string="Aceite do contrato", default="pendente", readonly=True,
        copy=False,
        help="Aceito = o titular conheceu e aceitou as condições do plano "
             "(permanência, multa, trocas, prazos). Sem aceite, a multa "
             "por saída antecipada não é cobrada.")
    aceite_em = fields.Datetime(readonly=True, copy=False,
                                help="Quando o aceite foi registrado.")
    aceite_metodo = fields.Selection([
        ("assinatura", "Assinatura eletrônica"),
        # Q12 (obra 0811): o MESMO código pelos dois canais — digitá-lo não prova qual dos dois
        # chegou; a prova diz só o que aconteceu.
        ("codigo", "Código enviado por WhatsApp e e-mail; aceito pelos provedores"),
        ("whatsapp", "Código por WhatsApp"),
        ("email", "Código por e-mail (o WhatsApp não aceitou o envio)"),
        ("presencial", "Termo impresso e assinado"),
    ], readonly=True, copy=False, help="Como o titular aceitou.")
    aceite_evidencia = fields.Char(
        readonly=True, copy=False,
        help="A prova: pedido de assinatura, por quais canais o código foi (sem o contato) "
             "ou termo anexado.")
    # Obra 0811 (CD-2): o celular e o e-mail para onde o código do aceite foi, INTEIROS (a prova
    # numa disputa). Depois de uma troca de contato, são o contato anterior — só o administrador
    # lê (Q13). Antes, iam dentro de `aceite_evidencia` (e do evento "aceite" do vínculo), que
    # todo mundo que lê o vínculo lê.
    aceite_evidencia_contato = fields.Char(
        "Aceite: para onde o código foi", readonly=True, copy=False,
        groups="base.group_system",
        help="O celular e o e-mail do cadastro que receberam o código do aceite, com o "
             "resultado de cada canal.")
    aceite_documento = fields.Binary(
        attachment=True, readonly=True, copy=False,
        help="O termo assinado (eletrônico ou digitalizado).")
    aceite_documento_nome = fields.Char(readonly=True, copy=False,
                                        help="Nome do arquivo do termo.")
    aceite_codigo_hash = fields.Char(readonly=True, copy=False,
                                     groups="base.group_system")
    aceite_codigo_validade = fields.Datetime(readonly=True, copy=False,
                                             groups="base.group_system")
    aceite_codigo_tentativas = fields.Integer(readonly=True, copy=False,
                                              groups="base.group_system")
    # FW2b (22/10/2026): o código do aceite pelos dois canais — o resultado do último envio.
    # Obra 0811 (N1a, CD-2): guarda o celular e o e-mail INTEIROS (a política de máscara de
    # 27/10/2026); depois de uma troca de contato, seriam o contato anterior — só o administrador
    # lê (o sistema lê em `sudo`).
    aceite_codigo_canais = fields.Char(
        string="Último código do aceite: envio", readonly=True, copy=False,
        groups="base.group_system",
        help="WhatsApp aceito (ou não) pelo provedor e e-mail aceito (ou não) pelo servidor de "
             "e-mail.")
    aceite_codigo_whatsapp_ok = fields.Boolean(readonly=True, copy=False,
                                               groups="base.group_system")
    # Q12 (obra 0811): o e-mail também aceitou o envio do último código — com o WhatsApp, o
    # método do aceite é "codigo" (os dois canais), não "whatsapp".
    aceite_codigo_email_ok = fields.Boolean(readonly=True, copy=False,
                                            groups="base.group_system")
    aceite_codigo_aviso = fields.Char(readonly=True, copy=False, groups="base.group_system")
    aceite_codigo_destinos = fields.Char(readonly=True, copy=False, groups="base.group_system")
    aceite_codigo_enviado_em = fields.Datetime(readonly=True, copy=False,
                                               groups="base.group_system")
    aceite_codigo_envios = fields.Integer(readonly=True, copy=False, groups="base.group_system")
    aceite_codigo_envios_desde = fields.Datetime(readonly=True, copy=False,
                                                 groups="base.group_system")
    gz_aceite_assinatura_estado = fields.Selection(
        [("indisponivel", "Assinatura não instalada"),
         ("nenhum", "Sem assinatura"), ("rascunho", "Rascunho"),
         ("enviado", "Aguardando assinatura"), ("assinado", "Assinado"),
         ("recusado", "Recusado"), ("cancelado", "Cancelado")],
        string="Assinatura do termo", compute="_compute_gz_aceite_assinatura",
        help="Situação do pedido de assinatura eletrônica do termo.")

    def _compute_gz_aceite_assinatura(self):
        # Mesmo desenho do consentimento: não armazenado, porque o estado
        # vive no pedido; o guard deixa a clínica rodar sem o gz_sign.
        disponivel = "gz.sign.servico" in self.env
        for v in self:
            v.gz_aceite_assinatura_estado = self.env[
                "gz.sign.servico"].gz_situacao(v) \
                if disponivel and isinstance(v.id, int) else "indisponivel"

    def _gz_aceite_pelos_meios_proprios(self):
        """A gravação vem de um dos meios próprios do aceite (`gz_registrar_aceite`,
        `gz_aceite_reabrir`)? Só eles marcam: `sudo` + a sentinela do servidor (`gz_marcas.py`).

        FF3B (19/10/2026, 1910b; a classe da F2-M1): a marca `gz_aceite_interno` só vale no
        caminho do servidor (`sudo`) — ela vem do CONTEXTO, que numa RPC é do cliente: a recepção
        regravava o aceite (de volta a "pendente" — e sem aceite a multa não é cobrada). FF3c: e
        só a sentinela vale — um botão que eleva a `sudo` levaria junto a marca forjada."""
        return bool(self.env.su and gz_marca(self.env, "gz_aceite_interno"))

    def _gz_recusar_aceite_fora_dos_meios(self):
        raise UserError(_(
            "O aceite do contrato só é registrado pelos meios próprios "
            "(assinatura, código ou termo presencial)."))

    def _gz_recusar_codigo_congelado(self):
        """Obra 2811 (F3.1): o aceite por código não se envia nem se confirma mais."""
        if ACEITE_POR_CODIGO_CONGELADO:
            raise UserError(self.env._(TEXTO_CODIGO_CONGELADO))

    @api.model_create_multi
    def create(self, vals_list):
        # FF3c (19/10/2026, 1910b; pendência D da FF3b): o vínculo NASCE sem aceite. Criar já
        # "aceito" (com método e evidência quaisquer) pela RPC deixava a multa cobrável sem prova
        # nenhuma — o `write` travava, o `create` não. A mesma trava e a mesma mensagem do `write`:
        # os campos do aceite no `vals`, ou chegando pelo padrão (`default_` do contexto,
        # `ir.default` — entram no `create` do ORM, depois desta conferência), só pelos meios
        # próprios. Nenhum caminho da suíte cria vínculo com eles.
        meios_proprios = self._gz_aceite_pelos_meios_proprios()
        if not meios_proprios and any(CAMPOS_DO_ACEITE & set(vals) for vals in vals_list):
            self._gz_recusar_aceite_fora_dos_meios()
        vinculos = super().create(vals_list)
        if not meios_proprios and vinculos.sudo().filtered(
                lambda v: v.aceite_estado != "pendente" or any(
                    v[campo] for campo in CAMPOS_DO_ACEITE - {"aceite_estado"})):
            self._gz_recusar_aceite_fora_dos_meios()
        return vinculos

    def write(self, vals):
        # Aceite registrado é prova: não se reescreve. A readesão e a
        # transferência limpam por caminho próprio (`gz_aceite_reabrir`).
        if CAMPOS_DO_ACEITE & set(vals) and not self._gz_aceite_pelos_meios_proprios():
            self._gz_recusar_aceite_fora_dos_meios()
        return super().write(vals)

    # ── Registro único ────────────────────────────────────────────────
    # API em Python (assistente do aceite, gz_sign, ponte dos termos), não RPC: grava em `sudo`
    # o que é prova do contrato — `@api.private` (INTA4, 16/10/2026, item A.5).
    @api.private
    def gz_registrar_aceite(self, metodo, evidencia, documento=None,
                            nome_documento=None, destinos=None):
        """`evidencia`: o texto da prova que quem lê o vínculo lê — nunca com o contato da
        pessoa (CD-2). `destinos`: para onde o código foi, inteiro — só o administrador lê."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_registrar_aceite")
        self.ensure_one()
        if self.tipo_titularidade != "titular":
            raise UserError(_("O contrato é aceito pelo titular."))
        if self.aceite_estado == "aceito":
            return False
        vals = {"aceite_estado": "aceito", "aceite_em": fields.Datetime.now(),
                "aceite_metodo": metodo, "aceite_evidencia": evidencia,
                "aceite_evidencia_contato": destinos or False}
        if documento:
            vals.update({"aceite_documento": documento,
                         "aceite_documento_nome": nome_documento
                         or "termo_adesao.pdf"})
        self.sudo().with_context(gz_aceite_interno=MARCA).write(vals)
        rotulo = dict(self._fields["aceite_metodo"].selection).get(metodo)
        self._gz_evento("aceite", motivo="%s — %s" % (rotulo, evidencia))
        # Nota na ficha: sem a marcação, a regra do histórico clínico
        # recusava a nota — e a RECEPÇÃO não conseguia registrar o aceite.
        self.paciente_id.with_context(gz_registro_clinico=True).message_post(
            body=Markup(_(
            "✅ <b>Contrato aceito</b> (%(m)s) — plano %(p)s.")) % {
            "m": rotulo, "p": self.plano_id.name or "-"},
            subtype_xmlid="mail.mt_note")
        return True

    # ── CD-2 nos aceites antigos (obra 0811, pós-migração 19.0.85.0.0) ──────
    @api.model
    def _gz_migrar_evidencias_aceite(self):
        """Os aceites por código gravados ANTES da obra 0811 levam o contato no texto da prova —
        "Código enviado a <telefone digitado, inteiro>" (antes da FW2b) ou "Código confirmado —
        WhatsApp ****0077: …; e-mail m•••@…" (FW2b) —, e o mesmo texto foi copiado para o motivo do
        evento "aceite" do vínculo. Quem lê o vínculo lia o contato que, depois de uma troca, é o
        anterior (CD-2). Aqui: o texto inteiro vai para `aceite_evidencia_contato` (só o
        administrador), a prova legível fica neutra e o motivo dos eventos "aceite" desses vínculos
        é reescrito por SQL (o histórico do contrato não se altera pelo ORM). Idempotente. Devolve
        `{"antes", "migrados", "eventos", "depois"}` (a contagem para o log)."""
        dominio = [("aceite_metodo", "in", ("whatsapp", "email")), "|",
                   ("aceite_evidencia", "=like", PREFIXO_ANTIGO_ENVIADO + "%"),
                   ("aceite_evidencia", "=like", PREFIXO_ANTIGO_CONFIRMADO + "%")]
        Vinculo = self.sudo().with_context(active_test=False)
        vinculos = Vinculo.search(dominio)
        antes, eventos = len(vinculos), 0
        neutra = _("Código confirmado (registro anterior à versão 19.0.85). Para onde o código "
                   "foi: só o administrador vê.")
        for vinculo in vinculos:
            antigo = vinculo.aceite_evidencia
            vinculo.with_context(gz_aceite_interno=MARCA).write({
                "aceite_evidencia": neutra,
                "aceite_evidencia_contato": vinculo.aceite_evidencia_contato or antigo})
            self.env.cr.execute(
                "UPDATE gz_clinica_vinculo_evento SET motivo = replace(motivo, %s, %s) "
                "WHERE vinculo_id = %s AND tipo = 'aceite' AND position(%s in motivo) > 0",
                (antigo, neutra, vinculo.id, antigo))
            eventos += self.env.cr.rowcount
        self.env["gz.clinica.vinculo.evento"].invalidate_model(["motivo"])
        return {"antes": antes, "migrados": len(vinculos), "eventos": eventos,
                "depois": Vinculo.search_count(dominio)}

    # API em Python (assistente do aceite, gz_sign, ponte dos termos), não RPC: grava em `sudo`
    # o que é prova do contrato — `@api.private` (INTA4, 16/10/2026, item A.5).
    @api.private
    def gz_aceite_reabrir(self):
        """Contrato novo (readesão) ou novo responsável: aceite de novo."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_aceite_reabrir")
        # C2/ODO-1 (onda 1, 24/11/2026): nada se apaga do aceite. Gravar `aceite_documento: False`
        # num `Binary(attachment=True)` APAGA o anexo (Odoo 19, `odoo/orm/fields_binary.py`,
        # `write` → `atts.unlink()`): o termo assinado do contrato anterior — a prova da multa —
        # sumia. Antes de limpar, o documento passa a um anexo próprio do vínculo.
        self._gz_preservar_aceite_documento()
        self.sudo().with_context(gz_aceite_interno=MARCA).write({
            "aceite_estado": "pendente", "aceite_em": False,
            "aceite_metodo": False, "aceite_evidencia": False,
            "aceite_evidencia_contato": False, "aceite_documento": False, "aceite_documento_nome": False})

    @api.private
    def _gz_preservar_aceite_documento(self):
        """Copia o documento do aceite (o anexo do campo `aceite_documento`) para um `ir.attachment`
        SEM `res_field`, no mesmo vínculo, chamado "Aceite anterior — <data> — <método> — <arquivo>",
        e registra a cópia na ficha do titular. O anexo solto do vínculo não se troca nem se apaga
        (`prontuario_inviolavel.py`, `AnexoClinicoInviolavel`). Sem documento, nada a fazer.
        Devolve os anexos criados."""
        Anexo = self.env["ir.attachment"].sudo()
        criados = Anexo.browse()
        for vinculo in self.sudo():
            if not vinculo.id:
                continue
            originais = Anexo.search([
                ("res_model", "=", vinculo._name), ("res_field", "=", "aceite_documento"),
                ("res_id", "=", vinculo.id)])
            for original in originais:
                quando = fields.Datetime.context_timestamp(
                    vinculo, vinculo.aceite_em or original.create_date).strftime("%d/%m/%Y %H:%M")
                metodo = dict(vinculo._fields["aceite_metodo"].selection).get(
                    vinculo.aceite_metodo) or _("método não informado")
                arquivo = vinculo.aceite_documento_nome or "termo_adesao.pdf"
                nome = _("Aceite anterior — %(d)s — %(m)s — %(a)s") % {
                    "d": quando, "m": metodo, "a": arquivo}
                copia = Anexo.create({
                    "name": nome, "res_model": vinculo._name, "res_id": vinculo.id,
                    "type": "binary", "raw": original.raw, "mimetype": original.mimetype,
                    "description": _("Prova do aceite anterior (%(m)s, %(d)s): %(e)s") % {
                        "m": metodo, "d": quando, "e": vinculo.aceite_evidencia or "-"},
                })
                criados |= copia
                vinculo.paciente_id.with_context(gz_registro_clinico=True).message_post(
                    body=Markup(_(
                        "📎 <b>Aceite anterior preservado</b>: o termo do contrato (%(m)s, "
                        "%(d)s) ficou no vínculo como «%(n)s» antes de o aceite ser reaberto.")) % {
                        "m": metodo, "d": quando, "n": nome},
                    subtype_xmlid="mail.mt_note")
        return criados

    # ── Multa só com aceite ───────────────────────────────────────────
    # API em Python (assistente do aceite, gz_sign, ponte dos termos), não RPC: grava em `sudo`
    # o que é prova do contrato — `@api.private` (INTA4, 16/10/2026, item A.5).
    def _gz_multa_da_familia(self, data=None):
        """Sem aceite, a multa da família não é cobrada. Obra ARQ F3: na regra única da multa
        (`_gz_multa_da_familia`), para valer igual no total (`gz_calcular_multa`) e por pessoa
        (`gz_multa_por_pessoa`, S6). A multa própria do dependente (S2) é do termo dele, à parte."""
        self.ensure_one()
        if self.aceite_estado != "aceito":
            return 0.0, 0, []
        return super()._gz_multa_da_familia(data)

    def _gz_readesao(self):
        resultado = super()._gz_readesao()
        self.gz_aceite_reabrir()
        return resultado

    # API em Python (assistente do aceite, gz_sign, ponte dos termos), não RPC: grava em `sudo`
    # o que é prova do contrato — `@api.private` (INTA4, 16/10/2026, item A.5).
    @api.private
    def gz_transferir_titularidade(self, novo, antigo_fica="sai", motivo=None, **dados):
        """O2B (C5/SEG-4, D7: "o novo titular assina ANTES"). Antes, o aceite do novo voltava a
        "pendente" DEPOIS do fato — e sem aceite a multa não é cobrada: o novo cancelava em seguida
        sem multa (a fuga). Agora o termo assinado pelo novo (`termo_novo`, conferido pelo núcleo
        antes de qualquer gravação) é o aceite dele, registrado na MESMA transação da transferência.
        O que já houvesse no vínculo dele é preservado (`gz_aceite_reabrir`)."""
        resultado = super().gz_transferir_titularidade(novo, antigo_fica, motivo, **dados)
        novo.gz_aceite_reabrir()
        novo.gz_registrar_aceite(
            "presencial",
            _("Termo assinado por %(n)s antes da transferência de titularidade (anexado por "
              "%(q)s)") % {"n": novo.sudo().paciente_id.name, "q": self.env.user.name},
            documento=dados.get("termo_novo"),
            nome_documento=dados.get("termo_novo_nome") or "termo_novo_titular.pdf")
        return resultado

    def action_gz_registrar_aceite(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window",
                "res_model": "gz.clinica.aceite.wizard", "view_mode": "form",
                "target": "new", "name": _("Registrar aceite do contrato"),
                "context": {"default_vinculo_id": self.id}}

    # ── Termo em PDF ──────────────────────────────────────────────────
    def _gz_termo_pdf(self):
        self.ensure_one()
        pdf, _tipo = self.env["ir.actions.report"].sudo()._render_qweb_pdf(
            "gz_clinica.action_report_termo_adesao", self.ids)
        return pdf

    def action_gz_imprimir_termo(self):
        self.ensure_one()
        return self.env.ref(
            "gz_clinica.action_report_termo_adesao").report_action(self)

    # ── Assinatura eletrônica (ganchos do gz_sign) ────────────────────
    def _gz_sign_documento(self):
        self.ensure_one()
        return self._gz_termo_pdf(), "termo_adesao_%s.pdf" % (
            self.numero_identificacao or self.id)

    def _gz_sign_assunto(self):
        self.ensure_one()
        return _("Termo de adesão — %s") % (self.plano_id.name
                                            or self.convenio_id.name)

    def _gz_sign_concluido(self, pedido):
        self.ensure_one()
        self.gz_registrar_aceite(
            "assinatura", _("Pedido de assinatura %s") % pedido.display_name,
            documento=pedido.documento_assinado,
            nome_documento=pedido.documento_assinado_nome)
        return True

    def action_gz_aceite_assinatura(self):
        """Abre (ou cria, em `sudo`) o pedido de assinatura do termo: quem altera o vínculo, antes
        do `sudo` (INTA4, 16/10/2026, item A.5)."""
        self.ensure_one()
        self.check_access("write")
        if "gz.sign.servico" not in self.env:
            raise UserError(_(
                "A assinatura eletrônica não está instalada. Use o termo impresso e assinado."))
        return self.env["gz.sign.servico"].gz_abrir(self)

    # ── Código por WhatsApp ───────────────────────────────────────────
    def _gz_hash_codigo(self, codigo):
        return hashlib.sha256(("%s:%s" % (self.id, codigo)).encode()
                              ).hexdigest()

    # API em Python (assistente do aceite, gz_sign, ponte dos termos), não RPC: grava em `sudo`
    # o que é prova do contrato — `@api.private` (INTA4, 16/10/2026, item A.5).
    @api.private
    def gz_enviar_codigo_aceite(self):
        """O código do aceite — FW2b (22/10/2026): o MESMO código pelo e-mail do titular (primeiro,
        na hora) e pelo WhatsApp (a ponte `gz_clinica_whatsapp`: espera curta e disjuntor). Devolve
        o aviso para a recepção ("Código enviado ao WhatsApp ****0000 e ao e-mail m•••@…", ou que
        o WhatsApp está indisponível e o código foi só para o e-mail). Os dois falharam: UserError
        com a frase honesta (o código não vale). Teto por contrato por dia; o mesmo destino em menos
        de 30 s devolve o aviso do envio que acabou de sair (duplo clique).

        Obra 0811: o destino é o CONTATO DO CADASTRO do titular — o celular e o e-mail do contato,
        lidos aqui (ENG-CONTATO-8). Antes, o celular era um argumento que a equipe digitava no
        assistente: quem digitasse o próprio número recebia o código e registrava o aceite (a base
        da multa) no lugar do titular. Contato errado ou sem celular: "Atualizar contato" antes. E
        quem não recebe mensagens (falecimento informado: `_gz_recebe_mensagens`, N1a) não recebe
        este código."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_enviar_codigo_aceite")
        self.ensure_one()
        self._gz_recusar_codigo_congelado()
        dados = self.sudo()
        titular = dados.paciente_id
        if not titular._gz_recebe_mensagens():
            raise UserError(_("As mensagens para este titular estão suspensas: o código não foi "
                              "enviado. Use o termo impresso e assinado."))
        telefone = (titular.phone or "").strip()
        if not telefone:
            raise UserError(_("O titular não tem celular no cadastro, e o código vai só ao "
                              "contato do cadastro. Atualize o contato antes, ou use a assinatura "
                              "eletrônica ou o termo impresso."))
        self.env.cr.execute("SELECT id FROM gz_clinica_paciente_convenio WHERE id = %s "
                            "FOR NO KEY UPDATE", (self.id,))
        dados.invalidate_recordset()
        agora = fields.Datetime.now()
        email = canais.email_da_pessoa(self.env, titular)
        chave = "%s|%s" % ("".join(c for c in telefone if c.isdigit())[-11:], email)
        if dados.aceite_codigo_hash and dados.aceite_codigo_enviado_em \
                and dados.aceite_codigo_destinos == chave and dados.aceite_codigo_validade \
                and dados.aceite_codigo_validade > agora \
                and (agora - dados.aceite_codigo_enviado_em).total_seconds() < INTERVALO_S:
            return dados.aceite_codigo_aviso or True
        envios, desde = dados.aceite_codigo_envios, dados.aceite_codigo_envios_desde
        if not desde or desde < agora - timedelta(days=1):
            envios, desde = 0, agora
        if envios >= CODIGOS_POR_DIA:
            raise UserError(_("Limite de códigos do aceite de hoje atingido para este contrato. "
                              "Use a assinatura eletrônica ou o termo impresso."))
        codigo = "%06d" % secrets.randbelow(10 ** 6)
        dados.write({
            "aceite_codigo_hash": self._gz_hash_codigo(codigo),
            "aceite_codigo_validade": agora + timedelta(minutes=VALIDADE_CODIGO_MIN),
            "aceite_codigo_tentativas": 0,
        })
        texto = _(
            "%(emp)s: seu código para aceitar o contrato do plano "
            "%(plano)s é %(cod)s. Ele vale por %(min)s minutos. Ao "
            "informá-lo, você confirma que conhece as condições do plano "
            "(permanência, multa e regras de troca).") % {
            "emp": self.env.company.name, "plano": self.plano_id.name or "",
            "cod": codigo, "min": VALIDADE_CODIGO_MIN}
        # 1. o e-mail, primeiro e na hora
        email_res, mail_id = {}, False
        if email:
            email_res, mail_id = canais.enviar_email(
                self.env, email, codigo, VALIDADE_CODIGO_MIN,
                _("Para aceitar o contrato do plano %s, informe à recepção:")
                % (self.plano_id.name or ""),
                empresa=self.convenio_id.convenio_company_id or self.env.company)
        # 2. o WhatsApp (a ponte): nenhuma exceção sobe — vira o resultado
        try:
            bruto = self._gz_enviar_codigo_aceite(telefone, texto)
        except UserError as erro:
            bruto = {"status": "failed", "error": str(erro.args[0] if erro.args else erro)}
        whatsapp_res = canais.classificar_whatsapp(self.env, bruto)
        resultado = canais.resultado(self.env, email, email_res, telefone, whatsapp_res)
        if resultado["situacao"] == "nenhum":
            canais.apagar_email(self.env, mail_id)
            dados.write({"aceite_codigo_hash": False, "aceite_codigo_validade": False})
            raise UserError(_("%s Use a assinatura eletrônica ou o termo impresso.")
                            % resultado["aviso_equipe"])
        dados.write({
            "aceite_codigo_canais": resultado["canais"] or False,
            "aceite_codigo_whatsapp_ok": resultado["whatsapp_ok"],
            "aceite_codigo_email_ok": resultado["email_ok"],
            "aceite_codigo_aviso": resultado["aviso_equipe"],
            "aceite_codigo_destinos": chave, "aceite_codigo_enviado_em": agora,
            "aceite_codigo_envios": envios + 1, "aceite_codigo_envios_desde": desde,
        })
        return resultado["aviso_equipe"]

    def _gz_enviar_codigo_aceite(self, telefone, texto):
        """Ponte: implementado em `gz_clinica_whatsapp`. Devolve o resultado do envio (o
        dicionário de `send_text_safe`, ou `True` quando saiu); sem a ponte, o WhatsApp não está
        instalado (FW2b: o e-mail ainda leva o código)."""
        return {"ok": False, "motivo": "nao_configurado"}

    # API em Python (assistente do aceite, gz_sign, ponte dos termos), não RPC: grava em `sudo`
    # o que é prova do contrato — `@api.private` (INTA4, 16/10/2026, item A.5).
    @api.private
    def gz_confirmar_codigo_aceite(self, codigo):
        """Confere o código e registra o aceite. O método diz o que aconteceu (Q12, obra 0811): o
        mesmo código pelos dois canais aceitos é "codigo" (digitá-lo não prova qual dos dois
        chegou); só o WhatsApp, "whatsapp"; só o e-mail, "email". A evidência leva o resultado de
        cada canal, com o contato do cadastro para onde o código foi."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_confirmar_codigo_aceite")
        self.ensure_one()
        self._gz_recusar_codigo_congelado()
        dados = self.sudo()
        if not dados.aceite_codigo_hash or not dados.aceite_codigo_validade:
            raise UserError(_("Nenhum código foi enviado. Envie primeiro."))
        if fields.Datetime.now() > dados.aceite_codigo_validade:
            raise UserError(_("O código venceu. Envie um novo."))
        if dados.aceite_codigo_tentativas >= TENTATIVAS_MAX:
            raise UserError(_(
                "Tentativas esgotadas. Envie um novo código."))
        if not secrets.compare_digest(
                self._gz_hash_codigo((codigo or "").strip()),
                dados.aceite_codigo_hash):
            # Grava a tentativa mesmo recusando: cursor próprio, porque o
            # raise desfaria a contagem (lição do convsul-odoo).
            with self.env.registry.cursor() as cr:
                cr.execute("UPDATE gz_clinica_paciente_convenio SET "
                           "aceite_codigo_tentativas = "
                           "COALESCE(aceite_codigo_tentativas, 0) + 1 "
                           "WHERE id = %s", (self.id,))
            raise UserError(_("Código incorreto."))
        dados.write({"aceite_codigo_hash": False,
                     "aceite_codigo_validade": False})
        # FW2b: o WhatsApp que não aceitou o envio não prova o celular — o aceite é "por e-mail".
        # Q12: os dois aceitos não provam os dois — "codigo". Um código válido sempre tem a
        # evidência do envio (`aceite_codigo_canais`, gravada junto com o hash).
        if dados.aceite_codigo_whatsapp_ok and dados.aceite_codigo_email_ok:
            metodo = "codigo"
        elif dados.aceite_codigo_whatsapp_ok:
            metodo = "whatsapp"
        else:
            metodo = "email"
        # CD-2: a prova legível diz só por onde o código foi; o destino inteiro (o celular e o
        # e-mail do cadastro de agora, o contato anterior depois de uma troca) só o administrador
        por = {"codigo": _("WhatsApp e e-mail (aceito pelos provedores)"),
               "whatsapp": _("WhatsApp (aceito pelo provedor)"),
               "email": _("e-mail (aceito pelo servidor de e-mail)")}[metodo]
        return self.gz_registrar_aceite(
            metodo, _("Código digitado — enviado ao contato do cadastro por %s. Para onde foi: "
                      "só o administrador vê.") % por,
            destinos=dados.aceite_codigo_canais)

