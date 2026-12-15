# -*- coding: utf-8 -*-
"""Ponte entre o atendimento da clínica e a comissão da OCA.

**O buraco que isto fecha.** Os quatro módulos OCA de comissão estão
instalados desde 23/08 e **nenhuma linha de comissão nascia**. A causa
está em `account_commission_oca/models/account_move.py:119`:

    @api.depends("move_id.partner_id")
    def _compute_agent_ids(self):
        ...
        record.agent_ids = record._prepare_agents_vals_partner(
            record.move_id.partner_id, settlement_type="sale_invoice")

A OCA herda o agente do **CLIENTE** da fatura — o desenho de uma
revenda, em que quem vende ganha comissão sobre o que aquele cliente
compra. Numa clínica é o contrário: o agente é o **PROFISSIONAL que
atendeu**, e o cliente é o paciente, que não recebe comissão nenhuma.

Como o paciente nunca tem `commission_agent_ids` preenchido, o compute
devolvia vazio para toda linha, sempre, sem erro nenhum. Os módulos
"funcionavam" e não produziam nada — e quem esperasse repasse calculado
esperaria em vão, sem nada em tela indicando o motivo.

**A regra implementada aqui é a do `PLANO-COMISSAO.md`**, Fase 3:

    "A OCA herda o agente do CLIENTE. Na clínica, o agente é o médico do
     atendimento — e é isso que a ponte resolve."

`_compute_agent_ids` é o gancho OFICIAL: o método da OCA levanta
`NotImplementedError` na classe base justamente para ser sobrescrito.
Nada de código de terceiro é alterado.

**O que esta ponte NÃO decide, e por quê.** O PERCENTUAL e a forma de
apuração continuam vindo do cadastro (`commission.item` do
`sale_commission_oca_product_criteria`, que resolve por produto,
categoria e variante com precedência por especificidade). Fixar
percentual em código seria regra de negócio escondida em lugar nenhum,
e ela muda por especialidade e por convênio.

**REGRA DE NEGÓCIO A VALIDAR** com quem paga o repasse, antes de
liquidar o primeiro mês:

1. o agente é o profissional PESSOA FÍSICA ou a PJ dele? Aqui a busca
   segue o vínculo que o `gz_addons` já mantém (`_gz_sincronizar_agente`
   marca a PJ com `agent=True`), e cai na pessoa física quando não há PJ;
2. a comissão incide sobre o FATURADO ou sobre o RECEBIDO? O
   `settlement_type="sale_invoice"` da OCA é sobre o faturado. Se o
   repasse só é devido depois que o paciente paga, o tipo muda para
   `settlement_type="settlement"` e a liquidação passa a filtrar por
   pagamento;
3. procedimento sem profissional definido — venda de produto, taxa
   administrativa — não gera comissão. É o que este código faz, e é a
   escolha conservadora: melhor não gerar do que gerar para o agente
   errado.
"""
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class HrEmployee(models.Model):
    """Quem recebe o repasse deste profissional.

    **Por que um campo e não uma regra.** A primeira versão desta ponte
    escolhia sozinha: PJ quando houvesse, pessoa física como reserva.
    Isso pressupõe que a clínica tem UM arranjo — e ela tem os dois. Há
    profissional que emite nota pela PJ e há quem receba como autônomo,
    às vezes na mesma especialidade.

    Regra implícita que acerta na maioria dos casos é pior que campo
    explícito: quando erra, erra em silêncio, e o repasse sai contra o
    documento errado. Quem descobre é a contabilidade, meses depois.

    Em branco, mantém o comportamento anterior — PJ se houver, senão a
    pessoa física. Assim nenhum cadastro existente muda de
    comportamento, e quem precisar do outro arranjo declara.
    """

    _inherit = "hr.employee"

    gz_agente_repasse_id = fields.Many2one(
        "res.partner", string="Recebe o repasse como",
        domain="[('agent', '=', True)]",
        help="Contra quem a nota de comissão é emitida: a PJ do "
             "profissional ou ele como pessoa física.\n\n"
             "Os dois arranjos existem na clínica, e adivinhar pelo "
             "cadastro erraria em silêncio — o repasse sairia contra o "
             "documento errado e ninguém veria até a contabilidade "
             "conferir.\n\n"
             "Em branco: usa a PJ se houver, senão a pessoa física.", groups="hr.group_hr_user")


class AccountMove(models.Model):
    """O inverso do `fatura_id` da consulta.

    O vínculo já existia, mas só numa direção: `gz.clinica.consulta`
    aponta para `account.move` e a fatura não sabia de nada. Sem o
    inverso, o `@api.depends` do compute abaixo não teria caminho para
    percorrer — o Odoo não tem como descobrir quais linhas recalcular
    quando a consulta é ligada à fatura, e o agente ficaria vazio até
    alguém reabrir o documento.

    Declarado aqui e não no `gz_clinica` porque é a comissão que precisa
    dele: o módulo da clínica não depende de comissão, e a separação
    entre financeiro e clínica vale a pena preservar.
    """

    _inherit = "account.move"

    gz_consulta_ids = fields.One2many(
        "gz.clinica.consulta", "fatura_id",
        string="Atendimentos faturados", readonly=True)


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    @api.depends("move_id.partner_id", "move_id.gz_consulta_ids")
    def _compute_agent_ids(self):
        """O agente é o profissional do atendimento, não o cliente.

        Sobrescreve o compute da OCA em vez de estendê-lo com `super()`:
        a lógica não é acumulativa. Herdar o agente do paciente E o do
        profissional criaria duas linhas de comissão para o mesmo
        atendimento, e a segunda seria sempre vazia — ruído que esconde
        a que importa.

        Linha SEM consulta de origem cai no comportamento da OCA. Isso
        preserva o caso de venda comum: se um dia a clínica vender
        produto com representante, a regra padrão volta a valer sem
        precisar de exceção aqui.
        """
        # Separa as linhas ANTES de decidir: as que vêm de atendimento
        # seguem por aqui, as demais voltam para a OCA em UMA chamada.
        # Chamar `super()` por registro faria o compute da OCA rodar N
        # vezes — e ele já percorre `self` internamente.
        com_consulta = self.filtered(
            lambda linha: linha._gz_consulta_da_linha())
        sem_consulta = self - com_consulta

        if sem_consulta:
            super(AccountMoveLine, sem_consulta)._compute_agent_ids()

        for linha in com_consulta:
            linha.agent_ids = False
            consulta = linha._gz_consulta_da_linha()
            agente = linha._gz_agente_do_profissional(
                consulta.profissional_id)
            if not agente:
                # Sem agente configurado a linha fica sem comissão, e o
                # log diz de quem — é a pergunta que alguém vai fazer
                # quando o repasse do mês vier faltando um profissional.
                _logger.info(
                    "GZ comissão: %s não está configurado como agente; a "
                    "linha %s fica sem comissão.",
                    consulta.profissional_id.display_name or "(sem "
                    "profissional)", linha.id)
                continue
            if linha.commission_free or not linha.product_id:
                continue
            linha.agent_ids = linha._prepare_agents_vals_partner(
                agente, settlement_type="sale_invoice")

    # ------------------------------------------------------------------
    def _gz_consulta_da_linha(self):
        """A consulta que originou esta linha, ou vazio.

        **O vínculo existe na direção INVERSA.** Não há campo de consulta
        em `account.move`: quem aponta é a consulta, por
        `gz.clinica.consulta.fatura_id` — conferido no modelo antes de
        escrever, porque supor o nome do campo é o erro que mais custa
        aqui.

        Por isso o inverso `gz_consulta_ids` foi declarado abaixo: sem
        ele, o `@api.depends` não teria caminho para percorrer, e o
        agente ficaria desatualizado até alguém reabrir a fatura.

        Uma fatura pode agrupar vários atendimentos. Quando agrupa, esta
        ponte NÃO decide de quem é a comissão — devolve vazio e deixa a
        regra da OCA valer, porque dividir um repasse entre profissionais
        é decisão de negócio, não de código.
        """
        self.ensure_one()
        consultas = self.move_id.gz_consulta_ids
        if len(consultas) == 1:
            return consultas
        if len(consultas) > 1:
            _logger.info(
                "GZ comissão: a fatura %s agrupa %s atendimentos — a "
                "comissão por profissional não se aplica sem uma regra "
                "de rateio definida.", self.move_id.name, len(consultas))
        return self.env["gz.clinica.consulta"].browse()

    def _gz_agente_do_profissional(self, profissional):
        """O parceiro-agente do profissional: a PJ dele, ou ele mesmo.

        O `gz_addons._gz_sincronizar_agente` já marca a PJ do empregado
        com `agent=True` — este método apenas SEGUE esse vínculo em vez
        de recriá-lo. Duas fontes para o mesmo dado divergiriam no dia
        em que uma mudasse.

        Devolve `res.partner` vazio quando não há agente configurado. Não
        cria nada: marcar alguém como agente é decisão de quem
        administra o repasse, e fazê-lo em silêncio dentro de um compute
        criaria cadastro que ninguém pediu.
        """
        self.ensure_one()
        if not profissional:
            return self.env["res.partner"].browse()

        # O CAMPO manda. Quem preencheu decidiu sobre aquele
        # profissional, e a regra automática não pode sobrepor uma
        # decisão explícita — nem quando ela parece errada, porque o
        # arranjo do repasse é contratual e não se deduz do cadastro.
        # sudo (26/09/2026): o agente é campo exclusivo do RH, e a venda
        # pode ser confirmada pela recepção.
        escolhido = profissional.sudo().gz_agente_repasse_id \
            if "gz_agente_repasse_id" in profissional._fields else False
        if escolhido:
            if not escolhido.agent:
                _logger.warning(
                    "GZ comissão: %s aponta o repasse para %s, que NÃO "
                    "está marcado como agente. A linha fica sem "
                    "comissão em vez de sair para o parceiro errado.",
                    profissional.display_name, escolhido.display_name)
                return self.env["res.partner"].browse()
            return escolhido

        # `work_contact_id` é o campo padrão do Odoo 19 para o contato do
        # empregado — conferido contra o `gz_sign_ligacoes`, que já o usa
        # nesta base.
        candidatos = self.env["res.partner"].browse()
        contato = profissional.work_contact_id \
            if "work_contact_id" in profissional._fields else False
        if contato:
            candidatos |= contato
            # A PJ é filha do contato quando existe: é assim que o
            # `_gz_sincronizar_agente` a encontra.
            candidatos |= contato.child_ids.filtered(
                lambda p: p.is_company)

        agentes = candidatos.filtered(
            lambda p: "agent" in p._fields and p.agent)
        if not agentes:
            return self.env["res.partner"].browse()
        # RESERVA, quando ninguém declarou: PJ primeiro. É o arranjo
        # mais comum aqui, mas continua sendo palpite — por isso o
        # campo acima existe, e por isso este caminho registra no log
        # quando há ambiguidade real (as duas marcadas como agente).
        pj = agentes.filtered(lambda p: p.is_company)
        if pj and len(agentes) > len(pj):
            _logger.info(
                "GZ comissão: %s tem PJ e pessoa física marcadas como "
                "agente e nenhuma declarada em 'Recebe o repasse como'. "
                "Usando a PJ — preencha o campo se o arranjo for outro.",
                profissional.display_name)
        return (pj or agentes)[:1]
