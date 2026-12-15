# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Tipos de documento anexáveis a um contato.

Ex.: CPF, RG (frente/verso), Comprovante de residência, Carteirinha do
convênio, Termo de consentimento, Laudo, Receita externa, etc.

Cada tipo pode marcar se é confidencial (dado de saúde → LGPD art. 11)
e se tem prazo de validade (comprovante de residência: 90 dias).
"""
from odoo import fields, models


class GzTipoDocumento(models.Model):
    _name = "gz.tipo.documento"
    _description = "Tipo de documento anexável ao contato"
    _order = "sequence, name"

    name = fields.Char(string="Nome", required=True, translate=True)
    codigo = fields.Char(
        string="Código", size=32,
        help="Identificador curto usado em relatórios e integrações. "
             "Ex.: 'CPF', 'RG', 'COMPROV_RES'.",
    )
    sequence = fields.Integer(string="Sequência", default=10)
    active = fields.Boolean(default=True)

    confidencial = fields.Boolean(
        string="Confidencial",
        help="Marque para documentos com dado sensível (saúde, financeiro). "
             "A visibilidade acompanha o acesso ao contato: quem não pode "
             "ler o contato, não vê o anexo.",
    )
    validade_dias = fields.Integer(
        string="Validade (dias)",
        help="Prazo padrão em dias desde a emissão. Zero = sem validade. "
             "Ex.: comprovante de residência costuma valer 90 dias.",
    )
    obrigatorio = fields.Boolean(
        string="Obrigatório",
        help="Para CONTATOS, serve como lembrete: o botão Documentos "
             "destaca em vermelho quem não entregou tudo.\n\n"
             "Para FUNCIONÁRIOS, impede a ATIVAÇÃO: a ficha nasce e a "
             "pessoa vai enviando os papéis, mas ao ser efetivada a "
             "documentação tem de estar completa. Enquanto não estiver, "
             "o cadastro segue arquivado.\n\n"
             "Desmarcar remove a exigência dos DOIS momentos. Para tirar "
             "o documento do catálogo sem perder o histórico, arquive o "
             "tipo em vez de desmarcar.",
    )
    aplica_a_pessoa_fisica = fields.Boolean(
        string="Pessoa física", default=True)
    aplica_a_pessoa_juridica = fields.Boolean(
        string="Pessoa jurídica", default=True)

    # Aplicabilidade a funcionário. Os campos vivem aqui, e não no
    # módulo-ponte de RH, para que a tela de configuração de tipos seja
    # UMA só — o RH e o cadastro de contatos compartilham o catálogo.
    # Quem consome é o gz_addons; sem ele, ficam apenas
    # informativos e nada muda.
    aplica_a_funcionario = fields.Boolean(
        string="Funcionário", default=False,
        help="Documento exigido na admissão. Combine com CLT/PJ abaixo "
             "para diferenciar o que cada vínculo precisa entregar.")
    aplica_a_clt = fields.Boolean(string="CLT", default=True)
    aplica_a_pj = fields.Boolean(string="PJ", default=True)
    exige_sexo_masculino = fields.Boolean(
        string="Só para homens",
        help="Caso do certificado de reservista. A cobrança só aparece "
             "quando o gênero está informado como masculino — gênero em "
             "branco nunca gera pendência, porque dado sensível ausente "
             "não pode virar cobrança.")

    descricao = fields.Text(
        string="Instruções para quem envia",
        help="Aparece como dica no formulário de anexo. Ex.: 'Envie "
             "frente e verso do RG numa foto legível'.",
    )

    # models.Constraint: _sql_constraints foi removido no Odoo 19. O
    # padrão está em gz_clinica/models/cid10.py e em quatro outros
    # arquivos que já rodam nesta base.
    _codigo_uniq = models.Constraint(
        "unique(codigo)",
        "Já existe outro tipo de documento com esse código.",
    )
