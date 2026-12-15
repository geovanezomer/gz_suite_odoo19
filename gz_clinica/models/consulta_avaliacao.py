# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Avaliação do atendimento — nota, comentário e leitura.

O bug que isto corrige
----------------------
A API do aplicativo gravava ``gz_nps``, campo definido no
``gz_clinica_automation``. Mas o gz_clinica NÃO depende dessa ponte —
ela é auto_install e existe para ligar clínica e automação, não o
contrário.

Numa base sem a ponte instalada, avaliar pelo app quebrava com erro de
campo inexistente. Erro de dependência invertida: o módulo de baixo
usando algo do módulo de cima.

A avaliação pertence ao gz_clinica: é um dado do atendimento, não da
automação. A régua apenas PERGUNTA; a resposta é do prontuário.

O que faltava além disso
------------------------
O comentário do paciente ia para o chatter e morria lá — não dava para
filtrar, agrupar nem comparar. Nota sem comentário diz que algo está
errado; só o comentário diz o quê.

E não havia leitura nenhuma por profissional. Média solta não orienta
decisão: o que orienta é ver que um profissional caiu de 9 para 7 no
último mês, ou que as notas baixas se concentram num horário.

O que NÃO fizemos
-----------------
Nada de ranking público de profissionais. Nota de paciente tem viés
conhecido — quem espera muito avalia mal o médico, quem recebe a receita
que queria avalia bem. Transformar isso em placar cria incentivo errado
e conflito interno. Os números existem para conversa, não para exposição.
"""
import logging

from markupsafe import Markup

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

# Faixas do NPS clássico. Detratores pesam mais que promotores no
# cálculo justamente porque quem tem má experiência conta para mais
# gente do que quem teve boa.
LIMITE_PROMOTOR = 9
LIMITE_NEUTRO = 7


class ConsultaAvaliacao(models.Model):
    _inherit = "gz.clinica.consulta"

    # `aggregator="avg"` (upgrade clínico, T10): Integer agrega por soma
    # (`odoo/orm/fields_numeric.py`), e o pivô mostrava "90" para dez notas
    # 9. A média aqui ainda conta o 0 gravado de quem não respondeu — por
    # isso o relatório de satisfação lê a visão SQL
    # (`gz.clinica.relatorio.atendimento.nota`, vazia sem resposta).
    gz_nps = fields.Integer(
        string="Nota de satisfação", copy=False, tracking=True, index=True,
        aggregator="avg",
        help="Resposta da pesquisa pós-atendimento, de 0 a 10. Sem resposta "
             "fica 0 com \"Avaliado em\" vazio: filtre as avaliadas antes de "
             "tirar média.")
    gz_nps_comentario = fields.Text(
        string="Comentário do paciente", copy=False,
        help="Nota diz que algo está errado; o comentário diz o quê. "
             "Guardado em campo próprio e não só no chatter, para poder "
             "ser lido em conjunto.")
    gz_nps_em = fields.Datetime(string="Avaliado em", readonly=True, copy=False, help="Quando o paciente avaliou o atendimento.")
    gz_nps_faixa = fields.Selection(
        [("promotor", "Promotor"), ("neutro", "Neutro"),
         ("detrator", "Detrator")],
        string="Faixa", compute="_compute_gz_nps_faixa", store=True,
        help="9-10 promotor, 7-8 neutro, 0-6 detrator.")
    gz_nps_tratado = fields.Boolean(
        string="Retorno feito", copy=False,
        help="Marque depois de falar com o paciente. Nota baixa sem "
             "retorno é reclamação que ninguém respondeu.")

    @api.depends("gz_nps", "gz_nps_em")
    def _compute_gz_nps_faixa(self):
        for rec in self:
            if not rec.gz_nps_em:
                rec.gz_nps_faixa = False
            elif rec.gz_nps >= LIMITE_PROMOTOR:
                rec.gz_nps_faixa = "promotor"
            elif rec.gz_nps >= LIMITE_NEUTRO:
                rec.gz_nps_faixa = "neutro"
            else:
                rec.gz_nps_faixa = "detrator"

    def gz_registrar_avaliacao(self, nota, comentario=""):
        """Grava a avaliação. Chamado pela API e pelo webhook.

        Método de modelo e não lógica de controller: o app, o WhatsApp e
        a recepção usam o mesmo caminho, e regra duplicada em três
        lugares diverge no primeiro ajuste.

        Detrator gera ATIVIDADE para o profissional. Nota baixa que
        ninguém lê é pior que nota nenhuma — cria a impressão de que a
        clínica pergunta por educação.
        """
        self.ensure_one()
        try:
            valor = int(nota)
        except (TypeError, ValueError):
            return False
        if not 0 <= valor <= 10:
            return False

        self.write({
            "gz_nps": valor,
            "gz_nps_comentario": (comentario or "").strip() or False,
            "gz_nps_em": fields.Datetime.now(),
        })

        icone = "⭐" if valor >= LIMITE_PROMOTOR else (
            "😐" if valor >= LIMITE_NEUTRO else "⚠")
        # Markup com os valores como ARGUMENTO: a marcação do texto
        # renderiza e o comentário do paciente sai escapado. Com `str`
        # puro, `message_post` escapava tudo e o chatter mostrava "<b>"
        # literal (mesma classe de defeito de test_chatter_html).
        corpo = Markup("%s <b>%s</b>") % (
            icone, _("Avaliação: %(nota)s/10", nota=valor))
        if comentario:
            corpo += Markup("<br/>%s") % comentario
        self.message_post(body=corpo)

        if self.gz_nps_faixa == "detrator":
            self._gz_alertar_detrator()
        return True

    def _gz_alertar_detrator(self):
        """Abre atividade para quem atendeu.

        Para o PROFISSIONAL e não para a recepção: quem pode entender o
        que aconteceu é quem estava na sala. A recepção veria um número
        sem contexto.
        """
        self.ensure_one()
        responsavel = (self.profissional_id.user_id
                       or self.env.ref("base.user_admin", raise_if_not_found=False)
                       or self.env.user)
        modelo_id = self.env["ir.model"]._get_id("gz.clinica.consulta")
        ja_tem = self.env["mail.activity"].search_count([
            ("res_model_id", "=", modelo_id),
            ("res_id", "=", self.id),
        ])
        if ja_tem:
            return
        self.env["mail.activity"].create({
            "res_model_id": modelo_id,
            "res_id": self.id,
            "activity_type_id": self.env.ref("mail.mail_activity_data_call").id,
            "user_id": responsavel.id,
            "summary": _("Avaliação %s/10 — falar com o paciente") % self.gz_nps,
            "note": _("<p>%(paciente)s avaliou o atendimento com "
                      "<b>%(nota)s</b>.</p><p>%(coment)s</p>",
                      paciente=self.paciente_id.name, nota=self.gz_nps,
                      coment=self.gz_nps_comentario or _("Sem comentário.")),
            "date_deadline": fields.Date.context_today(self),
        })

    def action_gz_marcar_tratado(self):
        return self.write({"gz_nps_tratado": True})


class ProfissionalAvaliacao(models.Model):
    _inherit = "hr.employee"

    gz_nps_media = fields.Float(
        string="Nota média", compute="_compute_gz_nps",
        digits=(3, 1), groups="hr.group_hr_user", help="Nota média das avaliações (0 a 10).")
    gz_nps_total = fields.Integer(
        string="Avaliações", compute="_compute_gz_nps",
        groups="hr.group_hr_user", help="Quantas avaliações o profissional recebeu.")
    gz_nps_score = fields.Integer(
        string="NPS", compute="_compute_gz_nps", groups="hr.group_hr_user",
        help="Promotores menos detratores, em pontos percentuais. Vai de "
             "-100 a +100.")

    @api.depends_context("company")
    def _compute_gz_nps(self):
        """Média dos últimos 90 dias.

        Janela e não histórico inteiro: nota de dois anos atrás não diz
        nada sobre o atendimento de hoje, e diluiria uma queda recente —
        que é justamente o que se quer enxergar.
        """
        # UMA busca para todos os profissionais, agrupada em memória.
        #
        # A versão anterior buscava por profissional dentro do laço: na
        # lista de profissionais eram tantas consultas quantos
        # profissionais, e cada uma varria 90 dias de histórico.
        #
        # O agrupamento fica em Python e não em `_read_group` porque o
        # NPS precisa das NOTAS individuais — promotores e detratores se
        # contam uma a uma. Agregado no banco devolveria média, que não
        # basta.
        Consulta = self.env["gz.clinica.consulta"]
        desde = fields.Datetime.subtract(fields.Datetime.now(), days=90)

        self.gz_nps_total = 0
        self.gz_nps_media = 0.0
        self.gz_nps_score = 0
        if not self:
            return

        # `search` + `read`, não `search_fetch`: este último existe em
        # versões recentes do Odoo mas não é usado em lugar nenhum do
        # portfólio, e supor API é o erro que mais custou nesta base.
        # `read` de dois campos traz exatamente o necessário.
        por_profissional = {}
        avaliacoes = Consulta.sudo().search([
            ("profissional_id", "in", self.ids),
            ("gz_nps_em", ">=", desde),
        ])
        for dados in avaliacoes.read(["profissional_id", "gz_nps"]):
            prof = dados["profissional_id"]
            prof_id = prof[0] if prof else False
            if prof_id:
                por_profissional.setdefault(prof_id, []).append(
                    dados["gz_nps"])

        for prof in self:
            notas = [n for n in por_profissional.get(prof.id, [])
                     if n is not None]
            prof.gz_nps_total = len(notas)
            if not notas:
                continue
            prof.gz_nps_media = sum(notas) / len(notas)
            promotores = len([n for n in notas if n >= LIMITE_PROMOTOR])
            detratores = len([n for n in notas if n < LIMITE_NEUTRO])
            prof.gz_nps_score = round(
                (promotores - detratores) * 100.0 / len(notas))

    def action_gz_ver_avaliacoes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Avaliações de %s") % self.name,
            "res_model": "gz.clinica.consulta",
            "view_mode": "list,form",
            "domain": [("profissional_id", "=", self.id),
                       ("gz_nps_em", "!=", False)],
            "context": {"search_default_group_faixa": 1},
        }
