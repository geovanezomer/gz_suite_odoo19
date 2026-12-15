import logging
import requests
from odoo import models, fields, api
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class WlGroup(models.Model):
    _name = 'wl.group'
    _description = 'Grupo WhatsApp'
    _order = 'sequence, id'
    _inherit = ['mail.thread']

    # ── Identificação ──────────────────────────────────────────────────────
    name       = fields.Char(string='Nome do grupo', required=True)
    company_id = fields.Many2one(
        'res.company', string='Empresa', required=True,
        default=lambda self: self.env.company,
    )
    sequence   = fields.Integer(string='Ordem', default=10)
    # ── WhatsApp ───────────────────────────────────────────────────────────
    whatsapp_group_id = fields.Char(
        string='ID do grupo no WhatsApp',
        index=True,
        help='ID no formato 120363xxxxxx@g.us — obtido pela Evolution API',
    )
    invite_link = fields.Char(string='Link de convite atual')
    max_size = fields.Integer(
        string='Limite de membros',
        default=lambda self: int(
            self.env['ir.config_parameter'].sudo()
            .get_param('wl.group_max_size', 1000)
        ),
    )

    # ── Status ─────────────────────────────────────────────────────────────
    state = fields.Selection([
        ('ready',    '⏳ Pronto'),
        ('open',     '🟢 Aberto'),
        ('full',     '🔴 Cheio'),
        ('closed',   '🔒 Fechado'),
    ], default='ready', string='Status', tracking=True)

    member_count = fields.Integer(
        string='Membros',
        compute='_compute_member_count',
        store=True,
    )
    occupancy_pct = fields.Float(
        string='Ocupação %',
        compute='_compute_member_count',
        store=True,
    )
    live_member_count = fields.Integer(
        string='Membros (contagem ao vivo)', default=0,
        help='Última contagem real recebida da Evolution API — fonte de '
             'verdade quando disponível (mais confiável que contar os '
             'registros de wl.lead, que só refletem o que já foi '
             'sincronizado manualmente).',
    )
    live_count_synced_at = fields.Datetime(string='Contagem ao vivo sincronizada em')

    # ── Discuss — canal espelhado ──────────────────────────────────────────
    discuss_channel_id = fields.Many2one(
        'discuss.channel',
        string='Canal no Discuss',
        readonly=True,
        help='Canal do Discuss que espelha este grupo do WhatsApp.',
    )

    # ── Relacionamentos ────────────────────────────────────────────────────
    lead_ids = fields.One2many('wl.lead', 'group_id', string='Leads no grupo')
    pool_id = fields.Many2one(
        'wl.group.pool', string='Funil de Distribuição', ondelete='set null',
        help='Se este grupo faz parte de uma família de grupos com '
             'transbordo automático, o funil correspondente.',
    )

    # ── Sincronização com o WhatsApp conectado ──────────────────────────────
    @api.private
    @api.model
    def action_fetch_and_sync_groups(self):
        """Busca TODOS os grupos do número atualmente conectado ao
        provedor (Evolution) e cria/atualiza os registros wl.group
        correspondentes — assim o usuário escolhe entre os grupos reais
        do celular conectado, em vez de digitar o ID manualmente.

        Retorna os grupos encontrados (lista de dicts) para exibição
        num wizard de seleção.

        Fora do RPC (`@api.private`, onda a4): não é botão; quem chama
        é o ``default_get`` do assistente "Buscar Grupos do WhatsApp",
        em Python, que continua valendo."""
        from .wl_provider import get_provider
        provider = get_provider(self.env)
        groups = provider.fetch_groups()

        for group in groups:
            existing = self.search([
                ('whatsapp_group_id', '=', group['id']),
            ], limit=1)
            if existing:
                existing.write({'name': group['name']})
            else:
                self.create({
                    'name': group['name'],
                    'whatsapp_group_id': group['id'],
                    'state': 'open',
                })
        return groups

    @api.model
    def _sync_live_member_counts(self, groups_recordset=None):
        """Atualiza a contagem REAL de membros (via Evolution API) dos
        grupos que já têm whatsapp_group_id. Se o provedor não suportar
        grupos (Meta Cloud API), não faz nada — o compute cai de volta
        pra contagem por wl.lead automaticamente.

        `groups_recordset`: opcional, restringe a sincronização a um
        subconjunto (senão, sincroniza todos os grupos com ID definido)."""
        from .wl_provider import WlProviderError, get_provider

        provider = get_provider(self.env)
        try:
            live_groups = provider.fetch_groups()
        except WlProviderError as exc:
            _logger.info(
                "Whats MKT: contagem ao vivo indisponível neste provedor: %s", str(exc)
            )
            return
        except Exception as exc:  # noqa: BLE001 — nunca deve quebrar o cron
            _logger.warning("Whats MKT: falha ao buscar contagem ao vivo: %s", str(exc))
            return

        by_wa_id = {g["id"]: g["participant_count"] for g in live_groups}

        target = groups_recordset if groups_recordset is not None else self.search([
            ("whatsapp_group_id", "!=", False),
        ])
        now = fields.Datetime.now()
        for group in target:
            if group.whatsapp_group_id not in by_wa_id:
                continue
            group.write({
                "live_member_count": by_wa_id[group.whatsapp_group_id],
                "live_count_synced_at": now,
            })
            group._recompute_state()

    # ── Computes ───────────────────────────────────────────────────────────
    @api.depends('lead_ids.state', 'live_member_count', 'live_count_synced_at')
    def _compute_member_count(self):
        for rec in self:
            if rec.live_count_synced_at:
                active = rec.live_member_count
            else:
                active = len(rec.lead_ids.filtered(lambda l: l.state == 'active'))
            rec.member_count  = active
            rec.occupancy_pct = (active / rec.max_size * 100) if rec.max_size else 0

    # ── Evolution API helpers ──────────────────────────────────────────────
    def _evolution_headers(self):
        ICP = self.env['ir.config_parameter'].sudo()
        return {
            'apikey': ICP.get_param('wl.evolution_key', ''),
            'Content-Type': 'application/json',
        }

    def _evolution_url(self, path):
        ICP = self.env['ir.config_parameter'].sudo()
        base     = ICP.get_param('wl.evolution_url', '').rstrip('/')
        instance = ICP.get_param('wl.evolution_instance', '')
        return f'{base}/{path}/{instance}'

    def _evo_post(self, path, payload):
        url  = self._evolution_url(path)
        resp = requests.post(url, json=payload,
                             headers=self._evolution_headers(), timeout=15)
        resp.raise_for_status()
        return resp.json()

    def _evo_get(self, path):
        url  = self._evolution_url(path)
        resp = requests.get(url, headers=self._evolution_headers(), timeout=15)
        resp.raise_for_status()
        return resp.json()

    # ── Ações de grupo ─────────────────────────────────────────────────────
    def _wl_conferir_acesso(self):
        """Botões que falam com a Evolution usam a chave lida em ``sudo``:
        conferem antes que o usuário pode alterar ESTES grupos (ACL + regra
        multiempresa). O ``call_button`` do Odoo 19 não confere os ids;
        até aqui a proteção era só a leitura do ``whatsapp_group_id`` vir
        antes da chamada — basta a ordem mudar para a chave trabalhar para
        quem não acessa o grupo (onda a4, 16/10/2026)."""
        self.check_access("write")

    def action_open(self):
        """Abre o grupo para receber mensagens (remove restrições de admin)."""
        self._wl_conferir_acesso()
        for rec in self:
            if not rec.whatsapp_group_id:
                continue
            try:
                rec._evo_post('group/updateSetting', {
                    'groupJid': rec.whatsapp_group_id,
                    'action': 'not_announcement',  # todos podem enviar
                })
                rec.write({'state': 'open'})
                _logger.info('WL: grupo "%s" aberto.', rec.name)
            except Exception as e:
                _logger.error('WL: erro ao abrir grupo %s: %s', rec.name, str(e))

    def action_close(self):
        """Fecha o grupo — só admins podem enviar."""
        self._wl_conferir_acesso()
        for rec in self:
            if not rec.whatsapp_group_id:
                continue
            try:
                rec._evo_post('group/updateSetting', {
                    'groupJid': rec.whatsapp_group_id,
                    'action': 'announcement',  # só admins
                })
                rec.write({'state': 'closed'})
                _logger.info('WL: grupo "%s" fechado.', rec.name)
            except Exception as e:
                _logger.error('WL: erro ao fechar grupo %s: %s', rec.name, str(e))

    def action_refresh_invite_link(self):
        """Busca o link de convite atualizado da Evolution API.
        Endpoint correto v2: GET /group/inviteCode/{instance}?groupJid={groupId}
        """
        self._wl_conferir_acesso()
        self.ensure_one()
        if not self.whatsapp_group_id:
            raise UserError('Defina o ID do grupo WhatsApp antes.')
        try:
            # _evolution_url monta {base}/{path}/{instance} — não serve aqui.
            # O endpoint de inviteCode recebe o groupJid como query param.
            ICP = self.env['ir.config_parameter'].sudo()
            base     = ICP.get_param('wl.evolution_url', '').rstrip('/')
            instance = ICP.get_param('wl.evolution_instance', '')
            url  = f'{base}/group/inviteCode/{instance}'
            resp = requests.get(
                url,
                headers=self._evolution_headers(),
                params={'groupJid': self.whatsapp_group_id},
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            code = data.get('inviteCode') or data.get('code', '')
            link = f'https://chat.whatsapp.com/{code}' if code else ''
            self.write({'invite_link': link})
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Link atualizado ✅',
                    'message': link,
                    'type': 'success',
                },
            }
        except Exception as e:
            raise UserError(f'Erro ao buscar link: {str(e)}')

    def action_sync_members(self):
        """Sincroniza membros do grupo com os leads no Odoo."""
        self._wl_conferir_acesso()
        self.ensure_one()
        if not self.whatsapp_group_id:
            raise UserError('Defina o ID do grupo WhatsApp antes.')
        try:
            # Evolution API v2: endpoint correto é /group/fetchAllGroups/{instance}?getParticipants=true
            # A função _evolution_url adiciona /instance no final, então precisamos construir manualmente
            ICP = self.env['ir.config_parameter'].sudo()
            base     = ICP.get_param('wl.evolution_url', '').rstrip('/')
            instance = ICP.get_param('wl.evolution_instance', '')
            headers  = self._evolution_headers()
            
            # Chamar endpoint correto
            url = f'{base}/group/fetchAllGroups/{instance}?getParticipants=true'
            resp = requests.get(url, headers=headers, timeout=15)
            resp.raise_for_status()
            
            # Filtrar para o grupo específico
            all_groups = resp.json()
            target_group = None
            for group in all_groups:
                if group.get('id') == self.whatsapp_group_id:
                    target_group = group
                    break
            
            if not target_group:
                raise UserError(f'Grupo {self.whatsapp_group_id} não encontrado na Evolution API')
            
            # Extrair participantes
            participants = target_group.get('participants', [])
            synced = 0
            for p in participants:
                # Participante tem formato: {"id": "123@lid", "admin": "superadmin"}
                phone_id = p.get('id', '')
                # Remover sufixo @lid ou @s.whatsapp.net
                phone = phone_id.replace('@lid', '').replace('@s.whatsapp.net', '').replace('@c.us', '')
                if not phone or not phone.isdigit():
                    _logger.debug('WL: ignorando participante inválido: %s', phone_id)
                    continue
                
                # Buscar lead existente
                existing = self.env['wl.lead'].search([
                    ('phone', '=', phone),
                    ('group_id', '=', self.id),
                ], limit=1)
                
                if not existing:
                    # Criar novo lead
                    self.env['wl.lead'].create({
                        'phone':     phone,
                        'name':      phone,  # Usar phone como name (não temos nome aqui)
                        'group_id':  self.id,
                        'state':     'active',
                        'joined_at': fields.Datetime.now(),
                    })
                    synced += 1
                    _logger.info('WL: novo participante sincronizado: %s no grupo %s', phone, self.name)
            
            self._recompute_state()
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Sincronizado ✅',
                    'message': f'{synced} novos membros adicionados ({len(participants)} total no grupo).',
                    'type': 'success',
                },
            }
        except Exception as e:
            _logger.error('WL: erro ao sincronizar membros: %s', str(e))
            raise UserError(f'Erro ao sincronizar: {str(e)}')

    def _recompute_state(self):
        """Atualiza estado do grupo baseado na ocupação. Usa
        member_count, que prioriza a contagem AO VIVO da Evolution
        quando disponível (mais confiável que contar só os wl.lead
        já sincronizados)."""
        for rec in self:
            active = rec.member_count
            if rec.state not in ('closed',) and active >= rec.max_size:
                rec.write({'state': 'full'})
            elif rec.state == 'full' and active < rec.max_size:
                rec.write({'state': 'open'})

    # ── Discuss: criar/garantir canal espelhado ────────────────────────────
    def _get_or_create_discuss_channel(self):
        """Cria ou retorna o canal do Discuss que espelha este grupo."""
        self.ensure_one()
        if self.discuss_channel_id:
            return self.discuss_channel_id

        channel = self.env['discuss.channel'].create({
            'name': f'WA — {self.name}',
            'channel_type': 'channel',
            'description': f'Espelho do grupo WhatsApp: {self.name}',
        })
        self.write({'discuss_channel_id': channel.id})
        return channel

    def action_open_discuss(self):
        """Abre o canal do Discuss para este grupo."""
        self.ensure_one()
        channel = self._get_or_create_discuss_channel()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'discuss.channel',
            'res_id': channel.id,
            'view_mode': 'form',
        }

    @api.private
    def action_send_message_to_group(self, text):
        """Envia mensagem de texto para o grupo (usa o provedor
        configurado — Evolution ou Meta).

        Fora do RPC (`@api.private`, onda a4): não é botão (recebe texto
        livre) e manda direto pelo provedor, sem modo teste nem teto por
        hora — por RPC, qualquer interno falava no grupo sem deixar rastro
        no Discuss. Para falar no grupo pela tela: o canal espelho."""
        self.ensure_one()
        if not self.whatsapp_group_id:
            raise UserError('ID do grupo WhatsApp não configurado.')
        from .wl_provider import get_provider
        provider = get_provider(self.env)
        provider.send_text(self.whatsapp_group_id, text)

    def action_view_leads(self):
        """Abre a lista de leads/membros deste grupo."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': f'Membros — {self.name}',
            'res_model': 'wl.lead',
            'view_mode': 'list,form',
            'domain': [('group_id', '=', self.id)],
            'context': {'default_group_id': self.id},
        }
