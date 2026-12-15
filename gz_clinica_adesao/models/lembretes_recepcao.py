# -*- coding: utf-8 -*-
"""Obra 0811, item 16b (BUG-07; CD-10; PRD-11; padrão 12 do PRD): **Fez 18 sem CPF**.

O CPF por idade só é exigido NA ENTRADA (`adesao.py`, `IDADE_CPF_OBRIGATORIO`): o dependente que faz
18 anos depois fica sem CPF no contrato e no relatório à cooperativa, e nada avisa. A rotina de idade
máxima do `gz_clinica` (`vinculo_contrato.py:534-570`) é outra coisa: só roda com
`idade_max_dependente > 0` (padrão 0) e não olha o CPF.

Aqui a lista, conferida a cada leitura (todo dia) e SEM depender da idade máxima do plano: dependente
ATIVO de um convênio DA UNIDADE (ou do convênio sem unidade, que vale em todas), vivo, com 18 anos
ou mais NO DIA DA UNIDADE (`res.company._gz_hoje`,
nunca `date.today()`: às 23:30 de Brasília já é amanhã em UTC) e sem CPF de 11 dígitos. Sem
nascimento, não entra. A Gestão de Contratos mostra a etiqueta na pessoa e o "Lembrete" no Meu dia.
"""
from dateutil.relativedelta import relativedelta

from odoo import api, models

from .adesao import IDADE_CPF_OBRIGATORIO, so_digitos


def fez_18_em(nascimento):
    """O dia em que a pessoa fez (ou faz) 18 anos."""
    return nascimento + relativedelta(years=IDADE_CPF_OBRIGATORIO) if nascimento else None


def maior_sem_cpf(pessoa, hoje):
    """`pessoa` (res.partner) tem 18 anos ou mais em `hoje` e não tem CPF de 11 dígitos?"""
    nascimento = pessoa.data_nascimento
    return bool(nascimento) and fez_18_em(nascimento) <= hoje \
        and len(so_digitos(pessoa.vat)) != 11


class PacienteConvenioLembretes(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    @api.model
    def _gz_dependentes_sem_cpf_maiores(self, empresa):
        """Os vínculos de dependente ATIVOS dos convênios da unidade `empresa`, com 18 anos ou mais no
        dia da unidade e sem CPF — de quem fez 18 há menos tempo para o mais antigo."""
        hoje = empresa._gz_hoje()
        limite = hoje - relativedelta(years=IDADE_CPF_OBRIGATORIO)
        vinculos = self.sudo().search([
            ("tipo_titularidade", "=", "dependente"), ("ativo", "=", True),
            # o convênio da unidade e o sem unidade (vale em todas: o mesmo da busca da área)
            ("convenio_id.convenio_company_id", "in", [empresa.id, False]),
            # quem faleceu (confirmado ou informado) não recebe pedido de CPF
            ("paciente_id.falecido", "=", False), ("paciente_id.gz_msg_suspensa_em", "=", False),
            ("paciente_id.data_nascimento", "!=", False),
            ("paciente_id.data_nascimento", "<=", limite)])
        return vinculos.filtered(lambda v: maior_sem_cpf(v.paciente_id, hoje)).sorted(
            lambda v: (v.paciente_id.data_nascimento, v.id), reverse=True)
