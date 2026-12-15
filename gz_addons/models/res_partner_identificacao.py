# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Tipo de identificação (CPF/CNPJ) coerente com o tipo de contato.

O problema
----------
O l10n_latam_base escolhe o tipo de identificação pelo PAÍS, nunca pelo
tipo de pessoa:

    search([('country_id', '=', country.id), ('is_vat', '=', True)])

No CSV do l10n_br, "cnpj" tem is_vat=True e "cpf" tem is_vat=False.
Resultado: no Brasil o Odoo sempre propõe CNPJ, inclusive para
indivíduo. Não é bug do l10n_br — é que a regra latino-americana não
prevê dois documentos concorrentes para o mesmo país, um por tipo de
pessoa, que é exatamente o caso brasileiro.

Não há onchange nenhum ligando is_company ao tipo. Este arquivo é essa
ligação.

Escopo deliberado
-----------------
Só mexemos DENTRO do par CPF↔CNPJ. Se o contato estiver com outro tipo
(passaporte, documento estrangeiro), a escolha foi consciente e não
cabe a nós desfazer. É a diferença entre completar o que faltou e
sobrescrever o que alguém decidiu.

O create também trata
---------------------
onchange só roda no formulário. Importação de planilha, API e os
controllers de evento criam parceiro sem passar por lá — e é
justamente na carga em lote que um tipo errado se multiplica.
"""
import logging
import re

from odoo import api, models

_logger = logging.getLogger(__name__)

XMLID_CPF = "l10n_br.cpf"
XMLID_CNPJ = "l10n_br.cnpj"
# Tipo genérico do l10n_latam_base, usado como default quando nada mais
# se aplica. NÃO é escolha do usuário: é o que o campo traz de fábrica.
XMLID_GENERICO = "l10n_latam_base.it_vat"


class ResPartner(models.Model):
    _inherit = "res.partner"

    # ------------------------------------------------------------------
    # Resolução dos tipos
    # ------------------------------------------------------------------
    @api.model
    def _gz_tipo_identificacao(self, is_company):
        """Devolve o registro de tipo CPF ou CNPJ, ou vazio.

        Vazio quando o l10n_br não está instalado ou os dados foram
        removidos. Nunca levanta: um cadastro tem de poder ser salvo
        mesmo com a localização incompleta.
        """
        xmlid = XMLID_CNPJ if is_company else XMLID_CPF
        tipo = self.env.ref(xmlid, raise_if_not_found=False)
        if not tipo:
            _logger.warning(
                "gz_addons: tipo de identificação %s não encontrado — o "
                "preenchimento automático de CPF/CNPJ está inativo.", xmlid)
        return tipo

    @api.model
    def _gz_par_cpf_cnpj(self):
        cpf = self.env.ref(XMLID_CPF, raise_if_not_found=False)
        cnpj = self.env.ref(XMLID_CNPJ, raise_if_not_found=False)
        return {t.id for t in (cpf, cnpj) if t}

    @api.model
    def _gz_tipos_substituiveis(self):
        """Tipos que podemos trocar sem desfazer decisão de ninguém.

        Bug encontrado pela suíte, não por leitura: a versão anterior
        considerava substituível apenas o par CPF/CNPJ, e tratava
        QUALQUER outro tipo como escolha consciente a preservar. Só que
        o campo já nasce preenchido com o tipo genérico do
        l10n_latam_base — o onchange encontrava esse valor, concluía
        "o usuário escolheu isto" e não fazia nada.

        Resultado em produção: criar um contato Indivíduo NÃO definia
        CPF. A funcionalidade principal do módulo estava inerte, e sem
        erro nenhum — só o campo teimando no valor de fábrica.

        Passaporte e documento estrangeiro continuam preservados: eles
        não estão nesta lista.
        """
        substituiveis = self._gz_par_cpf_cnpj()
        generico = self.env.ref(XMLID_GENERICO, raise_if_not_found=False)
        if generico:
            substituiveis.add(generico.id)
        return substituiveis

    # ------------------------------------------------------------------
    # Formulário
    # ------------------------------------------------------------------
    @api.onchange("company_type")
    def _gz_onchange_company_type_identificacao(self):
        """Indivíduo → CPF, Empresa → CNPJ.

        company_type e não is_company: é o campo que o rádio da tela
        escreve, e o is_company é derivado dele. Amarrar no derivado
        faria o onchange disparar tarde ou não disparar.

        E o mesmo vale para a LEITURA, que era o defeito aqui: o
        docstring dizia company_type e o código lia is_company. Como
        is_company só é escrito pelo inverse de company_type, e o
        inverse não roda em registro virtual, o onchange via False e
        propunha CPF para empresa.

        Encontrado pela suíte: test_empresa_recebe_cnpj recebia o tipo
        CPF. Na tela passaria despercebido — o Odoo acaba recalculando
        is_company antes de salvar, e o campo só ficaria errado no
        instante entre marcar "Empresa" e gravar. Instante suficiente
        para quem preenche o documento em seguida.
        """
        for parceiro in self:
            atual = parceiro.l10n_latam_identification_type_id
            if atual and atual.id not in parceiro._gz_tipos_substituiveis():
                continue  # escolha consciente de outro documento
            e_empresa = parceiro.company_type == "company"
            novo = parceiro._gz_tipo_identificacao(e_empresa)
            if novo and novo != atual:
                parceiro.l10n_latam_identification_type_id = novo

    @api.onchange("vat")
    def _gz_onchange_vat_identificacao(self):
        """O documento digitado corrige o tipo: 11 dígitos → CPF, 14 → CNPJ.

        Ajusta apenas o TIPO, nunca o rádio Indivíduo/Empresa. Virar o
        rádio automaticamente reescreveria a tela embaixo de quem só
        errou uma tecla, e a recuperação seria pior que o erro.

        Também não avisamos sobre comprimento intermediário: o CPF é
        digitado dígito a dígito e passaria por 3, 7 e 11 caracteres no
        caminho. Aviso a cada tecla é ruído, não ajuda.
        """
        for parceiro in self:
            digitos = re.sub(r"\D", "", parceiro.vat or "")
            if len(digitos) not in (11, 14):
                continue
            atual = parceiro.l10n_latam_identification_type_id
            if atual and atual.id not in parceiro._gz_tipos_substituiveis():
                continue
            novo = parceiro._gz_tipo_identificacao(len(digitos) == 14)
            if novo and novo != atual:
                parceiro.l10n_latam_identification_type_id = novo

    @api.onchange("vat", "company_type")
    def _gz_onchange_vat_aviso_cpf(self):
        """Avisa sobre CPF inválido — sem bloquear.

        Aviso e não @api.constrains por decisão já tomada neste
        código-base: o controller de eventos registra CPF inválido em
        log e segue, para não barrar uma venda por falso negativo. Um
        constraint aqui contradiria aquilo, e o cadastro é o lugar onde
        travar dói mais (recepção com paciente esperando).

        A validação em si é a _gz_is_valid_cpf que já existia em
        res_partner.py, usada só pelo checkout de evento até agora.
        """
        self.ensure_one()
        digitos = re.sub(r"\D", "", self.vat or "")
        # company_type, não is_company: mesmo motivo do onchange acima —
        # em registro virtual o is_company ainda não foi escrito pelo
        # inverse, e o aviso sairia para empresa ou deixaria de sair
        # para pessoa, conforme o momento.
        if self.company_type == "company" or len(digitos) != 11:
            return
        if self._gz_is_valid_cpf(digitos):
            return
        return {
            "warning": {
                "title": "CPF possivelmente inválido",
                "message": (
                    "O CPF informado não passou na verificação do dígito "
                    "verificador. Confira a digitação.\n\n"
                    "O cadastro pode ser salvo assim mesmo — este é um "
                    "aviso, não um bloqueio."
                ),
            }
        }

    # ------------------------------------------------------------------
    # Criação fora do formulário
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        """Aplica o tipo correto quando o create não veio da tela.

        Só age se o tipo não foi informado ou se veio o padrão do
        l10n_latam_base (que é sempre CNPJ no Brasil). Quem passa o
        tipo explicitamente manda.
        """
        substituiveis = self._gz_tipos_substituiveis()
        if substituiveis:
            for vals in vals_list:
                informado = vals.get("l10n_latam_identification_type_id")
                if informado and informado not in substituiveis:
                    continue
                is_company = vals.get("is_company")
                if is_company is None:
                    is_company = vals.get("company_type") == "company"
                correto = self._gz_tipo_identificacao(bool(is_company))
                if correto and informado != correto.id:
                    vals["l10n_latam_identification_type_id"] = correto.id
        return super().create(vals_list)
