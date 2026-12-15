# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Convênio validado no agendamento — e preenchido sozinho (T4, 12/10/2026).

O problema
----------
A consulta tem ``convenio_id`` apontando para o CONVÊNIO
(``res.partner``). O paciente tem ``gz.clinica.paciente.convenio``, com
carteirinha, titularidade e ``data_validade``.

Os dois nunca conversaram. Na prática:

* dava para agendar com um convênio que o paciente não tem
* dava para agendar com carteirinha vencida ou marcada como inativa
* o número da carteirinha usado no atendimento não ficava registrado
* o convênio só se preenchia por ONCHANGE de tela: portal, app,
  extensão e assistente criavam a consulta do associado como particular

A carteirinha registrada é o que decide o preço: sem a carteirinha certa,
o desconto do convênio não é aplicado — e ninguém consegue dizer depois
qual foi apresentada.

O desenho
---------
``gz_carteirinha_id`` aponta para a carteirinha específica, e o
``convenio_id`` deriva dela. Os dois são calculados e gravados a partir
do PACIENTE e da DATA LOCAL da consulta (``_gz_data_local``), no modelo —
qualquer canal recebe o mesmo preenchimento:

* a carteirinha do próprio paciente, quando informada, define o convênio;
* sem ela, o paciente com exatamente UMA carteirinha válida na data a
  recebe; com duas ou mais, ninguém escolhe sozinho (é de quem atende);
* ``convenio_id: False`` explícito nos valores é particular por escolha;
* continuam editáveis (``readonly=False``): o convênio que a clínica
  atende sem cadastro prévio do paciente segue preenchível à mão.

Aviso, não bloqueio
-------------------
Carteirinha vencida NÃO impede o agendamento. Três razões concretas:

1. Renovação atrasada é rotina — o paciente traz a carteirinha nova no
   dia, e recusar o agendamento por isso é perder consulta que ia
   acontecer.
2. A validade cadastrada pode estar desatualizada no sistema, não na
   vida real.
3. A recepção precisa poder agendar e resolver depois.

O que o sistema faz é AVISAR na hora do agendamento e marcar a consulta
como pendente de conferência — que é a lista que a recepção usa antes de
faturar. Bloquear empurraria a recepção a agendar como particular e
corrigir depois, e aí o dado se perde de vez.
"""
import logging

from odoo import _, api, fields, models

from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade

_logger = logging.getLogger(__name__)


class PacienteConvenio(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    gz_vencida = fields.Boolean(
        string="Vencida", compute="_compute_gz_vencida", store=True,
        help="Calculado da data de validade. Armazenado para poder "
             "filtrar e ordenar — a recepção precisa ver a lista de "
             "carteirinhas a renovar.")
    gz_situacao = fields.Selection(
        [("ok", "Válida"), ("vencida", "Vencida"),
         ("inativa", "Inativa"), ("sem_validade", "Sem validade")],
        string="Situação", compute="_compute_gz_vencida", store=True, help="Carteirinha em dia, vencida, inativa ou sem validade informada.")

    @api.depends("data_validade", "ativo")
    def _compute_gz_vencida(self):
        # ARQ-1 (pacote B3): o dia da unidade; na rotina (superusuário sem fuso) `context_today`
        # dava o dia UTC, e às 22h a carteirinha que vale até hoje virava "Vencida".
        hoje = hoje_da_unidade(self.env)
        for rec in self:
            if not rec.ativo:
                rec.gz_vencida, rec.gz_situacao = False, "inativa"
            elif not rec.data_validade:
                # Sem validade é situação legítima: muitos convênios não
                # têm data. Tratar como vencida geraria alarme falso
                # permanente, e alarme permanente é alarme ignorado.
                rec.gz_vencida, rec.gz_situacao = False, "sem_validade"
            elif rec.data_validade < hoje:
                rec.gz_vencida, rec.gz_situacao = True, "vencida"
            else:
                rec.gz_vencida, rec.gz_situacao = False, "ok"

    @api.model
    def _cron_gz_carteirinhas_vencidas(self, limite=5000):
        """DB-6 (Q14, 11/11/2026): a validade passa sem ninguém gravar o vínculo.

        `gz_vencida`/`gz_situacao` são armazenados (o filtro "Vencidas", o selo da ficha e a API do
        app leem do banco) e calculados com o "hoje" da última gravação: a carteirinha que venceu
        ontem continuava "Válida". Rotina diária: recalcula só as que mudam de situação (válidas
        com a validade já passada). O check-in não dependia disto (`gz_disponivel_em`, ao vivo)."""
        hoje = hoje_da_unidade(self.env)   # ARQ-1 (pacote B3): o dia da unidade, não o UTC
        vencidas = self.sudo().with_context(active_test=False).search([
            ("gz_situacao", "=", "ok"), ("data_validade", "<", hoje)], limit=limite)
        if vencidas:
            # sem laço por registro: os dois campos do mesmo compute, de uma vez para o conjunto
            self.env.add_to_compute(self._fields["gz_vencida"], vencidas)
            self.env.add_to_compute(self._fields["gz_situacao"], vencidas)
            vencidas.flush_recordset(["gz_vencida", "gz_situacao"])
            _logger.info("GZ convênio: %s carteirinha(s) passaram a vencidas.", len(vencidas))
        return len(vencidas)

    def gz_disponivel_em(self, data):
        """A carteirinha vale numa data específica?

        Recebe a data em vez de olhar só o hoje: agendamento é para o
        futuro, e carteirinha que vence semana que vem não serve para
        consulta do mês seguinte. Sem o parâmetro, o sistema aprovaria
        hoje o que estará vencido no dia.

        É a MESMA regra de `_gz_dominio_valido_em` — uma para o registro
        em memória, a outra para a busca.
        """
        self.ensure_one()
        if not self.ativo:
            return False
        if not self.data_validade:
            return True
        return self.data_validade >= fields.Date.to_date(data)

    @api.model
    def _gz_dominio_valido_em(self, data):
        """Domínio das carteirinhas que valem na `data` (ativas e na validade).

        Fonte única da validade na data: a consulta (convênio automático),
        o preço (`_gz_vinculo_para_preco`) e a migração `post-20` usam
        esta regra — a mesma de `gz_disponivel_em`.
        """
        return [("ativo", "=", True),
                "|", ("data_validade", "=", False),
                ("data_validade", ">=", fields.Date.to_date(data))]


class ConsultaConvenio(models.Model):
    _inherit = "gz.clinica.consulta"

    # Movido de `consulta.py` na onda 0 do upgrade clínico. Calculados e
    # gravados a partir do paciente e da data LOCAL da consulta (T4): o
    # onchange de tela não roda no portal, no app, na extensão nem no
    # assistente, e o associado saía particular.
    convenio_id = fields.Many2one(
        "res.partner",
        string="Convênio",
        domain=[("is_convenio", "=", True), ("is_company", "=", True)],
        compute="_compute_gz_convenio_carteirinha", store=True,
        precompute=True, readonly=False,
        help="Preenchido sozinho pela carteirinha do paciente válida na "
             "data da consulta. Vazio = atendimento particular.")
    gz_carteirinha_id = fields.Many2one(
        "gz.clinica.paciente.convenio",
        string="Carteirinha",
        domain="[('paciente_id', '=', paciente_id)]",
        compute="_compute_gz_convenio_carteirinha", store=True,
        precompute=True, readonly=False,
        help="Qual carteirinha do paciente será usada. Preenchida sozinha "
             "quando o paciente tem uma só válida na data da consulta; "
             "com mais de uma, escolha aqui.\n\n"
             "É ela que decide o preço: sem a carteirinha certa, o "
             "desconto do convênio não é aplicado.")
    gz_convenio_alerta = fields.Char(
        string="Alerta do convênio", compute="_compute_gz_convenio_alerta",
        compute_sudo=True,
        help="Texto do problema, se houver. Vazio quando está tudo certo.")
    gz_convenio_conferir = fields.Boolean(
        string="Conferir convênio", compute="_compute_gz_convenio_conferir",
        compute_sudo=True, store=True,
        help="Marcado quando a carteirinha tem pendência na data da "
             "consulta. É a lista que a recepção revisa antes de faturar.")

    # ------------------------------------------------------------------
    # Convênio e carteirinha automáticos
    # ------------------------------------------------------------------
    @api.depends("paciente_id", "data_hora")
    def _compute_gz_convenio_carteirinha(self):
        """Convênio e carteirinha a partir do paciente e da data local.

        **Só `paciente_id` e `data_hora` no `depends`, de propósito.**
        Mudar um vínculo (desativar, vencer, trocar de plano) NÃO
        reescreve as consultas antigas: a consulta finalizada é registro
        imutável, e o convênio usado nela é história. O valor é avaliado
        quando a consulta nasce, troca de paciente ou é remarcada.

        Um método para os dois campos porque um decide o outro: a
        carteirinha define o convênio. Os dois são `store`, `precompute`
        e `readonly=False` — atributos iguais, como o Odoo 19 exige de
        campos que dividem o cálculo.
        """
        for rec in self:
            rec.convenio_id, rec.gz_carteirinha_id = \
                rec._gz_convenio_e_carteirinha()

    def _gz_convenio_e_carteirinha(self):
        """(convênio, carteirinha) da consulta — a regra, num lugar só.

        1. a carteirinha já escolhida, se é do paciente, fica (vencida
           também: o alerta avisa, não bloqueia) e define o convênio;
        2. um convênio escolhido sem carteirinha — o que a clínica atende
           sem cadastro prévio, ou o informado pela API — fica; a
           carteirinha é a única dele válida na data, se houver uma só.
           O convênio que só existia por causa de uma carteirinha de
           OUTRO paciente (troca de paciente) não conta como escolha;
        3. sem nada escolhido: o paciente com exatamente UMA carteirinha
           válida na data a recebe. Com duas ou mais, ninguém escolhe
           sozinho — o preço e o teto dependem da escolha.
        """
        self.ensure_one()
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        paciente = self.paciente_id
        if not paciente:
            return self.convenio_id, Vinculo
        carteirinha = self.gz_carteirinha_id
        if carteirinha and carteirinha.paciente_id == paciente:
            return carteirinha.convenio_id, carteirinha
        convenio = self.convenio_id
        if convenio and carteirinha.convenio_id != convenio:
            return convenio, self._gz_carteirinha_do_convenio()
        data = self._gz_data_local() or fields.Date.context_today(self)
        validas = Vinculo.search(
            [("paciente_id", "=", paciente.id)]
            + Vinculo._gz_dominio_valido_em(data))
        if len(validas) == 1:
            return validas.convenio_id, validas
        return self.env["res.partner"], Vinculo

    def _gz_carteirinha_do_convenio(self):
        """A única carteirinha do convênio informado válida na data."""
        self.ensure_one()
        if not (self.paciente_id and self.convenio_id):
            return self.env["gz.clinica.paciente.convenio"]
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        data = self._gz_data_local() or fields.Date.context_today(self)
        do_convenio = Vinculo.search(
            [("paciente_id", "=", self.paciente_id.id),
             ("convenio_id", "=", self.convenio_id.id)]
            + Vinculo._gz_dominio_valido_em(data))
        return do_convenio if len(do_convenio) == 1 else Vinculo

    @api.model_create_multi
    def create(self, vals_list):
        # `convenio_id: False` EXPLÍCITO é particular por escolha: a
        # carteirinha não pode vir sozinha pelo cálculo e contradizer.
        for vals in vals_list:
            if "convenio_id" in vals and not vals["convenio_id"]:
                vals.setdefault("gz_carteirinha_id", False)
        return super().create(vals_list)

    def write(self, vals):
        """Convênio trocado à mão leva junto a carteirinha.

        O cálculo só reage a paciente e data; quem grava só o convênio
        (lista, API) deixaria a carteirinha do convênio anterior — e é
        ela que decide o preço.
        """
        if "convenio_id" not in vals or "gz_carteirinha_id" in vals:
            return super().write(vals)
        if not vals["convenio_id"]:
            return super().write(dict(vals, gz_carteirinha_id=False))
        resultado = super().write(vals)
        for rec in self:
            if rec.gz_carteirinha_id.convenio_id == rec.convenio_id:
                continue
            nova = rec._gz_carteirinha_do_convenio()
            if nova != rec.gz_carteirinha_id:
                rec.gz_carteirinha_id = nova
        return resultado

    # ------------------------------------------------------------------
    # Alerta
    # ------------------------------------------------------------------
    @api.depends("gz_carteirinha_id", "gz_carteirinha_id.gz_situacao",
                 "gz_carteirinha_id.data_validade", "data_hora",
                 "convenio_id", "paciente_id")
    def _compute_gz_convenio_conferir(self):
        """Só a marcação de pendência — este é ARMAZENADO.

        Método separado do gz_convenio_alerta por exigência do Odoo 19:
        campo store=True e campo não armazenado compartilhando o mesmo
        compute geram

            inconsistent 'store' for computed fields, accessing
            gz_convenio_alerta may recompute and update
            gz_convenio_conferir

        e o efeito prático é pior que o aviso: ler o texto do alerta
        dispara a gravação do booleano, criando escrita em leitura. Numa
        listagem de consultas isso vira uma escrita por linha.

        compute_sudo=True nos dois: a carteirinha do paciente é lida
        para calcular, e recepção sem permissão em res.partner veria
        alerta vazio — silenciosamente, que é o pior modo de falhar.
        """
        for rec in self:
            rec.gz_convenio_conferir = bool(rec._gz_analisar_convenio()[1])

    @api.depends("gz_carteirinha_id", "gz_carteirinha_id.gz_situacao",
                 "gz_carteirinha_id.data_validade", "data_hora",
                 "convenio_id", "paciente_id")
    def _compute_gz_convenio_alerta(self):
        """Só o texto — não armazenado, recalculado a cada leitura."""
        for rec in self:
            rec.gz_convenio_alerta = rec._gz_analisar_convenio()[0]

    def _gz_analisar_convenio(self):
        """Devolve (texto_do_alerta, precisa_conferir).

        Lógica num lugar só: dois computes lendo a mesma regra
        divergiriam no primeiro ajuste, e o campo armazenado seria o que
        ficaria desatualizado — justamente o que a recepção usa para
        filtrar antes de faturar.
        """
        self.ensure_one()
        return self._gz_calcular_alerta()

    def _gz_calcular_alerta(self):
        """Analisa o convênio e devolve (texto, precisa_conferir).

        Retorna em vez de atribuir: os dois campos têm computes
        separados agora — um armazenado, outro não —, e uma função que
        escreve nos dois traria de volta exatamente o acoplamento que o
        Odoo 19 recusa.

        A validade é conferida na data LOCAL da consulta: às 22h30 em
        Florianópolis já é o dia seguinte em UTC.
        """
        self.ensure_one()
        if not self.convenio_id and not self.gz_carteirinha_id:
            return False, False   # particular, nada a conferir

        # Convênio informado sem carteirinha: o caso mais comum, porque
        # ninguém registra o número.
        if self.convenio_id and not self.gz_carteirinha_id:
            tem = self.paciente_id.convenio_ids.filtered(
                lambda c: c.convenio_id == self.convenio_id)
            if not tem:
                return _(
                    "O paciente não tem carteirinha cadastrada para %s. "
                    "Cadastre antes do atendimento — sem a carteirinha "
                    "certa, o desconto do convênio não é aplicado."
                ) % self.convenio_id.name, True
            return _(
                "Selecione qual carteirinha será usada — sem a carteirinha "
                "certa, o desconto do convênio não é aplicado."), True

        carteirinha = self.gz_carteirinha_id
        if carteirinha.paciente_id != self.paciente_id:
            return _("Esta carteirinha é de outro paciente."), True
        if self.convenio_id and carteirinha.convenio_id != self.convenio_id:
            return _(
                "A carteirinha selecionada é de outro convênio (%s)."
            ) % carteirinha.convenio_id.name, True

        data = self._gz_data_local() or fields.Date.context_today(self)
        if not carteirinha.gz_disponivel_em(data):
            if not carteirinha.ativo:
                return _("A carteirinha está marcada como INATIVA."), True
            return _(
                "A carteirinha vence em %(validade)s, antes desta "
                "consulta (%(consulta)s). Peça a renovação.",
                validade=carteirinha.data_validade.strftime("%d/%m/%Y"),
                consulta=data.strftime("%d/%m/%Y")), True
        return False, False

    @api.onchange("gz_carteirinha_id")
    def _onchange_gz_carteirinha_id(self):
        """A carteirinha define o convênio — não o contrário.

        Preencher o convenio_id a partir dela evita a incoerência mais
        boba: carteirinha do convênio A com convênio B selecionado, que
        ninguém percebe até a cobrança sair com o preço errado.
        """
        if self.gz_carteirinha_id:
            self.convenio_id = self.gz_carteirinha_id.convenio_id

    @api.onchange("paciente_id", "convenio_id")
    def _onchange_gz_sugerir_carteirinha(self):
        """Sugere a carteirinha quando só há uma opção válida na data.

        A maioria dos pacientes tem um convênio só. Obrigar a recepção a
        escolher numa lista de um item é digitação sem informação — e
        campo que exige clique óbvio é campo que alguém deixa vazio.

        O paciente e a data já recalculam os dois campos; este onchange
        cobre a troca do CONVÊNIO na tela: a carteirinha de outro
        convênio sai, e a única válida do novo entra.
        """
        if not self.paciente_id:
            return
        if self.gz_carteirinha_id and self.convenio_id \
                and self.gz_carteirinha_id.convenio_id != self.convenio_id:
            self.gz_carteirinha_id = False
        if self.gz_carteirinha_id:
            return
        if self.convenio_id:
            self.gz_carteirinha_id = self._gz_carteirinha_do_convenio()
            return
        data = self._gz_data_local() or fields.Date.context_today(self)
        candidatas = self.paciente_id.convenio_ids.filtered(
            lambda c: c.gz_disponivel_em(data))
        if len(candidatas) == 1:
            self.gz_carteirinha_id = candidatas
