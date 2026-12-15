# Copyright (C) 2025 GZ Consultoria
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Templates de WhatsApp usados pela extensão Chrome de recepção.
#
# Diferentemente das gz.clinica.whatsapp.rule (que disparam
# automaticamente por eventos ou horário), estes templates são
# usados MANUALMENTE pela recepcionista, escolhidos no painel da
# extensão para envio pontual a UM paciente numa conversa aberta.
#
# Compartilham a MESMA pipeline de envio do gz_clinica_whatsapp
# (opt-out, teto por hora, retry) — só que sem regra de matching:
# a recepcionista escolhe o template + o paciente diretamente.

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class GzRecepcaoTemplate(models.Model):
    _name = "gz.recepcao.template"
    _description = "Template de WhatsApp para Recepção"
    _order = "sequence, name"

    name = fields.Char("Nome", required=True, translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)

    categoria = fields.Selection(
        [
            ("confirmacao", "Confirmação de consulta"),
            ("lembrete", "Lembrete"),
            ("remarcacao", "Remarcação"),
            ("cancelamento", "Cancelamento"),
            ("orientacao", "Orientação pré/pós-consulta"),
            ("financeiro", "Financeiro (cobrança/boleto)"),
            ("saudacao", "Saudação / boas-vindas"),
            ("outro", "Outro"),
        ],
        required=True,
        default="outro",
        help=(
            "Usada para ranquear templates no painel. Ex: se o paciente "
            "tem consulta hoje, templates de 'confirmação' sobem no topo."
        ),
    )

    body = fields.Text(
        "Corpo da mensagem",
        required=True,
        help=(
            "Placeholders disponíveis (usam a mesma renderização das "
            "regras do gz_clinica_whatsapp):\n"
            "  {paciente}       — nome completo\n"
            "  {primeiro_nome}  — primeiro nome\n"
            "  {data}           — data da PRÓXIMA consulta (DD/MM/AAAA)\n"
            "  {hora}           — hora da PRÓXIMA consulta (HH:MM)\n"
            "  {profissional}   — nome do profissional da próxima consulta\n"
            "  {especialidade}  — especialidade\n"
            "  {consultorio}    — nome do consultório\n"
            "  {endereco}       — endereço da filial\n"
            "  {clinica}        — nome da empresa/filial\n"
        ),
    )

    company_id = fields.Many2one(
        "res.company", string="Filial", required=True,
        default=lambda self: self.env.company,
        help="Templates ficam restritos à filial — recepção da unidade X "
             "não vê templates da unidade Y.",
    )

    # ── Anti-spam pontual ─────────────────────────────────────────────
    # Se a recepcionista clicar 3x seguido no mesmo template pro mesmo
    # paciente por engano, só o primeiro é enviado. Janela padrão de
    # 5 min é razoável para atendimento humano — se quiser reenviar de
    # verdade, espera 5 min ou escolhe outro template.
    cooldown_minutes = fields.Integer(
        "Cooldown (minutos)",
        default=5,
        help=(
            "Se o mesmo template já foi enviado a este paciente nos "
            "últimos N minutos, o novo envio é bloqueado — evita erro "
            "de clique duplo. 0 = sem cooldown."
        ),
    )

    @api.constrains("body")
    def _check_body_not_empty(self):
        for rec in self:
            if not (rec.body or "").strip():
                raise ValidationError(_(
                    "O corpo do template não pode ficar vazio."
                ))

    @api.constrains("cooldown_minutes")
    def _check_cooldown_positive(self):
        for rec in self:
            if rec.cooldown_minutes < 0:
                raise ValidationError(_(
                    "Cooldown não pode ser negativo."
                ))

    def render_for_partner(self, partner):
        """Renderiza usando a próxima consulta futura como contexto.

        Se não houver consulta futura, usa mock textual para evitar
        placeholders vazios ficarem visíveis na mensagem
        ("Sua consulta em {data} às {hora}" viraria uma string quebrada).
        Nesses casos a recepcionista normalmente escolheria um template
        que não usa esses placeholders — mas a proteção existe.
        """
        self.ensure_one()
        Consulta = self.env["gz.clinica.consulta"]
        proxima = Consulta.search([
            ("paciente_id", "=", partner.id),
            ("estado", "in", ("agendada", "sala_espera", "aguardando_triagem",
                              "em_triagem", "aguardando_medico")),
            ("data_hora", ">=", fields.Datetime.now()),
        ], limit=1, order="data_hora asc")

        if proxima:
            # Reusa a MESMA renderização do gz_clinica_whatsapp para
            # manter placeholders idênticos entre templates automáticos
            # e templates manuais — quem edita não precisa aprender dois
            # dialetos.
            Rule = self.env["gz.clinica.whatsapp.rule"]
            fake_rule = Rule.new({"body": self.body})
            ctx = fake_rule._render_context(proxima)
        else:
            # Fallback quando não há consulta futura
            nome = partner.name or "Paciente"
            ctx = {
                "paciente": nome,
                "primeiro_nome": nome.split()[0] if nome else "Paciente",
                "data": "",
                "hora": "",
                "profissional": "",
                "especialidade": "",
                "consultorio": "",
                "endereco": "",
                "clinica": self.company_id.name or "",
            }

        body = self.body or ""
        for key, value in ctx.items():
            body = body.replace("{" + key + "}", str(value or ""))
        return body
