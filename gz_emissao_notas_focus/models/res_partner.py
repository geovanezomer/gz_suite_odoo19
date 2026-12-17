# -*- coding: utf-8 -*-
"""NIF do parceiro estrangeiro.

**Por que este arquivo existe.** O `_gz_bloco_exterior` lia
``getattr(partner, "l10n_br_nif", "")`` — e o campo **não existia**.
Consultei o banco: zero linhas em `ir_model_fields`.

O `getattr` devolvia string vazia para sempre, e o bloco caía sempre no
ramo do motivo de ausência. Numa nota para tomador estrangeiro **com**
NIF, o Odoo declararia que o número não foi informado, tendo o número no
cadastro.

Defeito silencioso do tipo mais comum aqui: nenhum erro, resultado
plausível, e o documento fiscal afirmando algo falso.

A lição prática, repetida seis vezes nesta sessão: `getattr` com default
protege contra campo que **pode** não existir em outra base. Não
substitui verificar se ele existe nesta.

## NIF, na prática

Número de Identificação Fiscal atribuído por administração tributária
estrangeira — o equivalente ao CNPJ lá fora. Formato varia por país, e
por isso é `Char` livre em vez de campo com máscara: validar o que não
se conhece produz recusa indevida.

Só entra na DPS quando o tomador é de fora do Brasil. Para cadastro
nacional, o campo fica invisível — ver a view.
"""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ResPartnerNif(models.Model):
    _inherit = "res.partner"

    # Bairro é obrigatório no schema da NFS-e Nacional. O Odoo não tem
    # o campo e o l10n_br não está instalado aqui (confirmado no banco:
    # l10n_br_district não existe). Antes deste campo, o payload caía
    # SEMPRE no fallback cidade/"Centro" — 100% das notas saíam com o
    # bairro errado. Sem getattr: quem lê é este módulo, o campo é dele.
    gz_bairro = fields.Char(
        string="Bairro", size=60,
        help="Vai no endereço do tomador na NFS-e. Se vazio, a nota "
             "leva a cidade como bairro — aceito pela prefeitura, mas "
             "é dado errado. Preencha.")

    l10n_br_nif = fields.Char(
        string="NIF (tomador estrangeiro)",
        size=40,
        help="Número de Identificação Fiscal do exterior. Informado na "
             "NFS-e quando o tomador não é brasileiro. Em branco, a "
             "nota leva o motivo da ausência configurado na empresa.",
    )

    # Reforma 2027 (RT27 E10, §11/§13 do plano): a CBS/IBS sai EMBUTIDA no valor do contrato até
    # o cliente assinar o aditivo "por fora". Por empresa (o mesmo cliente é da ICA e da GPR).
    # Não marcado = embutida: o padrão vale para todo cliente sem precisar de dado gravado.
    gz_rt_cbs_por_fora = fields.Boolean(
        string="CBS/IBS por fora (aditivo assinado)", company_dependent=True,
        help="Enquanto o aditivo de CBS/IBS por fora não for assinado com este cliente, deixe "
             "DESMARCADO: a nota sai com CBS/IBS embutidos no valor do contrato, que nunca é "
             "ultrapassado. Marcado: CBS/IBS somam por cima do valor do serviço. Vale para a "
             "empresa ativa.")
    gz_rt_empresa_regular = fields.Boolean(compute="_compute_gz_rt_empresa_regular")

    @api.depends_context("company")
    def _compute_gz_rt_empresa_regular(self):
        regular = self.env.company.gz_rt_regime_ibscbs == "regular"
        for parceiro in self:
            parceiro.gz_rt_empresa_regular = regular

    @api.constrains("l10n_br_nif", "country_id")
    def _check_nif_estrangeiro(self):
        """NIF em cadastro brasileiro é quase sempre engano.

        Avisa em vez de aceitar em silêncio: o campo não seria enviado
        (o bloco de exterior só monta para tomador de fora), e quem
        preencheu ficaria esperando que fosse.
        """
        for parceiro in self:
            if not parceiro.l10n_br_nif:
                continue
            pais = parceiro.country_id
            if pais and pais.code == "BR":
                raise ValidationError(_(
                    "O parceiro %(nome)s está cadastrado no Brasil e tem "
                    "NIF preenchido.\n\nO NIF é o identificador fiscal "
                    "do exterior — para tomador brasileiro use CNPJ ou "
                    "CPF. Este campo NÃO seria enviado na nota, e deixá-lo "
                    "preenchido faria parecer que sim."
                ) % {"nome": parceiro.display_name})
