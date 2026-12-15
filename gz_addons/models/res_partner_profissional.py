# -*- coding: utf-8 -*-
"""De quem é este CNPJ.

**O problema.** A comissão vai para a PJ do médico, e a maioria usa o
próprio nome na empresa — "Renner Serviços Médicos" é reconhecível.

Mas alguns não. "Vitalis Participações Ltda" não diz nada a quem está
conferindo o fechamento do mês, e a pessoa precisa abrir o cadastro
para descobrir de quem é.

**A solução.** Um campo com os profissionais vinculados, exibido nas
telas de faturamento e comissão.

Por que não mexer no `display_name`
-----------------------------------

A tentação é acrescentar o nome do médico ao rótulo do contato, e ele
apareceria em toda seleção automaticamente.

Não fiz, por duas razões:

1. `display_name` de `res.partner` é calculado milhares de vezes por
   página — em toda lista, todo Many2one, todo relatório. Acrescentar
   uma consulta ali é risco de N+1 no lugar mais quente do sistema.

2. Mudaria o nome do contato em TODO lugar — na nota fiscal, no
   endereço de entrega, no e-mail. O CNPJ da empresa é o nome legal
   dela, e um sufixo informativo não pertence ao documento.

O campo separado aparece onde é útil e some onde não é.
"""
from odoo import api, fields, models


class ResPartnerProfissional(models.Model):
    _inherit = "res.partner"

    # Os funcionários CRUS ficam só para o RH (FJ1, 20/10/2026): o inverso
    # (`hr.employee.gz_pj_partner_id`) já é `groups="hr.group_hr_user"`, e
    # quem não é do RH não lê `hr.employee` — o one2many estourava "Failed
    # to read field res.partner.gz_profissional_ids" em quem o tocasse.
    gz_profissional_ids = fields.One2many(
        "hr.employee", "gz_pj_partner_id",
        string="Profissionais desta PJ",
        groups="hr.group_hr_user",
        help="Quem presta serviço através desta empresa.")

    # `compute_sudo=True` (FJ1, 20/10/2026 — F2-M1/OBS-i1-1): o campo está na
    # ficha de TODO contato (`base.view_partner_form`), e sem ele o compute
    # lia `hr.employee` como o usuário — a ficha não abria para ninguém sem
    # "Funcionários: Oficial" (recepção, médico, dentista, administrador da
    # clínica...). Só o TEXTO (o nome de quem presta serviço pela PJ, que não
    # é segredo e já aparece nas telas de comissão) passa; o modelo de RH
    # continua fechado.
    gz_profissionais_nomes = fields.Char(
        "Profissional", compute="_compute_gz_profissionais_nomes",
        compute_sudo=True,
        help="Aparece nas telas de comissão para dizer de quem é o "
             "CNPJ — a maioria dos médicos usa o próprio nome na PJ, "
             "mas nem todos.")

    @api.depends("gz_profissional_ids.name")
    def _compute_gz_profissionais_nomes(self):
        """Nomes dos profissionais, ou vazio.

        `One2many` sobre campo indexado: o ORM resolve com uma consulta
        para o conjunto, não uma por parceiro.

        **Vazio quando não há**, em vez de "—" ou "Nenhum": o campo é
        informativo, e texto de preenchimento numa coluna cria ruído em
        listas onde a maioria dos contatos não é PJ de médico.
        """
        for parceiro in self:
            nomes = parceiro.gz_profissional_ids.filtered("name").mapped(
                "name")
            parceiro.gz_profissionais_nomes = " · ".join(nomes) or False
