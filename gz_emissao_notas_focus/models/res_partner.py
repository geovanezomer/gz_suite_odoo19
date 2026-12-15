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
