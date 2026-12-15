# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Preenche cidade/UF pelo CEP no formulário do contato.

Reaproveita a tabela l10n_br.zip.range, que já vem populada com a
localização brasileira — sem API externa, sem chave, sem latência de
rede e sem mais um serviço para cair.

Por que NÃO usamos o _gz_lookup_cep que já existe
-------------------------------------------------
Aquele método tem fallback: CEP não encontrado vira Cocal do Sul/SC.
É a decisão certa no checkout de eventos, onde o objetivo é não travar
a venda por endereço — o cliente não vê o campo e ninguém depende
daquele dado.

No cadastro é o contrário. Preencher a cidade errada em silêncio é pior
que não preencher: o operador vê um campo cheio, assume que está certo
e segue. O erro só aparece quando alguma correspondência volta.

Daí a variante estrita abaixo: achou, preenche; não achou, deixa em
branco e avisa. Duas políticas diferentes para dois contextos
diferentes, cada uma explícita no seu lugar.
"""
import logging
import re

from odoo import api, models

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.model
    def _gz_lookup_cep_estrito(self, cep):
        """Localiza cidade/UF pelo CEP. Devolve {} se não encontrar.

        Sem fallback e sem placeholders de rua/bairro: aqui só sai o que
        a tabela realmente afirma sobre aquele CEP.
        """
        digitos = re.sub(r"\D", "", cep or "")
        if len(digitos) != 8:
            return {}

        formatado = f"{digitos[:5]}-{digitos[5:]}"
        faixa = self.env["l10n_br.zip.range"].sudo().search([
            ("start", "<=", formatado), ("end", ">=", formatado),
        ], limit=1)
        if not faixa or not faixa.city_id:
            return {}

        cidade = faixa.city_id
        vals = {"zip": formatado, "city_id": cidade.id}
        if cidade.state_id:
            vals["state_id"] = cidade.state_id.id
            if cidade.state_id.country_id:
                vals["country_id"] = cidade.state_id.country_id.id
        return vals

    @api.onchange("zip")
    def _gz_onchange_zip_endereco(self):
        """Completa cidade/UF/país a partir do CEP.

        Só escreve em campo vazio. Um contato já cadastrado pode ter
        cidade ajustada à mão — distrito, nome antigo, endereço de
        correspondência — e o CEP não sabe mais que quem editou.

        Exceção: o próprio zip é reescrito no formato 00000-000, porque
        aí a fonte da verdade é a digitação e o que muda é só a forma.
        """
        self.ensure_one()
        if not self.zip:
            return

        vals = self._gz_lookup_cep_estrito(self.zip)
        if not vals:
            _logger.debug(
                "gz_addons: CEP '%s' não localizado em l10n_br.zip.range.",
                self.zip)
            return

        self.zip = vals.pop("zip")
        for campo, valor in vals.items():
            if not self[campo]:
                self[campo] = valor
