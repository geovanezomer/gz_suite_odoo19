# -*- coding: utf-8 -*-
import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .gz_telefone import normalizar_telefone

_logger = logging.getLogger(__name__)

# CEP de fallback quando o informado não é encontrado na base de CEPs —
# combinado com o usuário: Cocal do Sul/SC.
GZ_FALLBACK_CEP = "88845000"

# Valores "placeholder" pros campos estruturais de endereço que o cliente
# nunca vê nem digita — só existem pra satisfazer a validação de endereço
# completo do Odoo, sem serem dado fake de verdade (rua/número real viria
# de um formulário que não estamos mostrando).
GZ_ADDRESS_PLACEHOLDERS = {
    "street_name": "Não informado",
    "street_number": "S/N",
    "street2": "Não informado",
}


class ResPartner(models.Model):
    """Adiciona o botão de abrir conversa no WhatsApp no formulário de
    contato, ao lado do campo telefone. Também adiciona os helpers usados
    pelo checkout simplificado de eventos (captura de CPF/CEP no modal de
    inscrição, sem precisar passar pela tela de endereço do e-commerce)."""
    _inherit = 'res.partner'

    gz_is_prestador_pj = fields.Boolean(
        string="É prestador PJ",
        compute="_compute_gz_is_prestador_pj", store=True,
        help="Parceiro vinculado como PJ de algum funcionário.")

    @api.depends_context('company')
    def _compute_gz_is_prestador_pj(self):
        """True se é gz_pj_partner_id de algum hr.employee."""
        if "hr.employee" not in self.env:
            for p in self:
                p.gz_is_prestador_pj = False
            return
        Emp = self.env["hr.employee"].sudo()
        if "gz_pj_partner_id" not in Emp._fields:
            for p in self:
                p.gz_is_prestador_pj = False
            return
        pj_ids = set(Emp.with_context(active_test=False).search([
            ("gz_pj_partner_id", "in", self.ids)
        ]).mapped("gz_pj_partner_id").ids)
        for p in self:
            p.gz_is_prestador_pj = p.id in pj_ids

    def action_open_whatsapp_chat(self):
        """Abre o WhatsApp Web com o número de telefone do contato,
        sem mensagem pré-definida."""
        self.ensure_one()
        phone_number = normalizar_telefone(self.phone)
        if not phone_number:
            raise UserError(_(
                'O telefone deste contato (%s) não forma um número válido '
                'para o WhatsApp. Verifique o cadastro.'
            ) % (self.phone or '—'))
        return {
            'type': 'ir.actions.act_url',
            'url': "https://api.whatsapp.com/send?phone=" + phone_number,
            'target': 'new',
        }

    # ------------------------------------------------------------------
    # Checkout simplificado de eventos — CPF/CEP
    # ------------------------------------------------------------------
    @api.model
    def _gz_is_valid_cpf(self, cpf):
        """Valida CPF pelo algoritmo padrão de dígito verificador.
        Não bloqueia o fluxo de inscrição se inválido — só loga aviso
        (ver controllers/event_registration.py) pra não arriscar barrar
        uma venda por causa de falso negativo na validação."""
        digits = re.sub(r'\D', '', cpf or '')
        if len(digits) != 11 or digits == digits[0] * 11:
            return False
        for i in (9, 10):
            total = sum(int(digits[num]) * ((i + 1) - num) for num in range(0, i))
            check_digit = ((total * 10) % 11) % 10
            if check_digit != int(digits[i]):
                return False
        return True

    @api.model
    def _gz_lookup_cep(self, cep):
        """Busca cidade/estado pelo CEP na tabela l10n_br.zip.range
        (mesma tabela usada pelo checkout nativo do Odoo/l10n_br).
        Se o CEP não for encontrado (ou vier vazio/inválido), cai no
        fallback combinado com o usuário: Cocal do Sul/SC.

        Retorna dict pronto pra usar em partner.write(), incluindo os
        placeholders de rua/número/bairro (nunca mostrados ao cliente).
        """
        ZipRange = self.env['l10n_br.zip.range'].sudo()
        digits = re.sub(r'\D', '', cep or '')

        zip_range = self.env['l10n_br.zip.range']
        if len(digits) == 8:
            formatted = f"{digits[:5]}-{digits[5:]}"
            zip_range = ZipRange.search([
                ('start', '<=', formatted), ('end', '>=', formatted),
            ], limit=1)

        used_fallback = False
        if not zip_range or not zip_range.city_id:
            used_fallback = True
            formatted = f"{GZ_FALLBACK_CEP[:5]}-{GZ_FALLBACK_CEP[5:]}"
            zip_range = ZipRange.search([
                ('start', '<=', formatted), ('end', '>=', formatted),
            ], limit=1)

        if not zip_range or not zip_range.city_id:
            # Nem o fallback foi encontrado — a tabela l10n_br_zip_range
            # pode não estar carregada. Não trava a inscrição; só não
            # preenche cidade/estado (o Odoo lida com o que puder).
            _logger.warning(
                "GZ Eventos: não foi possível localizar CEP %s nem o "
                "fallback %s em l10n_br.zip.range — verifique se a "
                "tabela está populada.", cep, GZ_FALLBACK_CEP,
            )
            return dict(GZ_ADDRESS_PLACEHOLDERS)

        if used_fallback:
            _logger.info(
                "GZ Eventos: CEP '%s' não encontrado, usando fallback "
                "Cocal do Sul/SC.", cep,
            )

        city = zip_range.city_id
        vals = dict(GZ_ADDRESS_PLACEHOLDERS)
        vals.update({
            'zip': formatted,
            'city_id': city.id,
        })
        if city.state_id:
            vals['state_id'] = city.state_id.id
            if city.state_id.country_id:
                vals['country_id'] = city.state_id.country_id.id
        return vals

    @api.model
    def _gz_find_or_create_event_partner(self, name, email, phone, cpf, cep):
        """Ponto de entrada único do checkout simplificado de eventos:
        acha (por CPF, depois por e-mail) ou cria o parceiro, já com
        CPF + endereço (via lookup de CEP) preenchidos — deixando-o
        'completo' o suficiente pra não precisar passar pela tela de
        endereço do checkout.

        Busca por CPF primeiro (mais confiável que e-mail, que pode ser
        compartilhado em família); e-mail como critério secundário.
        Nunca sobrescreve um dado que o parceiro já tinha preenchido —
        só completa o que estiver vazio.
        """
        Partner = self.env['res.partner'].sudo()
        cpf_digits = re.sub(r'\D', '', cpf or '')
        email = (email or '').strip().lower() or False

        partner = Partner.browse()
        if cpf_digits:
            partner = Partner.search([('vat', '=', cpf_digits)], limit=1)
        if not partner and email:
            partner = Partner.search([('email', '=', email)], limit=1)

        is_valid_cpf = self._gz_is_valid_cpf(cpf_digits) if cpf_digits else False
        if cpf_digits and not is_valid_cpf:
            _logger.warning(
                "GZ Eventos: CPF '%s' não passou na validação de dígito "
                "verificador — seguindo a inscrição mesmo assim (não "
                "bloqueia venda por causa disso).", cpf,
            )

        address_vals = self._gz_lookup_cep(cep)

        vals = {}
        if name and (not partner or not partner.name):
            vals['name'] = name
        if phone and not (partner and partner.phone):
            vals['phone'] = phone
        if email and not (partner and partner.email):
            vals['email'] = email
        if cpf_digits and not (partner and partner.vat):
            vals['vat'] = cpf_digits
            cpf_type = self.env['l10n_latam.identification.type'].sudo().search(
                [('name', '=', 'CPF')], limit=1
            )
            if cpf_type:
                vals['l10n_latam_identification_type_id'] = cpf_type.id
        for field, value in address_vals.items():
            if not (partner and getattr(partner, field, False)):
                vals[field] = value

        if partner:
            if vals:
                partner.write(vals)
            return partner

        vals.setdefault('name', name or email or phone or 'Participante do evento')
        return Partner.create(vals)
