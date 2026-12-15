# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Escalonamento de alerta sem resposta.

O problema
----------
O gz.alerta avisa e para por aí. Um alerta de trinta dias atrás e um de
hoje ficam na mesma lista, com o mesmo peso visual — e a pilha de
avisos antigos ensina o operador a ignorar os novos. Aviso que ninguém
lê é pior que aviso nenhum: dá a sensação de que o sistema está
vigiando.

O que falta não é mais notificação. É saber o que continua aberto e
insistir com quem tem alçada para resolver.

A peça que não existia
----------------------
O alerta não tinha estado. Sem ele não há como distinguir "resolvido"
de "ignorado", e portanto não há o que escalar. Este arquivo acrescenta
o ciclo de vida e o escalonamento por tempo.

Por que reconhecer é diferente de resolver
------------------------------------------
Três estados, não dois. "Ciente" é quem viu e está tratando — para o
sistema parar de insistir sem que o problema esteja resolvido. Sem esse
meio-termo, o operador só teria como calar o alerta marcando resolvido
o que ainda não está, e a informação viraria mentira.
"""
import logging

from odoo import _, api, fields, models

from .gz_alerta import TIPO_ALERTA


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
GZ_TETO_CRON = 500

_logger = logging.getLogger(__name__)


class GzAlerta(models.Model):
    _inherit = "gz.alerta"

    estado = fields.Selection(
        [("aberto", "Aberto"),
         ("ciente", "Ciente"),
         ("resolvido", "Resolvido")],
        string="Situação", default="aberto", index=True, tracking=True,
        help="Aberto: ninguém tocou. Ciente: alguém viu e está "
             "tratando — o escalonamento para. Resolvido: encerrado.")
    responsavel_id = fields.Many2one(
        "res.users", string="Tratando", tracking=True,
        help="Preenchido ao marcar como Ciente.")
    nivel_escalonamento = fields.Integer(
        string="Nível", default=0, readonly=True,
        help="Quantas vezes já foi escalado. Zero = ainda no "
             "destinatário original.")
    escalado_em = fields.Datetime(string="Último escalonamento",
                                  readonly=True)
    dias_aberto = fields.Integer(
        string="Dias em aberto", compute="_compute_dias_aberto",
        help="O que diferencia um alerta de hoje de um de um mês atrás.")

    @api.depends("create_date", "estado")
    def _compute_dias_aberto(self):
        agora = fields.Datetime.now()
        for rec in self:
            if rec.estado == "resolvido" or not rec.create_date:
                rec.dias_aberto = 0
            else:
                rec.dias_aberto = (agora - rec.create_date).days

    # ------------------------------------------------------------------
    # Ações do operador
    # ------------------------------------------------------------------
    def action_gz_ciente(self):
        """Assume o alerta sem declará-lo resolvido.

        Existe para o operador poder calar a insistência de forma
        honesta. Sem este estado, a única saída seria marcar resolvido
        o que ainda não está — e aí o histórico registra uma coisa que
        não aconteceu.
        """
        return self.write({
            "estado": "ciente",
            "responsavel_id": self.env.user.id,
        })

    def action_gz_resolver(self):
        return self.write({"estado": "resolvido"})

    def action_gz_reabrir(self):
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "action_gz_reabrir", self.env.uid)
        return self.write({
            "estado": "aberto",
            "responsavel_id": False,
            "nivel_escalonamento": 0,
            "escalado_em": False,
        })

    # ------------------------------------------------------------------
    # Escalonamento
    # ------------------------------------------------------------------
    @api.model
    def _cron_gz_escalonar(self):
        """Sobe o alerta que ninguém tratou.

        Escala apenas o que está ABERTO: quem marcou Ciente já assumiu,
        e insistir com o gestor nesse caso seria ruído sobre alguém que
        fez o que devia.

        Cada nível dispara UMA vez — nivel_escalonamento é o que impede
        o cron de repetir a notificação todo dia. Sem essa guarda, o
        escalonamento viraria o mesmo problema que veio resolver.
        """
        param = self.env["ir.config_parameter"].sudo()
        dias_n1 = int(param.get_param("gz_automation.escalonar_dias_n1", "3"))
        dias_n2 = int(param.get_param("gz_automation.escalonar_dias_n2", "7"))

        agora = fields.Datetime.now()
        escalados = 0
        for nivel, dias in ((1, dias_n1), (2, dias_n2)):
            limite = fields.Datetime.subtract(agora, days=dias)
            pendentes = self.search([
                ("estado", "=", "aberto"),
                ("nivel_escalonamento", "=", nivel - 1),
                ("create_date", "<=", limite),
            ], limit=GZ_TETO_CRON)
            for alerta in pendentes:
                try:
                    with self.env.cr.savepoint():
                        alerta._escalonar(nivel)
                    escalados += 1
                except Exception as exc:  # noqa: BLE001
                    _logger.warning(
                        "GZ alerta: falha ao escalonar '%s': %s",
                        alerta.titulo, exc)

        if escalados:
            _logger.info("GZ alerta: %s escalonado(s).", escalados)
        return True

    def _escalonar(self, nivel):
        """Notifica o nível seguinte e registra.

        A atividade vai para o responsável do NÍVEL, não para quem
        recebeu o alerta original — escalar significa mudar de
        interlocutor, não repetir para o mesmo.
        """
        self.ensure_one()
        destino = self._gz_destinatario_escalonamento(nivel)
        if not destino:
            _logger.info(
                "GZ alerta: nível %s sem destinatário configurado — '%s' "
                "não foi escalado.", nivel, self.titulo)
            return

        modelo_id = self.env["ir.model"]._get_id("gz.alerta")
        tipo = self.env.ref(TIPO_ALERTA)    # obra 2811 (F2.3): o tipo próprio do alerta
        ja_tem = self.env["mail.activity"].search_count([
            ("res_model_id", "=", modelo_id),
            ("res_id", "=", self.id),
            ("user_id", "=", destino.id),
        ])
        if not ja_tem:
            self.env["mail.activity"].create({
                "res_model_id": modelo_id,
                "res_id": self.id,
                "activity_type_id": tipo.id,
                "user_id": destino.id,
                "summary": _("Alerta sem tratamento há %s dia(s)")
                % self.dias_aberto,
                "note": _("<p><b>%s</b></p><p>%s</p><p>Aberto há %s dia(s) "
                          "sem ninguém assumir.</p>")
                % (self.titulo, self.mensagem or "", self.dias_aberto),
                "date_deadline": fields.Date.context_today(self),
            })

        self.write({
            "nivel_escalonamento": nivel,
            "escalado_em": fields.Datetime.now(),
        })
        self.message_post(body=_(
            "Escalado para o nível %(n)s — %(user)s. Aberto há "
            "%(dias)s dia(s) sem tratamento.",
            n=nivel, user=destino.name, dias=self.dias_aberto))

    def _gz_destinatario_escalonamento(self, nivel):
        """Quem recebe cada nível.

        Configurado por parâmetro em vez de campo em modelo próprio:
        são dois usuários, e um modelo de hierarquia de escalonamento
        seria estrutura demais para o tamanho do problema. Se um dia
        houver mais níveis ou regras por tipo de alerta, aí vale.
        """
        self.ensure_one()
        param = self.env["ir.config_parameter"].sudo()
        chave = "gz_automation.escalonar_user_n%s" % nivel
        user_id = param.get_param(chave)
        if user_id:
            usuario = self.env["res.users"].browse(int(user_id)).exists()
            if usuario:
                return usuario
        return self.env["res.users"]
