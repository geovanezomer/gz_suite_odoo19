# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Motor de réguas sobre eventos de qualquer domínio.

O problema que isto resolve
---------------------------
As três réguas que já existem aqui — cobrança, CRM, alertas — foram
escritas cada uma amarrada ao seu modelo. Acrescentar uma quarta
(confirmação de consulta, pós-venda) exigiria repetir o mesmo esqueleto
pela quarta vez: agendar, escolher canal, enviar, registrar, não
duplicar, tratar resposta.

Pior: exigiria que o gz_automation passasse a depender de gz_clinica —
e, na sequência, de qualquer outro domínio que quisesse uma régua. Um
módulo que depende de todos é impossível de instalar parcialmente e
difícil de testar.

O desenho
---------
Aqui vive o MOTOR e o vocabulário. Cada domínio REGISTRA o que fornece,
por herança, no seu próprio módulo-ponte:

    class GzEventoFonte(models.AbstractModel):
        _inherit = "gz.evento.fonte"

        def _gz_eventos(self):
            eventos = super()._gz_eventos()
            eventos["clinica.consulta_amanha"] = {...}
            return eventos

O gz_automation nunca importa gz_clinica. A dependência corre no sentido
certo: o domínio conhece o motor, não o contrário. É o mesmo padrão que
fez as pontes de WhatsApp funcionarem antes da consolidação, e o mesmo
do gz_alerta_fontes.

O que uma fonte declara
-----------------------
``modelo``      — nome do modelo Odoo que ela varre
``dominio``     — callable(env) que devolve o domínio de busca
``quando``      — callable(registro) que devolve o datetime-alvo
``telefone``    — callable(registro) que devolve o telefone de contato
``parceiro``    — callable(registro) que devolve o res.partner
``rotulo``      — texto para a tela
``ja_respondeu`` — (opcional) callable(registro) → True quando o destinatário já respondeu à
                  pergunta: a régua que ESPERA RESPOSTA (`aguarda_resposta`) não pergunta de
                  novo; o lembrete simples segue (A1, 11/11/2026)

Nada disso é código do motor: são funções que o domínio fornece. O motor
só sabe agendar, enviar e registrar.
"""
import logging

from odoo import _, api, fields, models


# Teto por rodada dos crons deste arquivo.
#
# `search` sem `limit` num cron carrega a tabela inteira em memória. Numa
# base com anos de histórico isso estoura de madrugada, quando ninguém
# está olhando — e o sintoma é o cron parar de rodar, não um erro que
# alguém veja.
#
# Melhor processar N por dia SEMPRE que processar tudo uma vez e travar.
# O que sobra entra na rodada seguinte, porque o domínio continua
# casando com ele.
GZ_TETO_CRON = 200

_logger = logging.getLogger(__name__)


class GzEnvioAdiado(Exception):
    """O canal não pôde enviar AGORA (teto por hora cheio, lote em andamento): a mensagem fica
    para o próximo ciclo, sem registro de envio (ENG-03)."""


class GzEventoFonte(models.AbstractModel):
    _name = "gz.evento.fonte"
    # gz.extensivel: os domínios contribuem eventos por _gz_contribuir,
    # então um domínio quebrado não impede as réguas dos outros de rodar.
    _inherit = "gz.extensivel"
    _description = "Catálogo de eventos que podem disparar automações"

    @api.model
    def _gz_eventos(self):
        """Devolve {codigo: definicao}. Os domínios estendem.

        Chama-se _gz_eventos e não _gz_fontes porque o gz.alerta já usa
        _gz_fontes com OUTRA semântica e outra assinatura (recebe
        company). Modelos distintos, então não há colisão técnica — mas
        o mesmo nome para coisas diferentes confunde quem lê e leva a
        implementar no lugar errado.

        Retorna vazio de propósito: sem módulo-ponte instalado, não há
        evento nenhum e as réguas simplesmente não têm o que disparar.
        """
        return {}

    @api.model
    def _gz_selection_fontes(self):
        """Alimenta o campo Selection da régua.

        Fallback com uma opção neutra: Selection vazio quebra a
        renderização do formulário, e o sintoma — tela em branco ao
        criar régua — não sugere "nenhuma fonte registrada".
        """
        eventos = self._gz_eventos()
        if not eventos:
            return [("", "Nenhum evento disponível")]
        return [(cod, d.get("rotulo", cod)) for cod, d in sorted(eventos.items())]


class GzRegua(models.Model):
    _name = "gz.regua"
    _description = "Régua de automação sobre eventos"
    _order = "sequence, id"

    name = fields.Char("Nome", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda s: s.env.company)

    fonte = fields.Selection(
        selection="_selection_fonte", string="Evento", required=True,
        help="O que dispara esta régua.")

    # ── Quando ────────────────────────────────────────────────────────
    offset_horas = fields.Integer(
        string="Horas em relação ao evento", default=-24,
        help="Negativo = ANTES do evento (confirmação de consulta: -24). "
             "Positivo = DEPOIS (pesquisa de satisfação: +24).")
    janela_horas = fields.Integer(
        string="Tolerância (horas)", default=6,
        help="O cron não roda no instante exato. Sem tolerância, um "
             "atraso de minutos faria a régua pular o evento — e o envio "
             "simplesmente não aconteceria, sem erro.")

    # ── O quê ─────────────────────────────────────────────────────────
    canal = fields.Selection(
        [("whatsapp", "WhatsApp"), ("email", "E-mail"),
         ("atividade", "Atividade interna")],
        string="Canal", default="whatsapp", required=True,
        help="WhatsApp e E-mail falam com o contato. Atividade interna "
             "não avisa ninguém de fora: cria uma tarefa no registro "
             "para alguém da casa resolver — o último degrau de uma "
             "régua, quando as mensagens não resolveram.")
    atividade_user_id = fields.Many2one(
        "res.users", string="Responsável pela atividade",
        help="Quem recebe a tarefa. Vazio = o responsável do próprio "
             "registro, e na falta dele o administrador.")
    template_wa_id = fields.Many2one(
        "wl.message.template", string="Modelo de WhatsApp")
    corpo = fields.Text(
        string="Mensagem",
        help="Usado quando não há modelo. Aceita {nome}, {data}, {hora}.")
    aguarda_resposta = fields.Boolean(
        string="Espera resposta do destinatário",
        help="Confirmação de consulta espera; pesquisa de satisfação "
             "também. Um lembrete simples, não.")

    # ── Horário de envio ──────────────────────────────────────────────
    hora_inicio = fields.Float(string="Não enviar antes de", default=8.0)
    hora_fim = fields.Float(string="Não enviar depois de", default=20.0)
    dias_uteis = fields.Boolean(
        string="Somente em dias úteis", default=False)

    envio_ids = fields.One2many(
        "gz.regua.envio", "regua_id", string="Envios")
    envio_count = fields.Integer(compute="_compute_envio_count")

    @api.model
    def _selection_fonte(self):
        return self.env["gz.evento.fonte"]._gz_selection_fontes()

    def _compute_envio_count(self):
        dados = dict(self.env["gz.regua.envio"]._read_group(
            domain=[("regua_id", "in", self.ids)],
            groupby=["regua_id"], aggregates=["__count"]))
        for rec in self:
            rec.envio_count = dados.get(rec, 0)

    # ------------------------------------------------------------------
    # Execução
    # ------------------------------------------------------------------
    @api.model
    @api.model
    def gz_semear(self, templates, origem="?"):
        """Semeia réguas prontas — uma por empresa, DESLIGADAS.

        PADRÃO DA CASA (07/09/2026): nenhuma automação nasce vazia. É
        mais fácil editar um texto pronto do que descobrir que existe
        uma tela de réguas, entender offset e janela, e escrever da
        estaca zero — e quem não descobre simplesmente fica sem a
        automação, que foi o que aconteceu com a cobrança de nota do
        RH depois da migração.

        Regras que este método garante e por isso vive no motor:

        - **Uma régua por empresa.** company_id é obrigatório; um XML
          de dados fixaria a empresa do instalador e as outras quatro
          ficariam sem nada. A regra da casa é que o que vale para uma
          vale para todas.
        - **Nascem desligadas.** Régua manda mensagem para paciente e
          prestador de verdade. Ligar é um clique; descobrir que o
          sistema começou a falar sozinho em nome da clínica é bem
          pior.
        - **Idempotente por (empresa, fonte, offset).** Rodar de novo
          no upgrade não duplica, e o texto que o operador ajustou
          sobrevive — a chave não inclui o corpo de propósito.
        - **Só semeia fonte registrada.** Módulo desinstalado não
          deixa régua órfã apontando para evento inexistente.

        `templates` é uma lista de dicts com as chaves de gz.regua
        (fonte, name, offset_horas, canal, corpo...). Devolve quantas
        criou.
        """
        Fonte = self.env["gz.evento.fonte"]
        disponiveis = set(Fonte._gz_eventos().keys())
        criadas = 0
        for company in self.env["res.company"].sudo().search([]):
            for tpl in templates:
                fonte = tpl.get("fonte")
                if fonte not in disponiveis:
                    _logger.warning(
                        "GZ semente (%s): fonte '%s' não registrada — "
                        "régua não criada.", origem, fonte)
                    continue
                if self.with_context(active_test=False).search([
                    ("company_id", "=", company.id),
                    ("fonte", "=", fonte),
                    ("offset_horas", "=", tpl.get("offset_horas", 0)),
                ], limit=1):
                    continue
                vals = dict(tpl)
                vals.update({"company_id": company.id,
                             "active": False})
                self.create(vals)
                criadas += 1
        if criadas:
            _logger.info(
                "GZ semente (%s): %s régua(s) criada(s), DESLIGADAS — "
                "revise o texto e ative em Automações > Réguas.",
                origem, criadas)
        return criadas

    def _cron_processar(self):
        """Percorre as réguas ativas, isolando cada uma por savepoint.

        Uma régua mal configurada não pode impedir as demais — o sintoma
        seria ausência: a confirmação de consulta que não saiu, e
        ninguém percebe até o paciente não aparecer.
        """
        agora = fields.Datetime.now()
        total = falhas = 0
        for regua in self.search([("active", "=", True)],
                                 limit=GZ_TETO_CRON):
            try:
                with self.env.cr.savepoint():
                    total += regua._processar(agora)
            except Exception as exc:  # noqa: BLE001
                falhas += 1
                _logger.warning(
                    "GZ régua: falha ao processar '%s': %s", regua.name, exc)
        if total or falhas:
            _logger.info("GZ régua: %s envio(s), %s falha(s).", total, falhas)
        return True

    def _processar(self, agora):
        self.ensure_one()
        if not self._dentro_do_horario(agora):
            return 0

        fonte = self.env["gz.evento.fonte"]._gz_eventos().get(self.fonte)
        if not fonte:
            _logger.warning(
                "GZ régua '%s': fonte '%s' não registrada — o módulo que "
                "a fornecia pode ter sido desinstalado.", self.name, self.fonte)
            return 0

        Modelo = self.env.get(fonte["modelo"])
        if Modelo is None:
            return 0

        registros = Modelo.sudo().search(fonte["dominio"](self.env))
        # Filtro fino da fonte (07/09/2026): campos não-armazenados não
        # entram em domain. Ex.: "espelho pendente de assinatura" é lido
        # do gz_sign na hora. A fonte declara `filtro` e o motor aplica.
        if fonte.get("filtro"):
            try:
                registros = registros.filtered(fonte["filtro"])
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "GZ régua '%s': filtro da fonte falhou (%s) — "
                    "processando sem ele.", self.name, exc)
        enviados = 0
        for registro in registros:
            quando = fonte["quando"](registro)
            if not quando or not self._esta_na_janela(quando, agora):
                continue
            if self._ja_enviou(registro):
                continue
            # A1: a pergunta não vai a quem já respondeu (a fonte diz o que é "respondeu")
            if self.aguarda_resposta and fonte.get("ja_respondeu") \
                    and fonte["ja_respondeu"](registro):
                continue
            if self._enviar(registro, fonte):
                enviados += 1
        return enviados

    def _esta_na_janela(self, quando, agora):
        """O evento cai na faixa alvo desta régua?

        offset negativo mira ANTES do evento; positivo, depois. A janela
        existe porque o cron roda de hora em hora, não no instante
        exato — sem ela, um atraso faria a régua pular o evento em
        silêncio.
        """
        self.ensure_one()
        alvo = fields.Datetime.subtract(quando, hours=-self.offset_horas)
        limite = fields.Datetime.add(alvo, hours=self.janela_horas or 1)
        return alvo <= agora <= limite

    def _dentro_do_horario(self, agora):
        """Mensagem às 3h da manhã irrita e gera bloqueio.

        É a mesma lógica que protege o número no disparo em massa —
        aqui vale igual, e por isso é do motor, não de cada régua.
        """
        self.ensure_one()
        local = fields.Datetime.context_timestamp(self, agora)
        hora = local.hour + local.minute / 60.0
        if not (self.hora_inicio <= hora <= self.hora_fim):
            return False
        if self.dias_uteis and local.weekday() >= 5:
            return False
        return True

    def _ja_enviou(self, registro):
        self.ensure_one()
        return bool(self.env["gz.regua.envio"].sudo().search_count([
            ("regua_id", "=", self.id),
            ("res_model", "=", registro._name),
            ("res_id", "=", registro.id),
        ], limit=1))

    def _enviar(self, registro, fonte):
        """Envia e registra. Registrar é o que impede o reenvio.

        O registro é criado ANTES do envio de propósito: se o provedor
        falhar, é melhor um envio perdido que um paciente recebendo a
        mesma confirmação a cada hora até o cron parar.

        A exceção é o ADIAMENTO (`GzEnvioAdiado`: teto por hora cheio):
        nada foi tentado, então o registro sai e o próximo ciclo envia
        (pacote 0811n, ENG-03). Antes ficava "falhou", que `_ja_enviou`
        conta — a mensagem se perdia sem aviso na hora em que uma campanha
        gastasse o teto.
        """
        self.ensure_one()
        telefone = fonte["telefone"](registro) if fonte.get("telefone") else ""
        parceiro = fonte["parceiro"](registro) if fonte.get("parceiro") else None

        envio = self.env["gz.regua.envio"].sudo().create({
            "regua_id": self.id,
            "res_model": registro._name,
            "res_id": registro.id,
            "partner_id": parceiro.id if parceiro else False,
            "phone": telefone,
            "state": "enviando",
        })

        try:
            if self.canal == "whatsapp":
                self._enviar_whatsapp(telefone, registro, fonte)
            elif self.canal == "atividade":
                self._criar_atividade(registro, fonte)
            else:
                self._enviar_email(parceiro, registro, fonte)
            envio.state = "enviado"
            return True
        except GzEnvioAdiado as exc:
            envio.unlink()
            _logger.info("GZ régua '%s': %s", self.name, exc)
            return False
        except Exception as exc:  # noqa: BLE001
            envio.write({"state": "falhou", "erro": str(exc)[:500]})
            _logger.warning(
                "GZ régua '%s': falha ao enviar para %s: %s",
                self.name, telefone or parceiro, exc)
            return False

    def _enviar_whatsapp(self, telefone, registro, fonte):
        """Canal WhatsApp — pelo contrato do Whats MKT, sem atalho.

        HISTÓRICO (07/09/2026): esta função chamava
        `get_provider().send_text()` cru. Checava opt-out, o que já era
        melhor que o resto da suíte — mas furava o TETO GLOBAL por
        hora (a proteção anti-bloqueio do número), não desviava em
        MODO TESTE (a régua mandaria para o cliente real durante um
        teste) e não deixava rastro em `wl.send.log`.

        Era o furo mais grave porque este módulo é o motor que os
        outros devem imitar: um padrão com defeito se propaga.

        Agora usa `send_text_safe`, o mesmo caminho do RH e de
        qualquer envio avulso: opt-out → modo teste → reserva no teto
        → log com origem → devolução do orçamento em falha.

        `rate_limited` levanta `GzEnvioAdiado`: o chamador (`_enviar`)
        desfaz o registro do envio e o próximo ciclo do cron tenta de novo
        (ENG-03). Adiar é o comportamento certo quando o teto está cheio —
        marcar "falhou" perdia a mensagem (`_ja_enviou` conta qualquer
        registro).
        """
        if not telefone:
            raise ValueError(_("Sem telefone de contato."))
        from odoo.addons.whatsapp_mkt.models.wl_provider import (
            send_text_safe)
        res = send_text_safe(
            self.env, telefone, self._render(registro, fonte),
            source="gz_regua:%s" % self.id)
        estado = res.get("status")
        if estado == "sent":
            return
        if estado == "restrito":
            # FW1: régua é envio automático — no modo restrito não sai. O registro fica "falhou"
            # com o motivo e não é tentado de novo (`_ja_enviou` conta qualquer registro).
            from odoo.addons.whatsapp_mkt.models.wl_provider import MOTIVO_RESTRITO
            raise ValueError(MOTIVO_RESTRITO)
        if estado == "opted_out":
            raise ValueError(_(
                "Telefone com opt-out registrado no Whats MKT."))
        if estado == "rate_limited":
            raise GzEnvioAdiado(_(
                "Teto de mensagens por hora atingido (ou outro lote enviando) — "
                "adiado para o próximo ciclo."))
        if estado == "skipped_test":
            raise ValueError(_(
                "Modo teste sem número de teste configurado "
                "(wl.test_phone)."))
        raise ValueError(_("Falha no envio: %s") % res.get("error", "?"))

    def _criar_atividade(self, registro, fonte):
        """Último degrau: alguém da casa precisa agir.

        Existe porque a régua de cobrança do RH tinha três degraus e o
        terceiro não era mensagem — era "ligar para o prestador". Sem
        este canal, migrar aquela régua para o motor perderia o
        degrau, e a alternativa seria o RH manter cron próprio: de
        novo o que se quer parar de fazer. Um módulo de domínio pode
        precisar disto amanhã, então é do motor.
        """
        if not hasattr(registro, "activity_schedule"):
            raise ValueError(_(
                "O modelo %s não tem chatter — não dá para criar "
                "atividade.") % registro._name)
        responsavel = self.atividade_user_id
        if not responsavel:
            # Responsável do registro, se houver; senão o admin.
            for campo in ("user_id", "activity_user_id"):
                dono = getattr(registro, campo, False)
                if dono and dono._name == "res.users":
                    responsavel = dono
                    break
        if not responsavel:
            responsavel = self.env.ref("base.user_admin")
        registro.sudo().activity_schedule(
            "mail.mail_activity_data_todo",
            summary=(self.name or _("Régua"))[:100],
            note=self._render(registro, fonte),
            user_id=responsavel.id)

    def _enviar_email(self, parceiro, registro, fonte):
        if not parceiro or not parceiro.email:
            raise ValueError(_("Sem e-mail de contato."))
        self.env["mail.mail"].sudo().create({
            "subject": self.name,
            "body_html": "<p>%s</p>" % self._render(registro, fonte),
            "email_to": parceiro.email,
        }).send()

    def _render(self, registro, fonte):
        """Substitui os marcadores do corpo.

        Deliberadamente simples: três marcadores, sem eval. Template com
        expressão arbitrária num texto que vai para o cliente é
        superfície de ataque desproporcional ao ganho.
        """
        self.ensure_one()
        quando = fonte["quando"](registro)
        parceiro = fonte["parceiro"](registro) if fonte.get("parceiro") else None
        local = (fields.Datetime.context_timestamp(self, quando)
                 if quando else None)
        valores = {
            "nome": (parceiro.name if parceiro else ""),
            "data": local.strftime("%d/%m/%Y") if local else "",
            "hora": local.strftime("%H:%M") if local else "",
        }
        # Marcadores extras da FONTE (07/09/2026). A cobrança de nota
        # do RH precisa de {valor}, {competencia}, {cnpj} — dados que
        # só o domínio conhece. A fonte declara `contexto` e o motor
        # incorpora, sem eval: continuam sendo valores prontos, não
        # expressões. Sem isto, cada domínio que precisasse de um
        # marcador próprio teria de reimplementar a régua — que é
        # exatamente o que se quer parar de fazer.
        if fonte.get("contexto"):
            try:
                extras = fonte["contexto"](registro) or {}
                valores.update({k: str(v) for k, v in extras.items()})
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "GZ régua '%s': contexto da fonte falhou: %s",
                    self.name, exc)
        try:
            return (self.corpo or "").format(**valores)
        except (KeyError, IndexError, ValueError) as exc:
            # Marcador inexistente no corpo é erro de configuração do
            # operador, não motivo para derrubar o cron de todas as
            # réguas. Envia o texto cru e deixa o rastro.
            _logger.warning(
                "GZ régua '%s': marcador inválido no corpo (%s) — "
                "enviando sem substituição.", self.name, exc)
            return self.corpo or ""

    def action_ver_envios(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Envios de %s") % self.name,
            "res_model": "gz.regua.envio",
            "view_mode": "list,form",
            "domain": [("regua_id", "=", self.id)],
        }


class GzReguaEnvio(models.Model):
    _name = "gz.regua.envio"
    _description = "Envio realizado por uma régua"
    _order = "create_date desc"
    _rec_name = "phone"

    regua_id = fields.Many2one("gz.regua", required=True, ondelete="cascade")
    res_model = fields.Char("Modelo", required=True, index=True)
    res_id = fields.Integer("Registro", required=True, index=True)
    partner_id = fields.Many2one("res.partner", string="Contato")
    phone = fields.Char("Telefone")
    state = fields.Selection(
        [("enviando", "Enviando"), ("enviado", "Enviado"),
         ("falhou", "Falhou"), ("respondido", "Respondido")],
        default="enviando", index=True)
    erro = fields.Char("Erro")
    resposta = fields.Char("Resposta recebida")
    respondido_em = fields.Datetime("Respondido em")

    def registrar_resposta(self, texto):
        """Chamado pelo webhook quando o destinatário responde."""
        self.ensure_one()
        self.write({
            "state": "respondido",
            "resposta": (texto or "")[:200],
            "respondido_em": fields.Datetime.now(),
        })
