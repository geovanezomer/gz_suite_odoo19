# -*- coding: utf-8 -*-
"""Contrato para quem tem falecimento informado ou confirmado: recusado no núcleo (BUG-06/C12, P3).

**O defeito.** O vínculo aceitava tudo: `create` direto, a aprovação de um pedido (o vínculo
aguardando vira ativo por `write`), a reinclusão e a troca da pessoa de um vínculo ligado. Mensalidade,
régua de cobrança e carteirinha para quem morreu — e a família recebe a cobrança. Porte do desenho
do Odoo 20 (`vinculo_falecimento.py`, 20.0.7.3.0 e 20.0.7.5.0).

**A regra (um ponto só, por onde todo vínculo passa).** Um vínculo não LIGA (nasce ativo ou
aguardando a aprovação, é ativado, volta a aguardar, ou passa a apontar outra pessoa estando
ligado) para uma pessoa com falecimento informado OU confirmado. O vínculo que já existia continua
como está (o falecimento não o desliga sozinho: é a régua do gestor); o que nasce para histórico
nasce desligado (`ativo=False`, sem aguardar). Válvula só com a marca do servidor
`gz_vinculo_falecido=MARCA` (migração de dados antigos): `gz_marca`, nunca `True` vindo do cliente.

A INCLUSÃO de dependente no contrato de quem tem falecimento (o titular é o dono do contrato; quem
liga é o dependente, e a trava acima não o pega) é recusada por `_gz_recusar_inclusao_se_titular_falecido`:
o balcão ("Editar contrato"), o efeito do termo de inclusão e o Aprovar do pedido a chamam.
"""
from odoo import api, models
from odoo.exceptions import UserError

from .gz_marcas import gz_marca

#: a marca do servidor que deixa ligar mesmo assim (migração)
MARCA_VINCULO_FALECIDO = "gz_vinculo_falecido"


def _tem_falecimento(pessoa):
    """Falecimento informado (ainda a confirmar, ou com as mensagens já devolvidas pela rotina: a
    data informada fica até o gestor decidir) ou confirmado."""
    pessoa = pessoa.sudo()
    return bool(pessoa.falecido or pessoa.data_falecimento or pessoa.gz_falecimento_informado)


def _estado_texto(env, pessoa):
    pessoa = pessoa.sudo()
    return env._("confirmado") if (pessoa.falecido or pessoa.data_falecimento) \
        else env._("informado")


class GzClinicaVinculoFalecimento(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    @api.model
    def _gz_tem_falecimento(self, pessoa):
        return _tem_falecimento(pessoa)

    @api.model
    def _gz_frase_falecido(self, pessoa):
        """A frase da recusa de LIGAR o vínculo da própria pessoa."""
        return self.env._(
            "%(n)s tem falecimento %(e)s: não entra em contrato (nem como titular, nem como "
            "dependente). Se for engano, o gestor usa \"Não é falecimento\" no cadastro.",
            n=pessoa.sudo().name or "", e=_estado_texto(self.env, pessoa))

    @api.model
    def _gz_frase_titular_falecido(self, titular):
        """A frase de quando o DONO do contrato tem falecimento: a família não ganha dependente;
        o caminho é "Transferir titularidade" (o gestor)."""
        return self.env._(
            "O titular %(n)s tem falecimento %(e)s: a família não ganha dependente no contrato de "
            "quem faleceu. O gestor passa a família a outro titular com \"Transferir titularidade\" "
            "no contrato e a inclusão é feita no contrato novo; se o falecimento for engano, o "
            "gestor usa \"Não é falecimento\" no cadastro.",
            n=titular.sudo().name or "", e=_estado_texto(self.env, titular))

    @api.model
    def _gz_recusar_inclusao_se_titular_falecido(self, titular):
        """Nenhuma INCLUSÃO (nem troca) de dependente no contrato de quem tem falecimento informado
        ou confirmado — na prévia e na gravação do "Editar contrato", no efeito do termo de
        inclusão e no Aprovar do pedido. Exclusão e cancelamento continuam livres. A marca do
        servidor (migração) passa."""
        if titular and not gz_marca(self.env, MARCA_VINCULO_FALECIDO) and _tem_falecimento(titular):
            raise UserError(self._gz_frase_titular_falecido(titular))

    @api.model
    def _gz_recusar_se_falecido(self, pessoa):
        if pessoa and not gz_marca(self.env, MARCA_VINCULO_FALECIDO) and _tem_falecimento(pessoa):
            raise UserError(self._gz_frase_falecido(pessoa))

    @api.model_create_multi
    def create(self, vals_list):
        if not gz_marca(self.env, MARCA_VINCULO_FALECIDO):
            Partner = self.env["res.partner"]
            padrao = None
            for vals in vals_list:
                if "ativo" in vals:
                    ativo = vals["ativo"]
                else:
                    if padrao is None:
                        padrao = self.default_get(["ativo"]).get("ativo", True)
                    ativo = padrao
                if ativo or vals.get("aguardando_aprovacao"):
                    self._gz_recusar_se_falecido(Partner.browse(vals.get("paciente_id") or []))
        return super().create(vals_list)

    def write(self, vals):
        if {"paciente_id", "ativo", "aguardando_aprovacao"} & set(vals) \
                and not gz_marca(self.env, MARCA_VINCULO_FALECIDO):
            Partner = self.env["res.partner"]
            for vinculo in self.sudo():
                liga = (vals.get("ativo") and not vinculo.ativo) or (
                    vals.get("aguardando_aprovacao") and not vinculo.aguardando_aprovacao)
                pessoa = vinculo.paciente_id
                if "paciente_id" in vals and (vals["paciente_id"] or False) != pessoa.id:
                    pessoa = Partner.browse(vals["paciente_id"] or [])
                    ligado = vals.get("ativo", vinculo.ativo) or vals.get(
                        "aguardando_aprovacao", vinculo.aguardando_aprovacao)
                    liga = liga or bool(ligado)
                if liga:
                    self._gz_recusar_se_falecido(pessoa)
        return super().write(vals)

