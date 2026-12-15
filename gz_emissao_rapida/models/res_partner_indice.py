# -*- coding: utf-8 -*-
"""Índice funcional sobre os dígitos do CPF/CNPJ.

A busca do balcão compara ``regexp_replace(vat, '\\D', '', 'g')``, porque o
cadastro pode estar formatado (o l10n_br grava ``123.456.789-09``) e o
operador digita só números. Sem índice, essa expressão força varredura da
tabela inteira a cada tecla digitada numa rota pública.

O ``gz_clinica`` já cria um índice equivalente, mas **parcial** —
``WHERE is_paciente = TRUE`` —, então não serve aqui: o balcão atende
qualquer parceiro, paciente ou não. Este é o mesmo índice sem o filtro.

Em base onde os dois módulos estão instalados, os dois índices coexistem;
o parcial é menor e o planner escolhe o melhor para cada consulta.
"""
from odoo import models


class ResPartner(models.Model):
    _inherit = "res.partner"

    def init(self):
        super().init()
        self.env.cr.execute("""
            CREATE INDEX IF NOT EXISTS res_partner_gz_vat_digits_idx
            ON res_partner (regexp_replace(vat, '\\D', '', 'g'))
            WHERE vat IS NOT NULL
        """)
