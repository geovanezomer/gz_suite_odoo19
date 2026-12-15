# -*- coding: utf-8 -*-
"""Telefone e e-mail vêm da FILIAL que atende o convênio.

**Decisão de 30/08/2026:**

> "Cada clínica tem o seu cadastro, é uma empresa separada dentro do
> Odoo. Os dados de e-mail e telefone vêm do cadastro da clínica. Mas
> as configurações podem ser globais, não há problema nisso. Só o
> telefone e e-mail de suporte puxar de cada filial selecionada no
> convênio."

**Isso corrige um bug de produto**, e é mais elegante do que a
alternativa que eu ia propor. Os cinco parâmetros do portal viviam em
`ir.config_parameter`, que é **global** — um valor para todo o banco.

São cinco unidades em cidades diferentes. O associado de Içara via o
telefone da unidade de Forquilhinha, e ligava para lá.

**Nenhum campo novo foi criado.** O convênio já aponta a filial
(`convenio_company_id`, "Filial que Atende"), e a empresa já tem
telefone e e-mail no `res.partner`. Era só ligar os dois.

As demais chaves — `url_avaliacao` e `horario_atendimento` — continuam
globais, porque a decisão diz que podem ser.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model
    def _gz_contatos_da_unidade(self, parceiro):
        """Telefone, WhatsApp e e-mail da filial que atende o associado.

        Cascata em três degraus, e cada um existe por uma razão:

        1. **a filial do convênio** — o caso normal e o que a decisão
           pede;
        2. **a empresa do usuário** — para quem não tem convênio, ou
           cujo convênio vale em todas as unidades (`convenio_company_id`
           vazio é permitido no modelo);
        3. **o parâmetro global** — o que já existia, agora como reserva.

        Sem o terceiro degrau, uma instalação que ainda não preencheu o
        contato das empresas perderia o telefone que já funcionava. A
        migração acontece por preenchimento, não por decreto.
        """
        icp = self.env["ir.config_parameter"].sudo()
        empresa = None

        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().search([
            ("paciente_id", "=", parceiro.id),
            ("ativo", "=", True),
        ], limit=1)
        if vinculo and vinculo.convenio_id.convenio_company_id:
            empresa = vinculo.convenio_id.convenio_company_id
        if not empresa:
            empresa = self.env.company

        # `partner_id` da empresa: é lá que telefone e e-mail moram no
        # Odoo. `res.company` os expõe por `related`, mas ler do
        # parceiro deixa explícito de onde vêm.
        #
        # **`sudo()` obrigatório.** O usuário portal não tem permissão
        # de ler o `res.partner` da empresa — a record rule nativa
        # barra, e a página inteira responde 403.
        #
        # Descoberto ao rodar a suíte em 30/08/2026: as doze rotas do
        # portal falhavam. Não aparecia em uso porque quem testa
        # manualmente está logado como usuário interno.
        contato = empresa.sudo().partner_id
        return {
            "empresa_atende": empresa,
            "telefone_recepcao": (
                contato.phone
                or icp.get_param("gz_portal.telefone_recepcao", "")),
            # **Sem `mobile`.** O campo não existe no `res.partner` do
            # Odoo 19, e a guarda `in contato._fields` deixava um
            # caminho que nunca executa — pior que remover, porque
            # sugere que o campo pode existir e alguém tentaria usá-lo.
            #
            # O WhatsApp da unidade é o mesmo telefone. Se um dia
            # precisarem ser diferentes, o lugar é um campo próprio na
            # empresa, não um do Odoo que foi descontinuado.
            "whatsapp_recepcao": (
                contato.phone
                or icp.get_param("gz_portal.whatsapp_recepcao", "")),
            "suporte_email": (
                contato.email
                or icp.get_param("gz_portal.suporte_email", "")),
        }

    @api.model
    def gz_portal_contexto(self, caminho=None):
        """Sobrepõe os contatos pelos da filial.

        Assinatura `(self, caminho=None)` — conferida em
        `res_users.py` antes de sobrescrever. Eu havia escrito
        `parceiro=None`, e o `super()` com argumento nomeado errado
        levantaria `TypeError` em toda página do portal.

        `super()` primeiro e sobrescrita depois: o contexto original
        continua montando tudo, e só os campos que a decisão mudou são
        trocados. Reescrever o método inteiro faria qualquer acréscimo
        futuro precisar ser copiado aqui.
        """
        contexto = super().gz_portal_contexto(caminho=caminho)
        alvo = contexto.get("parceiro")
        if not alvo:
            return contexto
        contatos = self._gz_contatos_da_unidade(alvo)
        contexto.update({
            "telefone_recepcao": contatos["telefone_recepcao"],
            "whatsapp_recepcao": contatos["whatsapp_recepcao"],
            "empresa_atende": contatos["empresa_atende"],
        })
        return contexto
