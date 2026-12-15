# -*- coding: utf-8 -*-
"""A aba "Contratos parados" como extensão do CRM (FD1, entrega 1710d, 17/10/2026).

Pedido do dono: "Qualquer estágio antes da assinatura deveria aparecer em contratos parados,
inclusive 'Novo Lead'. O label deve ser o label do estágio, funcionando como uma extensão do CRM
[…] Ao lado do botão de WhatsApp poderia ter um ícone de 'notas' que exibe as notas do CRM e
possibilita incluir novos detalhes […] Essas informações adicionadas pela página de termos ficam
gravadas no chatter."

A página é do `gz_contratos_clinica` (que não depende do CRM); este arquivo implementa os ganchos
de `gz.termo.link` que conhecem lead e chatter — sempre DEPOIS de o controller validar a sessão,
em `sudo` e pelas unidades DO LINK:

* **Leads da aba** (`_gz_leads_dominio`): ativos (perdido não), num estágio ANTES da assinatura
  (`gz.clinica.adesao._gz_crm_estagios_pre_assinatura`), de uma unidade do link (e do seletor) e de
  pedido nenhum — o lead de um pedido é a linha do PEDIDO (o pedido é a verdade). Lead sem empresa
  fica fora: não há unidade a quem ele pertença.
* **Painel "Notas e histórico"** (`_gz_parados_notas`): a linha, as "Notas" do lead
  (`description`) e o histórico do chatter — do lead e, no pedido com lead, também do pedido, cada
  item com a origem. A página é pública por token: tudo sai em TEXTO PURO, até 2000 caracteres,
  com link → "[link]" e CPF, telefone e e-mail → "•••" (`texto_seguro`); de rastreio, só o do
  estágio; de mensagem ao cliente (e-mail, ou com assunto), só o assunto — nunca o corpo, que leva
  links pessoais; anexo vira "(anexo)"; atividade não entra. No Odoo o texto fica inteiro.
* **Anotar** (`_gz_parados_anotar`): nota INTERNA (`mail.mt_note`) no chatter do lead (pedido sem
  lead: no pedido) por `_message_log` — sem e-mail e sem notificar ninguém, nem seguidor —, com
  autor em branco e o "de" (`email_from`) "<nome do link> (página de termos)": o chatter do Odoo 19
  mostra esse texto como autor da mensagem sem autor (`mail.message._to_store_defaults` manda o
  `email_from` quando não há autor; `Message.authorName`, em `message_model.js`, o usa). Texto
  escapado (`plaintext2html`).
* **WhatsApp do lead** (`_gz_parados_whatsapp_lead`): o `phone` do lead (senão o do contato),
  normalizado pelo Whats MKT (`wl.lead.normalize_phone`: o "48996972759" sem 55 vira
  5548996972759); fixo → "ligue"; a mensagem da unidade do lead.

**FD2** (auditorias da `d1`, mesma entrega): a máscara mora em `higiene.py` e normaliza antes
(NBSP, travessões, marcação; link sem esquema e caminho relativo — D1-2a/b); **o corpo de uma
mensagem só sai na anotação de pessoa (usuário interno ou a página) e no "Aviso à equipe"** (o aviso
do autoatendimento à equipe no chatter do pedido); todo o resto vai com o rótulo e o assunto (ou o
nome do subtipo), e o registro de WhatsApp ao cliente vira "Mensagem enviada: WhatsApp" (D1-2c,
D1-M2); o painel do pedido com termo recusado mostra o motivo digitado (D1-M2b); gravar vale também
para o caso que andou (D1-M1) — com a assinatura da linha que a página exige em toda gravação
(FD2b, `gz.termo.link._gz_assinatura_valida`); a anotação sem nada visível é recusada (D1-5); o lead
do funil é só oportunidade e o de pedido encerrado volta à lista (D1-B9, D1-M3); o 0 do DDD sai
(D1-B5).
"""
import re
from datetime import timedelta
from urllib.parse import quote

from odoo import api, models
from odoo.fields import Domain
from odoo.tools import is_html_empty, plaintext2html

from odoo.addons.gz_contratos_clinica.models.termo_link import NOTA_MAX
from odoo.addons.whatsapp_mkt.models.wl_conexao import telefone_fixo

from .higiene import primeiro_nome_seguro, sem_invisiveis, texto_do_html, texto_seguro
from .pagina_parados import _cpf_completo

#: a referência tipada de uma linha da aba (o controller já conferiu o formato)
REF_LINHA = re.compile(r"[pl][0-9]{1,9}")
#: itens do histórico no painel (o resto: "e mais N no Odoo")
HISTORICO_MAX = 50
#: o motivo da recusa do termo no cabeçalho do painel (FD2, D1-M2)
MOTIVO_MAX = 300
#: o "de" das anotações feitas pela página (o autor que o chatter mostra)
SUFIXO_PAGINA = " (página de termos)"
AUTOR_PAGINA = "%s" + SUFIXO_PAGINA
_ENDERECO = re.compile(r"<[^>]*>")
#: os registros de WhatsApp mandado ao cliente que o Whats MKT e a automação do CRM põem no chatter
#: do lead (`whatsapp_mkt/wizards/wl_crm_send_wizard.py`, `gz_automation/models/
#: gz_crm_automation_whatsapp.py`: "📱 WhatsApp enviado para …"/"… automaticamente …")
_WHATSAPP_REGISTRO = re.compile(r"📱|WhatsApp enviado")


class GzTermoLinkParadosCrm(models.Model):
    """Os ganchos da página dos termos que conhecem o CRM e o chatter (FD1)."""
    _inherit = "gz.termo.link"

    # ── os leads da aba ─────────────────────────────────────────────────
    def _gz_leads_dominio(self, busca=None, de=None, ate=None, unidade=None):
        """Os leads do CRM da aba deste link (`Domain`, avaliado em `sudo`): oportunidades (o funil;
        o `type='lead'` do menu Leads não está no kanban — FD2, D1-B9) ativas, antes da assinatura,
        de uma das unidades do link (`unidade`: só a do seletor), sem pedido EM ANDAMENTO ou
        concluído (o lead reaberto de um pedido encerrado aparece — FD2, D1-M3); entrada
        (`create_date`) no período; a busca por nome (3 letras ou mais: contato, cliente ou nome do
        lead) ou pelo CPF COMPLETO do cliente. Sem estágio antes da assinatura, ou busca que não
        serve a lead (número de pedido, poucas letras): nenhum."""
        self.ensure_one()
        estagios = self.env["gz.clinica.adesao"]._gz_crm_estagios_pre_assinatura()
        empresas = self._gz_ids_unidades(unidade)
        if not estagios or not empresas:
            return Domain.FALSE
        dominio = Domain([("active", "=", True), ("type", "=", "opportunity"),
                          ("stage_id", "in", estagios.ids), ("company_id", "in", empresas),
                          ("gz_adesao_ids", "not any", [("estado", "!=", "cancelada")])])
        if de:
            dominio &= Domain("create_date", ">=", self._gz_inicio_do_dia_utc(de))
        if ate:
            dominio &= Domain("create_date", "<",
                              self._gz_inicio_do_dia_utc(ate + timedelta(days=1)))
        texto = (busca or "").strip()[:100]
        if texto:
            if _cpf_completo(texto):
                digitos = re.sub(r"\D", "", texto)
                formas = [digitos, "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9],
                                                     digitos[9:])]
                dominio &= Domain("partner_id.vat", "in", formas)
            elif sum(1 for letra in texto if letra.isalpha()) >= 3:
                dominio &= Domain.OR([Domain("contact_name", "ilike", texto),
                                      Domain("partner_id.name", "ilike", texto),
                                      Domain("name", "ilike", texto)])
            else:
                return Domain.FALSE
        return dominio

    def _gz_lead_parado(self, lead_id):
        """O lead `lead_id`, se é lead da aba DESTE link; senão vazio (o controller dá 404). O
        seletor da página não entra: o link dá todas as unidades dele."""
        self.ensure_one()
        Lead = self.env["crm.lead"].sudo()
        if not isinstance(lead_id, int):
            return Lead
        return Lead.search(self._gz_leads_dominio() & Domain("id", "=", lead_id), limit=1)

    @api.model
    def _gz_lead_numero(self, lead):
        """(número para o WhatsApp com 55, "") ou (False, motivo) do lead: o telefone dele, senão
        o do contato; fixo não tem WhatsApp. O 0 do DDD ("(048) 99697-0555") sai antes do
        normalizador do Whats MKT (FD2, D1-B5), que só põe o 55 em 10/11 dígitos."""
        lead = lead.sudo()
        return self._gz_celular_de(
            lead.phone or lead.partner_id.phone,
            self.env._("Sem celular no lead do CRM: complete o lead ou ligue."),
            self.env._("Telefone fixo, sem WhatsApp: ligue."))

    @api.model
    def _gz_celular_de(self, telefone, sem_numero, fixo):
        """(número para o WhatsApp com 55, "") ou (False, motivo) de um telefone de cadastro (o do
        lead, FD1; FG1, o do titular do termo do balcão): o 0 do DDD sai antes do normalizador do
        Whats MKT (`wl.lead.normalize_phone`, que só põe o 55 em 10/11 dígitos — FD2, D1-B5);
        sem número → `sem_numero`; fixo (sem WhatsApp) → `fixo`."""
        digitos = re.sub(r"\D", "", telefone or "")
        if digitos.startswith("0") and not digitos.startswith("00") \
                and len(digitos.lstrip("0")) in (10, 11):
            digitos = digitos.lstrip("0")
        numero = self.env["wl.lead"].normalize_phone(digitos)
        if not numero or len(numero) < 12:
            return False, sem_numero
        if telefone_fixo(numero):
            return False, fixo
        return numero, ""

    @staticmethod
    def _gz_referencia_lead(lead):
        """O lead no registro de acesso, legível: "Lead 10731 · Contato do site…"."""
        return ("Lead %s · %s" % (lead.id, lead.name or ""))[:64]

    def _gz_parados_registro(self, ref):
        """(pedido, lead) da referência tipada `ref` — o pedido parado ("p<id>") ou o lead da aba
        ("l<id>") de uma unidade deste link; o outro vazio. Os dois vazios: não é linha do link."""
        self.ensure_one()
        Adesao = self.env["gz.clinica.adesao"].sudo()
        Lead = self.env["crm.lead"].sudo()
        if not isinstance(ref, str) or not REF_LINHA.fullmatch(ref):
            return Adesao, Lead
        numero = int(ref[1:])
        if ref[0] == "p":
            return self._gz_parado(numero), Lead
        return Adesao, self._gz_lead_parado(numero)

    def _gz_registro_da_unidade(self, ref):
        """FD2 (D1-M1): (pedido, lead) da referência `ref` das unidades deste link que NÃO é (mais)
        parado — o pedido em qualquer estado, a oportunidade ativa ou perdida. Só para GRAVAR a
        anotação de quem estava com o painel aberto quando o caso andou; ler continua só para os
        parados. Os dois vazios: fora do link."""
        self.ensure_one()
        Adesao = self.env["gz.clinica.adesao"].sudo()
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False)
        if not isinstance(ref, str) or not REF_LINHA.fullmatch(ref):
            return Adesao, Lead
        numero = int(ref[1:])
        empresas = self._gz_ids_unidades()
        if ref[0] == "p":
            return Adesao.search([
                ("id", "=", numero), "|", ("company_id", "in", empresas),
                "&", ("company_id", "=", False), ("website_id.company_id", "in", empresas)],
                limit=1), Lead
        return Adesao, Lead.search([("id", "=", numero), ("type", "=", "opportunity"),
                                    ("company_id", "in", empresas)], limit=1)

    # ── anotações (o contador do ícone) ──────────────────────────────────
    @api.model
    def _gz_dominio_interno(self):
        """FD2c (D3-3): a mensagem não foi a ninguém de fora — todo parceiro destinatário e todo
        notificado é usuário interno, sem e-mail a endereço solto (`outgoing_email_to`) e sem e-mail
        na fila para fora (`mail.mail` com `email_to` ou destinatário que não é usuário interno).
        O mesmo critério de `_gz_destinatario_externo`, em domínio (avaliar em `sudo`)."""
        de_fora = [("user_ids", "not any", [("share", "=", False)])]
        return Domain.AND([
            Domain("partner_ids", "not any", de_fora),
            Domain("notification_ids", "not any", [("res_partner_id", "any", de_fora)]),
            Domain("outgoing_email_to", "in", [False, ""]),
            Domain("mail_ids", "not any", ["|", ("email_to", "not in", [False, ""]),
                                           ("recipient_ids", "any", de_fora)]),
        ])

    @api.model
    def _gz_dominio_anotacao(self):
        """Uma ANOTAÇÃO de pessoa no chatter: comentário interno (a "nota" do Odoo, `mt_note`, ou
        `is_internal`) de um USUÁRIO INTERNO (não o sistema, não o usuário público do site) ou da
        página (autor em branco e o "de" terminado em "(página de termos)"), que não foi a ninguém
        de fora (FD2c, D3-3: a "Registrar nota" com modelo para o cliente não é anotação). O mesmo
        critério do tipo "Anotação" do histórico (`_gz_eh_anotacao`); avaliar em `sudo` e com
        `active_test=False` (vale o usuário arquivado)."""
        return Domain.AND([
            Domain("message_type", "=", "comment"),
            Domain("subtype_id", "=", self.env.ref("mail.mt_note").id) | Domain("is_internal", "=", True),
            (Domain("author_id", "=", False) & Domain("email_from", "=like", "%" + SUFIXO_PAGINA))
            | (Domain("author_id", "!=", self.env.ref("base.partner_root").id)
               & Domain("author_id.user_ids", "any", [("share", "=", False)])),
            self._gz_dominio_interno(),
        ])

    def _gz_anotacoes(self, pedidos, leads, termos=None):
        """{(modelo, id): (quantas anotações, a data da última)} dos pedidos, dos leads deles e
        dos leads — uma consulta agrupada, qualquer que seja o número de linhas. FG1: `termos`, os
        termos da aba dos assinados (o chatter do `gz.contrato`)."""
        todos_leads = (leads | pedidos.lead_id).sudo()
        partes = []
        if pedidos:
            partes.append(Domain("model", "=", "gz.clinica.adesao") & Domain("res_id", "in", pedidos.ids))
        if todos_leads:
            partes.append(Domain("model", "=", "crm.lead") & Domain("res_id", "in", todos_leads.ids))
        if termos:
            partes.append(Domain("model", "=", "gz.contrato") & Domain("res_id", "in", termos.ids))
        if not partes:
            return {}
        grupos = self.env["mail.message"].sudo().with_context(active_test=False)._read_group(
            Domain.OR(partes) & self._gz_dominio_anotacao(), ["model", "res_id"],
            ["__count", "date:max"])
        return {(modelo, res_id): (quantas, ultima) for modelo, res_id, quantas, ultima in grupos}

    # ── o painel "Notas e histórico" ─────────────────────────────────────
    @staticmethod
    def _gz_usuarios_internos(parceiro):
        return parceiro.with_context(active_test=False).user_ids.filtered(lambda u: not u.share)

    def _gz_destinatario_externo(self, mensagem):
        """FD2c (D3-3): a mensagem foi (ou iria) a alguém de fora — parceiro destinatário ou
        notificado que não é usuário interno, e-mail a endereço solto (`outgoing_email_to`) ou e-mail
        na fila para fora. O critério de `_gz_dominio_interno`, numa mensagem."""
        mensagem = mensagem.sudo()

        def de_fora(parceiro):
            return not self._gz_usuarios_internos(parceiro)

        return bool(
            (mensagem.outgoing_email_to or "").strip()
            or any(de_fora(p) for p in mensagem.partner_ids)
            or any(de_fora(n.res_partner_id) for n in mensagem.notification_ids if n.res_partner_id)
            or any((m.email_to or "").strip() or any(de_fora(p) for p in m.recipient_ids)
                   for m in mensagem.mail_ids))

    def _gz_eh_anotacao(self, mensagem, raiz, externo):
        """O critério de `_gz_dominio_anotacao`, numa mensagem (`externo`: já calculado)."""
        if mensagem.message_type != "comment" or externo or not (
                mensagem.subtype_id == self.env.ref("mail.mt_note") or mensagem.is_internal):
            return False
        autor = mensagem.author_id
        if not autor:
            return (mensagem.email_from or "").endswith(SUFIXO_PAGINA)
        return autor != raiz and bool(self._gz_usuarios_internos(autor))

    @staticmethod
    def _gz_do_sistema(mensagem, raiz):
        return mensagem.message_type == "notification" and mensagem.author_id == raiz

    def _gz_item_historico(self, mensagem, origem, empresa, raiz, publico):
        """Um item do histórico ({"quando", "quem", "tipo", "classe", "texto", "origem"}) ou None
        (não aparece). O CORPO (mascarado) só sai em três casos — anotação de pessoa, "Aviso à
        equipe" e "Registro" —, e nunca de mensagem que foi a alguém de fora. A ordem decide:
        * anotação: nota interna de usuário interno ou da página, sem destinatário de fora (D3-3);
        * mudança de estágio ("Estágio: A → B");
        * WhatsApp ao cliente (`📱`/"WhatsApp enviado") → "Mensagem enviada: WhatsApp";
        * e-mail recebido → "Mensagem recebida: <assunto>";
        * foi a alguém de fora (parceiro, endereço solto, e-mail na fila), e-mail enviado ou
          comentário não interno → "Mensagem enviada: <assunto>" (D3-3; o e-mail de modelo leva link
          pessoal);
        * do sistema (OdooBot, notificação) COM destinatários, todos usuários internos → "Aviso à
          equipe" (D3-B2: "Termo recusado", "Aviso não entregue"…);
        * do sistema SEM destinatário → "Registro" ("WhatsApp ao associado: … — enviado");
        * o resto, com assunto → "Sistema: <assunto>"; sem corpo e sem assunto (só o nome do
          subtipo, "Nota") → fora (D3-B2). Outros campos rastreados e atividades, também fora."""
        if mensagem.message_type == "user_notification" or mensagem.mail_activity_type_id:
            return None
        # 27/10/2026 (política única de máscara): a tela INTERNA da equipe pede os dados inteiros
        # (`gz_dados_inteiros`); a página pública dos termos continua mascarada.
        dados = not self.env.context.get("gz_dados_inteiros")
        assunto = texto_seguro(mensagem.subject or "", 200, dados=dados)
        estagio = mensagem.tracking_value_ids.filtered(lambda t: t.field_id.name == "stage_id")[:1]
        corpo_vazio = is_html_empty(mensagem.body)
        externo = self._gz_destinatario_externo(mensagem)

        def com_corpo():
            corpo = texto_do_html(mensagem.body, dados=dados)
            return "%s: %s" % (assunto, corpo) if assunto and corpo else (assunto or corpo)

        if self._gz_eh_anotacao(mensagem, raiz, externo):
            tipo, classe, texto = self.env._("Anotação"), "anotacao", texto_do_html(mensagem.body, dados=dados)
        elif estagio:
            tipo, classe = self.env._("Estágio"), "estagio"
            texto = self.env._("Estágio: %(de)s → %(para)s",
                               de=texto_seguro(estagio.old_value_char, 120, dados=dados) or "—",
                               para=texto_seguro(estagio.new_value_char, 120, dados=dados) or "—")
        elif not corpo_vazio and _WHATSAPP_REGISTRO.search(str(mensagem.body)):
            tipo, classe = self.env._("Mensagem enviada"), "mensagem"
            texto = self.env._("Mensagem enviada: WhatsApp")
        elif mensagem.message_type == "email":
            tipo, classe = self.env._("Mensagem recebida"), "mensagem"
            texto = self.env._("Mensagem recebida: %s", assunto or self.env._("(sem assunto)"))
        elif externo or mensagem.message_type == "email_outgoing" or (
                mensagem.message_type in ("comment", "auto_comment")
                and not mensagem.subtype_id.internal):
            tipo, classe = self.env._("Mensagem enviada"), "mensagem"
            texto = self.env._("Mensagem enviada: %s", assunto or self.env._("(sem assunto)"))
        elif self._gz_do_sistema(mensagem, raiz) and mensagem.partner_ids:
            tipo, classe, texto = self.env._("Aviso à equipe"), "aviso", com_corpo()
        elif self._gz_do_sistema(mensagem, raiz) and not corpo_vazio:
            tipo, classe, texto = self.env._("Registro"), "registro", com_corpo()
        elif assunto:
            tipo, classe, texto = self.env._("Sistema"), "sistema", assunto
        elif mensagem.attachment_ids:
            tipo, classe, texto = self.env._("Sistema"), "sistema", ""
        else:
            return None
        if mensagem.attachment_ids:
            texto = ("%s %s" % (texto, self.env._("(anexo)"))).strip()
        if not texto:
            return None
        autor = mensagem.author_id
        if autor:
            # O sistema não repete "Sistema" embaixo do tipo; o usuário público do site é o
            # autoatendimento (FD2, D1-B4).
            quem = "" if autor == raiz else self.env._("Autoatendimento") if autor.id in publico \
                else autor.name
        else:
            quem = _ENDERECO.sub("", mensagem.email_from or "").replace('"', "")
        return {"quando": self._gz_data_local(mensagem.date, empresa=empresa),
                "quem": texto_seguro(quem, 120, dados=dados), "tipo": tipo, "classe": classe, "texto": texto,
                "origem": origem}

    def _gz_historico(self, registros, empresa, limite=HISTORICO_MAX, aceitar=None):
        """([item], quantos ficaram de fora) do chatter de `registros` ([(registro, origem)]), do
        mais novo para o mais antigo. `aceitar(item, mensagem)` (opcional) tira itens ANTES do
        limite (Q16, 11/11/2026: a Gestão de Contratos deixa só as anotações de pessoa do lead)."""
        partes = [Domain("model", "=", registro._name) & Domain("res_id", "=", registro.id)
                  for registro, _origem in registros if registro]
        if not partes:
            return [], 0
        origens = {(registro._name, registro.id): origem for registro, origem in registros}
        mensagens = self.env["mail.message"].sudo().search(
            Domain.OR(partes), order="date desc, id desc")
        raiz = self.env.ref("base.partner_root")
        # O(s) usuário(s) público(s) do site (cada site tem o seu): o autoatendimento.
        publicos = self.env["res.users"].sudo().with_context(active_test=False).search(
            [("share", "=", True), ("all_group_ids", "in", self.env.ref("base.group_public").ids)])
        publico = set(publicos.partner_id.ids)
        itens, mais = [], 0
        for mensagem in mensagens:
            item = self._gz_item_historico(mensagem, origens.get((mensagem.model, mensagem.res_id)),
                                           empresa, raiz, publico)
            if not item or (aceitar and not aceitar(item, mensagem)):
                continue
            if len(itens) < limite:
                itens.append(item)
            else:
                mais += 1
        return itens, mais

    @staticmethod
    def _gz_motivo_recusa(pedido):
        """FD2 (D1-M2): o motivo que o titular digitou ao recusar o termo que trava o pedido
        (`gz.sign.signer.motivo_recusa`), mascarado e até 300 caracteres; "" sem recusa."""
        termo, motivo = pedido._gz_termo_com_problema()
        if motivo != "recusado":
            return ""
        signatario = termo.sudo().request_id.signatario_ids.filtered("motivo_recusa")[:1]
        return texto_seguro(signatario.motivo_recusa or "", MOTIVO_MAX)

    def _gz_parados_notas(self, ref):
        self.ensure_one()
        pedido, lead = self._gz_parados_registro(ref)
        if not (pedido or lead):
            return None
        linha = next(iter(self._gz_parados_linhas(pedido, lead).values()))
        motivo = ""
        if pedido:
            crm = pedido.lead_id
            registros = [(crm, self.env._("CRM")), (pedido, self.env._("Pedido"))] if crm \
                else [(pedido, "")]
            empresa, registro, referencia = pedido._gz_parado_unidade(), pedido, pedido.name
            motivo = self._gz_motivo_recusa(pedido)
        else:
            crm = lead
            registros = [(lead, "")]
            empresa, registro, referencia = lead.company_id, lead, self._gz_referencia_lead(lead)
        historico, mais = self._gz_historico(registros, empresa)
        return {"linha": linha, "notas_crm": texto_do_html(crm.description) if crm else "",
                "historico": historico, "mais": mais, "registro": registro, "empresa": empresa,
                "referencia": referencia, "motivo_recusa": motivo}

    def _gz_parados_anotar(self, ref, texto):
        self.ensure_one()
        pedido, lead = self._gz_parados_registro(ref)
        saiu = not (pedido or lead)
        if saiu:
            # O caso andou (ou foi encerrado) com o painel aberto: a anotação ainda vale — é uma nota
            # interna no chatter da própria unidade (FD2, D1-M1); o painel dele não volta. A página só
            # chega aqui com a assinatura da linha (FD2b: emitida no painel de quando ela era parada,
            # 24 h, deste link e deste endereço) — nunca para um id qualquer das unidades.
            pedido, lead = self._gz_registro_da_unidade(ref)
            if not (pedido or lead):
                return None
        if pedido:
            alvo = pedido.lead_id or pedido
            empresa, referencia = pedido._gz_parado_unidade(), pedido.name
        else:
            alvo = lead
            empresa, referencia = lead.company_id, self._gz_referencia_lead(lead)
        base = {"registro": alvo, "empresa": empresa, "referencia": referencia, "saiu": saiu}
        recusa = self._gz_anotar_em(alvo, texto)
        if recusa:
            return dict(base, ok=False, mensagem=recusa)
        if saiu:
            destino = self.env._("Anotação salva. Este caso andou e saiu da lista.")
        elif alvo._name == "crm.lead":
            destino = self.env._("Anotação salva no CRM.")
        else:
            destino = self.env._("Anotação salva no pedido.")
        return dict(base, ok=True, mensagem=destino)

    def _gz_anotar_em(self, alvo, texto):
        """Grava `texto` como anotação da página no chatter de `alvo` (lead, pedido ou, FG1, termo)
        e devolve None; ou devolve o motivo de não ter gravado (nada gravado)."""
        self.ensure_one()
        # Sem controle nem formatação invisível (bidi, largura zero, NUL) ANTES do obrigatório
        # (FD2, D1-5): o que não se vê não é anotação.
        texto = sem_invisiveis((texto or "").replace("\r\n", "\n").replace("\r", "\n")).strip()
        if not texto:
            return self.env._("Escreva a anotação antes de salvar.")
        if len(texto) > NOTA_MAX:
            return self.env._(
                "A anotação tem %(n)s caracteres e o limite é %(m)s. Encurte o texto e salve de "
                "novo: nada foi gravado.", n=len(texto), m=NOTA_MAX)
        # Nota INTERNA (`mail.mt_note`, comentário — a "nota" do chatter) gravada por
        # `_message_log` (`mail_thread.py`, Odoo 19: "It does not perform any notification"):
        # ninguém recebe e-mail nem notificação, nem quem segue o registro pelo subtipo "Nota". O
        # autor fica em branco e o "de" diz quem (o nome do link) e de onde (a página) — é o que o
        # chatter mostra como autor.
        alvo.sudo()._message_log(
            body=plaintext2html(texto), message_type="comment", author_id=False,
            email_from=AUTOR_PAGINA % self.name)
        return None

    def _gz_parados_whatsapp_lead(self, lead_id):
        self.ensure_one()
        lead = self._gz_lead_parado(lead_id)
        numero = self._gz_lead_numero(lead)[0] if lead else False
        if not numero:
            return None
        # A mensagem é da unidade DO LEAD, com o primeiro nome do contato (nunca um número ou
        # e-mail que esteja no lugar do nome).
        empresa = lead.company_id
        texto = empresa._gz_adesao_whatsapp_parados_nome(
            primeiro_nome_seguro(lead.contact_name or lead.partner_id.name))
        return {"url": "https://wa.me/%s?text=%s" % (numero, quote(texto, safe="")),
                "registro": lead, "empresa": empresa, "referencia": self._gz_referencia_lead(lead)}
