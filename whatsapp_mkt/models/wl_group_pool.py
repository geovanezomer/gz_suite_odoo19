# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Funil de Distribuição de Grupos: representa uma FAMÍLIA de grupos
# (ex: "Turma Tesouro Direto — Ago/2026"), não um grupo único. Quando o
# grupo atualmente aberto se aproxima do limite, o próximo é criado
# automaticamente via Evolution API — quem se cadastra é direcionado
# sempre pro grupo com vaga, sem intervenção manual.

import logging
import re
import unicodedata

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .wl_provider import WlProviderError, get_provider

_logger = logging.getLogger(__name__)


class WlGroupPool(models.Model):
    _name = "wl.group.pool"
    _description = "Funil de Distribuição de Grupos WhatsApp"
    _order = "name"
    _inherit = ["mail.thread"]

    name = fields.Char(string="Nome do funil", required=True, tracking=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda self: self.env.company,
    )
    active = fields.Boolean(string="Ativo", default=True)
    slug = fields.Char(
        string="Identificador na URL", required=True, copy=False,
        help="Usado na URL pública de entrada. Gerado automaticamente a "
             "partir do nome — só letras, números e hífen.",
    )
    group_name_pattern = fields.Char(
        string="Padrão de nome dos grupos", default="Turma %s",
        help="'%s' é substituído pelo número sequencial do grupo. "
             "Ex: 'Turma %s' gera 'Turma 1', 'Turma 2'...",
    )
    max_size_per_group = fields.Integer(
        string="Limite por grupo", default=950,
        help="Recomendado abaixo de 1024 (limite técnico do WhatsApp), "
             "com folga de segurança.",
    )
    overflow_margin = fields.Integer(
        string="Margem de transbordo", default=50,
        help="O próximo grupo é criado quando o atual atingir "
             "(limite - margem), não só quando encher de vez — evita "
             "que alguém espere a criação do grupo em tempo real.",
    )
    event_id = fields.Many2one(
        "event.event", string="Evento vinculado",
        help="Opcional. Liga este funil a um Evento do Odoo — inscritos "
             "nesse evento podem ser direcionados automaticamente.",
    )
    fallback_url = fields.Char(
        string="URL de contingência",
        help="Para onde redirecionar se a Evolution API estiver fora do "
             "ar no momento da entrada. Ex: uma página com o link do "
             "grupo copiado manualmente, ou um número de WhatsApp direto.",
    )

    current_group_id = fields.Many2one(
        "wl.group", string="Grupo atualmente aberto", readonly=True, copy=False,
    )
    pool_group_ids = fields.One2many(
        "wl.group", "pool_id", string="Grupos deste funil",
    )
    group_count = fields.Integer(string="Total de grupos", compute="_compute_group_count")
    total_members = fields.Integer(string="Total de membros", compute="_compute_group_count")

    @api.depends("pool_group_ids.member_count")
    def _compute_group_count(self):
        for rec in self:
            rec.group_count = len(rec.pool_group_ids)
            rec.total_members = sum(rec.pool_group_ids.mapped("member_count"))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("slug") and vals.get("name"):
                vals["slug"] = self._slugify(vals["name"])
        return super().create(vals_list)

    @staticmethod
    def _slugify(text):
        normalized = unicodedata.normalize("NFKD", text or "")
        ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_text).strip("-").lower()
        return slug or "funil"

    def action_view_groups(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Grupos — %s") % self.name,
            "res_model": "wl.group",
            "view_mode": "list,form",
            "domain": [("pool_id", "=", self.id)],
            "context": {"default_pool_id": self.id},
        }

    # Não é botão nem JS: o funil público chama em Python (`controllers/wl_funnel.py`, em `sudo`).
    # Por RPC, qualquer interno criava grupo real no WhatsApp — `@api.private` (INTA4, 16/10/2026,
    # item A.5).
    @api.private
    def action_adopt_existing_group(self, group):
        """Vincula um grupo JÁ criado manualmente a este funil, em vez
        de sempre exigir que o grupo nasça pelo sistema."""
        self.ensure_one()
        group.write({"pool_id": self.id})
        if not self.current_group_id:
            self.current_group_id = group.id

    # Não é botão nem JS: o funil público chama em Python (`controllers/wl_funnel.py`, em `sudo`).
    # Por RPC, qualquer interno criava grupo real no WhatsApp — `@api.private` (INTA4, 16/10/2026,
    # item A.5).
    @api.private
    def get_or_create_active_group(self, trigger_phone=None):
        """Ponto de entrada do funil: devolve o grupo que deve receber
        o próximo cadastro. Cria um grupo novo automaticamente se o
        atual estiver perto do limite (ou se ainda não existir nenhum).

        `trigger_phone`: telefone de quem está entrando agora — usado
        como participante inicial se for preciso criar um grupo (o
        WhatsApp exige ao menos 1 participante na criação)."""
        self.ensure_one()

        if self.current_group_id:
            # Contagem ao vivo é mais confiável — força uma atualização
            # pontual deste grupo específico antes de decidir.
            self.env["wl.group"]._sync_live_member_counts(
                groups_recordset=self.current_group_id
            )
            threshold = self.max_size_per_group - self.overflow_margin
            if self.current_group_id.member_count < threshold:
                return self.current_group_id

        return self._create_next_group(trigger_phone)

    def _create_next_group(self, trigger_phone=None):
        self.ensure_one()
        provider = get_provider(self.env)

        next_number = len(self.pool_group_ids) + 1
        name = (self.group_name_pattern or "Turma %s") % next_number

        participants = [trigger_phone] if trigger_phone else None
        try:
            result = provider.create_group(name, participant_phones=participants)
        except WlProviderError as exc:
            raise UserError(str(exc)) from exc

        new_group = self.env["wl.group"].create({
            "name": name,
            "whatsapp_group_id": result["id"],
            "invite_link": result.get("invite_link") or False,
            "state": "open",
            "max_size": self.max_size_per_group,
            "pool_id": self.id,
        })
        self.current_group_id = new_group.id
        _logger.info(
            "Whats MKT: novo grupo '%s' criado automaticamente pelo funil '%s'",
            name, self.name,
        )
        return new_group

    # Não é botão nem JS: o funil público chama em Python (`controllers/wl_funnel.py`, em `sudo`).
    # Por RPC, qualquer interno criava grupo real no WhatsApp — `@api.private` (INTA4, 16/10/2026,
    # item A.5).
    @api.private
    def action_join(self, phone=None, name=None):
        """Chamado pelo controller público. Decide o grupo, registra o
        wl.lead (best-effort — a pessoa ainda precisa de fato entrar no
        link do WhatsApp), e devolve o link de convite para redirect."""
        self.ensure_one()
        group = self.get_or_create_active_group(trigger_phone=phone)

        if phone:
            normalized = self.env["wl.lead"].normalize_phone(phone)
            if normalized:
                existing = self.env["wl.lead"].search([
                    ("phone", "=", normalized), ("group_id", "=", group.id),
                ], limit=1)
                if not existing:
                    self.env["wl.lead"].create({
                        "name": name or normalized,
                        "phone": normalized,
                        "group_id": group.id,
                        "state": "active",
                        "joined_at": fields.Datetime.now(),
                    })

        if not group.invite_link:
            # Grupo adotado manualmente pode não ter link cadastrado —
            # tenta buscar na hora.
            try:
                group.action_refresh_invite_link()
            except Exception:  # noqa: BLE001 — segue sem link, cai no fallback
                # except amplo engole erro de programação junto com a
                # falha esperada. O comportamento continua degradando
                # em silêncio — mas agora fica rastreável no log.
                _logger.debug("Falha ignorada", exc_info=True)

        return group.invite_link or self.fallback_url or False
