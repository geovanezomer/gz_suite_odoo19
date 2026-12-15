# -*- coding: utf-8 -*-
"""Alertas operacionais para a própria equipe financeira.

O vão que este módulo preenche
------------------------------
Havia três pontes de WhatsApp no portfólio — cobrança, clínica, CRM — e
todas apontam para **fora**: cliente, paciente, lead. Nada avisava a
equipe.

O caso que mais dói é a manifestação de NF-e: o prazo de 90 dias é legal
e não se recupera. Hoje ele só aparece se alguém abrir a tela de notas
recebidas. Um prazo irreversível que depende de alguém lembrar de olhar
não é um controle — é uma torcida.

Alerta interno é outra coisa que cobrança
-----------------------------------------
Três diferenças que mudam o desenho:

**Não passa por opt-out.** ``wl.consent`` protege o consumidor de
marketing indesejado. O financeiro é canal de trabalho, e um analista que
"deu opt-out" no número da empresa não pode deixar de receber que a
emissão de nota foi rejeitada.

**Mas consome o mesmo teto por hora.** O número é o mesmo, e a reputação
dele também. Alerta interno debita de ``wl.rate.limiter`` como qualquer
envio — só que com prioridade: quando o orçamento está apertado, o alerta
crítico passa e a campanha espera.

**Deduplicação é obrigatória, não opcional.** Um cron horário avisando
"5 notas com prazo urgente" a cada hora produz 40 mensagens por dia
dizendo a mesma coisa, e o resultado garantido é a equipe silenciar o
grupo. Cada alerta tem uma **assinatura** e uma janela de silêncio; dentro
dela, o mesmo alerta não se repete.

Severidade define o canal, não só a cor
---------------------------------------
* ``critico`` — prazo legal correndo, dinheiro em risco. Vai por todos os
  canais configurados, inclusive fora do horário.
* ``atencao`` — merece ação no dia. Respeita a janela de horário.
* ``informativo`` — resumo, briefing. Só nos canais que pedem por ele.

Sem essa distinção, ou tudo acorda alguém às 3h ou nada acorda.
"""
import hashlib
import logging

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

try:
    from odoo.addons.gz_addons.models.gz_dias_uteis import dia_util as _dia_util
except ImportError:  # pragma: no cover
    def _dia_util(data, bancario=True):
        """Sem o gz_addons, volta ao comportamento anterior."""
        return bool(data) and data.weekday() < 5

#: Obra 2811 (F2.3, ODO-2): o tipo de atividade dos alertas (data/gz_alerta_atividade_data.xml)
TIPO_ALERTA = "gz_automation.mail_activity_type_alerta_financeiro"

SEVERIDADES = [
    ("critico", "Crítico"),
    ("atencao", "Atenção"),
    ("informativo", "Informativo"),
]


class GzAlertaDestinatario(models.Model):
    """Quem recebe quais alertas, e por onde."""

    _name = "gz.alerta.destinatario"
    _description = "Destinatário de alertas financeiros"
    _order = "sequence, id"

    name = fields.Char(string="Identificação", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True, index=True,
        default=lambda s: s.env.company, ondelete="cascade")

    user_id = fields.Many2one(
        "res.users", string="Usuário",
        help="Quando informado, o alerta também vira atividade na caixa "
             "deste usuário.")
    telefone = fields.Char(
        string="WhatsApp",
        help="Número que recebe os alertas. Pode ser o celular de um "
             "responsável ou um número que participe do grupo do "
             "financeiro.\n\n"
             "Requer o módulo-ponte GZ Alertas WhatsApp, que se instala "
             "junto com o Whats MKT.")
    email = fields.Char(string="E-mail")

    severidade_minima = fields.Selection(
        SEVERIDADES, string="Receber a partir de", default="atencao",
        required=True,
        help="Informativo recebe tudo, inclusive resumos diários. Crítico "
             "recebe apenas o que envolve prazo legal ou dinheiro em risco.")
    eventos_ids = fields.Many2many(
        "gz.alerta.evento", string="Eventos",
        help="Em branco, recebe todos os eventos dentro da severidade "
             "escolhida.")

    hora_inicio = fields.Float(
        string="A partir das", default=8.0,
        help="Alertas de severidade Atenção e Informativo só são enviados "
             "dentro desta janela. Críticos ignoram o horário — prazo "
             "legal não espera o expediente.")
    hora_fim = fields.Float(string="Até as", default=19.0)
    dias_uteis = fields.Boolean(
        string="Apenas em dias úteis", default=True,
        help="Vale para Atenção e Informativo. Críticos são enviados "
             "sempre.")

    def _gz_aceita(self, evento, severidade, agora=None):
        """Este destinatário deve receber este alerta agora?"""
        self.ensure_one()
        ordem = {"critico": 0, "atencao": 1, "informativo": 2}
        if ordem.get(severidade, 2) > ordem.get(self.severidade_minima, 1):
            return False
        if self.eventos_ids and evento not in self.eventos_ids.mapped("codigo"):
            return False
        if severidade == "critico":
            return True  # prazo legal não espera o expediente

        agora = agora or fields.Datetime.context_timestamp(
            self, fields.Datetime.now())
        # Calendário CIVIL, não bancário: a pergunta aqui é "tem alguém
        # trabalhando?", não "o banco opera?". Carnaval e Sexta-Feira
        # Santa são ponto facultativo — parte das empresas trabalha.
        #
        # Antes considerava só fim de semana, e o alerta disparava no 7 de
        # setembro para quem pediu "só em dias úteis".
        if self.dias_uteis and not _dia_util(agora.date(), bancario=False):
            return False
        hora = agora.hour + agora.minute / 60.0
        return self.hora_inicio <= hora <= self.hora_fim


class GzAlertaEvento(models.Model):
    """Catálogo dos eventos que geram alerta.

    Modelo próprio, e não Selection, para que cada módulo registre os seus
    sem alterar este arquivo — mesmo motivo das verificações plugáveis do
    fechamento.
    """

    _name = "gz.alerta.evento"
    _description = "Evento de alerta financeiro"
    _order = "severidade, codigo"
    _rec_name = "nome"

    codigo = fields.Char(string="Código", required=True, index=True)
    nome = fields.Char(string="Evento", required=True)
    descricao = fields.Text(string="Quando dispara")
    severidade = fields.Selection(
        SEVERIDADES, string="Severidade", required=True, default="atencao")
    janela_silencio_horas = fields.Integer(
        string="Silêncio (horas)", default=24,
        help="Tempo mínimo entre dois alertas iguais. Um cron horário "
             "avisando a mesma coisa toda hora garante que a equipe "
             "silencie o canal.")
    active = fields.Boolean(default=True)


    @api.constrains("codigo")
    def _check_codigo_unico(self):
        for rec in self:
            if self.search_count([("id", "!=", rec.id),
                                  ("codigo", "=", rec.codigo)]):
                raise ValidationError(
                    _("Já existe evento com o código '%s'.") % rec.codigo)


class GzAlerta(models.Model):
    """Registro de cada alerta emitido.

    Guardar o histórico serve a duas coisas: a deduplicação depende dele,
    e sem ele não há como responder "isso foi avisado?" — que é a primeira
    pergunta quando um prazo é perdido.
    """

    _name = "gz.alerta"
    _description = "Alerta financeiro emitido"
    _order = "create_date desc"
    _rec_name = "titulo"
    # mail.activity.mixin é necessário, não decorativo: sem ele o próprio
    # alerta não pode receber a mail.activity que _gz_criar_atividade cria
    # quando não há res_model informado — e o despacho registrava
    # "nenhum" canal enviado.
    #
    # Descoberto ao rodar a suíte: o alerta era gravado e não chegava a
    # ninguém, silenciosamente. Alerta que não alerta é o pior defeito
    # possível neste modelo.
    # gz.extensivel: _gz_contribuir isola a contribuição de cada módulo
    # em _gz_fontes e _gz_resumo_extras.
    _inherit = ["mail.thread", "mail.activity.mixin", "gz.extensivel"]

    evento_id = fields.Many2one(
        "gz.alerta.evento", string="Evento", required=True, ondelete="cascade")
    codigo = fields.Char(related="evento_id.codigo", store=True, index=True)
    severidade = fields.Selection(
        SEVERIDADES, string="Severidade", required=True)
    titulo = fields.Char(string="Título", required=True)
    mensagem = fields.Text(string="Mensagem", required=True)
    assinatura = fields.Char(
        string="Assinatura", index=True, readonly=True,
        help="Identifica o alerta para efeito de deduplicação. Dois "
             "alertas com a mesma assinatura dentro da janela de silêncio "
             "não se repetem.")
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True, index=True,
        default=lambda s: s.env.company)
    res_model = fields.Char(string="Modelo")
    res_id = fields.Integer(string="Registro")

    canais_enviados = fields.Char(string="Enviado por", readonly=True)
    destinatarios = fields.Char(string="Destinatários", readonly=True)
    falhas = fields.Text(string="Falhas de envio", readonly=True)

    # ------------------------------------------------------------------
    # Emissão
    # ------------------------------------------------------------------
    @api.model
    def gz_emitir(self, codigo, titulo, mensagem, assinatura=None,
                  company=None, res_model=None, res_id=None):
        """Emite um alerta, respeitando a janela de silêncio.

        :param codigo: código do ``gz.alerta.evento``.
        :param assinatura: identifica *este* alerta. Em branco, usa o
            código mais o título — o que faz "3 notas vencendo" e "5 notas
            vencendo" serem alertas diferentes, que é o desejado: a
            situação mudou.
        :returns: o registro criado, ou recordset vazio quando silenciado.
        """
        evento = self.env["gz.alerta.evento"].sudo().search(
            [("codigo", "=", codigo)], limit=1)
        if not evento:
            _logger.warning(
                "GZ alertas: evento '%s' não cadastrado. Alerta ignorado.",
                codigo)
            return self.browse()
        if not evento.active:
            return self.browse()

        company = company or self.env.company
        assinatura = self._gz_assinatura(
            assinatura or "%s|%s" % (codigo, titulo), company)

        if self._gz_silenciado(assinatura, evento):
            return self.browse()

        alerta = self.sudo().create({
            "evento_id": evento.id,
            "severidade": evento.severidade,
            "titulo": titulo,
            "mensagem": mensagem,
            "assinatura": assinatura,
            "company_id": company.id,
            "res_model": res_model,
            "res_id": res_id or 0,
        })
        alerta._gz_despachar()
        return alerta

    @api.model
    def _gz_assinatura(self, texto, company):
        return hashlib.sha256(
            ("%s|%s" % (company.id, texto)).encode("utf-8")
        ).hexdigest()[:32]

    @api.model
    def _gz_silenciado(self, assinatura, evento):
        """Já houve alerta igual dentro da janela?"""
        if not evento.janela_silencio_horas:
            return False
        limite = fields.Datetime.subtract(
            fields.Datetime.now(), hours=evento.janela_silencio_horas)
        return bool(self.sudo().search_count([
            ("assinatura", "=", assinatura),
            ("create_date", ">=", limite),
        ]))

    # ------------------------------------------------------------------
    # Despacho
    # ------------------------------------------------------------------
    def _gz_despachar(self):
        """Entrega o alerta pelos canais disponíveis.

        Falha de canal nunca derruba o alerta: o registro fica, e o motivo
        vai para ``falhas``. Perder o histórico porque o WhatsApp caiu
        seria inverter a hierarquia entre a coisa e o aviso dela.
        """
        self.ensure_one()
        destinatarios = self.env["gz.alerta.destinatario"].sudo().search([
            ("company_id", "=", self.company_id.id),
        ]).filtered(
            lambda d: d._gz_aceita(self.codigo, self.severidade))

        if not destinatarios:
            self.sudo().write({
                "falhas": _(
                    "Nenhum destinatário configurado para este evento e "
                    "severidade. Configure em Contabilidade > Configuração "
                    "> Alertas Financeiros."),
            })
            return False

        canais, falhas, nomes = [], [], []
        for destinatario in destinatarios:
            nomes.append(destinatario.name)
            if destinatario.user_id:
                try:
                    self._gz_criar_atividade(destinatario)
                    canais.append("atividade")
                except Exception as exc:  # noqa: BLE001
                    falhas.append("atividade/%s: %s"
                                  % (destinatario.name, exc))
            resultado = self._gz_canal_extra(destinatario)
            if resultado is True:
                canais.append("whatsapp")
            elif isinstance(resultado, str):
                falhas.append(resultado)

        self.sudo().write({
            "canais_enviados": ", ".join(sorted(set(canais))) or _("nenhum"),
            "destinatarios": ", ".join(nomes),
            "falhas": "\n".join(falhas) or False,
        })
        return True

    def _gz_criar_atividade(self, destinatario):
        self.ensure_one()
        modelo = self.res_model or self._name
        registro_id = self.res_id or self.id
        self.env["mail.activity"].sudo().create({
            "res_model_id": self.env["ir.model"]._get_id(modelo),
            "res_id": registro_id,
            # Obra 2811 (F2.3, ODO-2): o tipo próprio do alerta, fora da caixa do gestor
            "activity_type_id": self.env.ref(TIPO_ALERTA).id,
            "summary": self.titulo[:80],
            "note": self.mensagem.replace("\n", "<br/>"),
            "user_id": destinatario.user_id.id,
            "date_deadline": fields.Date.context_today(self),
        })
        # O SINO do Odoo (28/09/2026): a atividade vai para o relógio; a
        # notificação na caixa de entrada é o que chama a atenção na hora,
        # em qualquer tela.
        self.sudo().message_post(
            body=Markup("<br/>").join((self.mensagem or "").split("\n")),
            subject=self.titulo,
            message_type="notification", subtype_xmlid="mail.mt_comment",
            partner_ids=[destinatario.user_id.partner_id.id],
            author_id=self.env.ref("base.partner_root").id)

    def _gz_canal_extra(self, destinatario):
        """Ponto de extensão para canais além da atividade.

        Vazio por desenho: este módulo não conhece provedor nenhum. O
        ``gz_alertas_whatsapp`` sobrescreve com o envio real.

        :returns: True se enviou, string com o motivo se falhou, False se
            não se aplica.
        """
        return False
