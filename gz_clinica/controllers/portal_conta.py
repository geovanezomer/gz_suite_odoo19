# -*- coding: utf-8 -*-
"""A conta padrão do portal do Odoo 19 para o associado (Q11 e SEG-1, obra 0811).

O Odoo publica `/my/account` (o formulário "Detalhes do contato") e `/my/address/submit`, que
grava em `sudo` nome, e-mail, telefone, CPF e endereço do próprio contato
(`portal/controllers/portal.py`, `_create_or_update_address`; a lista é
`res.partner._get_frontend_writable_fields`). A trava do Odoo para nome e e-mail vale só para
usuário INTERNO (`_validate_address_values`): o associado trocava ali o próprio e-mail, e o
"Esqueci a senha" passava a ir para o e-mail novo.

Para quem tem campos travados (`res.partner._gz_portal_campos_travados`: celular e e-mail de todo
paciente e de quem é titular; nome e CPF de todo paciente):

* o formulário mostra esses campos só para leitura, com o texto do PRD §5 A6
  (`views/portal_templates.xml`, `gz_clinica.portal_conta_campos_travados`);
* o servidor recusa qualquer valor diferente do cadastro (`invalid_fields` + a frase) e nunca grava
  celular, e-mail nem CPF dessas pessoas — nem o mesmo valor noutro formato;
* celular e e-mail deixam de ser obrigatórios no formulário de quem não pode mudá-los: o titular
  sem e-mail no cadastro continua conseguindo salvar o endereço.

A trava do `res.partner.write` (N1a) é a rede para quem é titular; a RPC `res.users.write` do
próprio usuário fica em `models/portal_autonomia.py` (`ResUsersPortalAutonomia`).
"""
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal

#: os campos travados que o portal tira do que grava (o nome fica: o núcleo lê
#: `address_values['name']` depois da validação e o tira sozinho quando é o mesmo)
NAO_GRAVA = frozenset({"phone", "email", "vat"})
#: os travados que o formulário deixa de exigir (quem não pode mudá-los não tem como preenchê-los)
NAO_EXIGE = frozenset({"phone", "email"})


class GzClinicaPortalConta(CustomerPortal):

    @staticmethod
    def _gz_travados(partner_sudo):
        """Os campos travados do contato do formulário (vazio: endereço novo ou contato comum)."""
        return partner_sudo._gz_portal_campos_travados() if partner_sudo else frozenset()

    @staticmethod
    def _gz_travados_da_sessao():
        usuario = request.env.user
        if usuario._is_public():
            return frozenset()
        return usuario.partner_id._gz_portal_campos_travados()

    def _get_mandatory_billing_address_fields(self, country_sudo):
        return super()._get_mandatory_billing_address_fields(country_sudo) \
            - (self._gz_travados_da_sessao() & NAO_EXIGE)

    def _get_mandatory_delivery_address_fields(self, country_sudo):
        return super()._get_mandatory_delivery_address_fields(country_sudo) \
            - (self._gz_travados_da_sessao() & NAO_EXIGE)

    def _prepare_address_form_values(self, partner_sudo, *args, **kwargs):
        valores = super()._prepare_address_form_values(partner_sudo, *args, **kwargs)
        travados = self._gz_travados(partner_sudo)
        valores["gz_travados"] = travados
        if travados:
            valores["gz_texto_contato"] = partner_sudo._gz_portal_texto_contato()
            valores["gz_texto_identidade"] = partner_sudo._gz_portal_texto_identidade()
        return valores

    def _validate_address_values(self, address_values, partner_sudo, address_type,
                                 use_delivery_as_billing, required_fields, **kwargs):
        travados = self._gz_travados(partner_sudo)
        mudou = {campo for campo in travados & set(address_values)
                 if partner_sudo._gz_portal_mudou(campo, address_values[campo])}
        # Antes da validação do núcleo: ele conferiria o formato do e-mail e o CPF do CADASTRO
        # (que a pessoa não pode corrigir por aqui) e o `write` os regravaria.
        for campo in travados & NAO_GRAVA:
            address_values.pop(campo, None)
        # o nome travado e "igual" (só espaço de diferença) volta a ser EXATAMENTE o do cadastro: o
        # núcleo compara só com `strip()` e gravaria "Ana Maria" sobre "Ana  Maria". Não dá para
        # tirar a chave: o núcleo lê `address_values['name']` depois da validação.
        if "name" in travados and "name" in address_values and "name" not in mudou:
            address_values["name"] = partner_sudo.name
        # O formulário sempre manda `required_fields=name,email` (`portal.address_form_fields`):
        # quem não pode mudar o e-mail não tem como preenchê-lo.
        if travados & NAO_EXIGE:
            required_fields = ",".join(
                campo for campo in (required_fields or "").split(",")
                if campo and campo not in travados)
        invalid_fields, missing_fields, error_messages = super()._validate_address_values(
            address_values, partner_sudo, address_type, use_delivery_as_billing,
            required_fields, **kwargs)
        if mudou:
            invalid_fields |= mudou
            error_messages.append(partner_sudo._gz_portal_texto_travado(mudou))
        return invalid_fields, missing_fields, error_messages
