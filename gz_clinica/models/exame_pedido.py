# -*- coding: utf-8 -*-
"""Pedido de exame com VÁRIOS itens, e painéis de rotina.

**O problema, apontado por quem opera em 30/08/2026:**

> "Essa tela não condiz com a realidade de um consultório médico.
> Raramente o médico solicita apenas 1 exame. Normalmente em um exame
> de rotina são solicitados vários."

O modelo era **um registro por exame**. Um check-up de rotina — que
pede hemograma, glicemia, colesterol, TGO, TGP, creatinina, ureia e
TSH — exigia oito cadastros, oito vezes preenchendo paciente,
profissional e indicação clínica. E gerava oito papéis para o paciente
levar ao laboratório.

**A pesquisa confirmou o desenho.** Os prontuários eletrônicos de
mercado tratam pedido de exame como DOCUMENTO com múltiplos itens, e
oferecem modelos prontos — o Ministério da Saúde descreve "solicitação
de exames e outros métodos diagnósticos complementares" como um ato, e
os sistemas de mercado destacam "modelos de pedido de exame" para
evitar redigitar o que é frequente.

---

**Sobre o RESULTADO, e por que NÃO estruturado por analito.**

A tentação era criar campos para hemoglobina, leucócitos, plaquetas.
Seria errado aqui, por uma razão de operação:

> "O paciente sai do consultório com o pedido, escolhe qualquer
> laboratório que desejar e depois retorna com os resultados. Não temos
> contato com essa parte."

A clínica **não recebe dado eletrônico** — recebe papel ou PDF que o
paciente traz. Campos estruturados exigiriam alguém digitar trinta
analitos de um hemograma, e ninguém faz isso: o campo ficaria vazio, e
um campo vazio que deveria estar cheio é pior que campo nenhum.

O que serve, e é o que os sistemas de mercado fazem:

- **anexo** do PDF que o paciente trouxe, no chatter;
- **texto livre** por item, para o médico anotar o que importa —
  "Hb 9,2, anemia" é a informação clínica, não os trinta valores;
- **marcação de alterado**, que é o que permite achar depois.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class GzClinicaExamePainel(models.Model):
    """Conjunto de exames pedidos junto — "Check-up básico", "Pré-natal".

    **É o que transforma oito cliques em um.** Os sistemas de mercado
    chamam de modelo de pedido; a prática clínica chama de rotina, e
    todo médico tem as suas.

    Modelo próprio e não `Selection` fixo: cada clínica e cada
    especialidade têm rotinas diferentes, e uma lista no código
    exigiria desenvolvedor para acrescentar.
    """

    _name = "gz.clinica.exame.painel"
    _description = "Painel de exames"
    _order = "sequence, name"

    name = fields.Char(string="Nome do painel", required=True, help="Nome do conjunto de exames pedidos juntos (ex.: check-up).")
    sequence = fields.Integer(default=10)
    descricao = fields.Char(
        string="Quando usar",
        help="Aparece ao escolher. Ex.: 'rotina anual do adulto'.")
    exame_ids = fields.Many2many(
        "gz.clinica.exame.catalogo", string="Exames",
        help="Os exames que entram no pedido ao aplicar este painel.")
    especialidade_id = fields.Many2one(
        "gz.clinica.especialidade", string="Especialidade",
        help="Deixe vazio para o painel valer para todos.")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", string="Unidade",
        help="Vazio vale para todas.")


class GzClinicaExame(models.Model):
    """O pedido passa a ser o DOCUMENTO; os exames viram linhas.

    `tipo_exame` e `catalogo_id` continuam existindo — a base tem
    pedidos antigos de um exame só, e migrar tudo de uma vez quebraria
    o histórico. Pedido novo usa `item_ids`; pedido antigo continua
    legível.
    """

    _inherit = "gz.clinica.exame"

    item_ids = fields.One2many(
        "gz.clinica.exame.item", "exame_id", string="Exames solicitados", help="Exames deste pedido.")
    item_count = fields.Integer(
        string="Qtd.", compute="_compute_item_count", store=True, help="Quantidade de exames no pedido.")
    itens_resumo = fields.Char(
        string="Exames", compute="_compute_item_count", store=True,
        help="Os nomes numa linha, para a lista e o histórico.")
    itens_pendentes = fields.Integer(
        compute="_compute_item_count", store=True,
        help="Quantos ainda não têm resultado registrado.")
    tem_alterado = fields.Boolean(
        string="Algum alterado", compute="_compute_item_count", store=True,
        help="Pelo menos um resultado foi marcado como alterado — é o "
             "que permite achar depois quem precisa de retorno.")

    gz_paineis_usados_ids = fields.Many2many(
        "gz.clinica.exame.painel", "gz_exame_painel_uso_rel",
        "exame_id", "painel_id", string="Painéis aplicados",
        readonly=True, copy=False,
        # Os mesmos grupos que usam painéis: a enfermagem abre a requisição
        # para confirmar resultado e não tem acesso aos painéis.
        groups="gz_clinica.group_medico,gz_clinica.group_dentista,gz_clinica.group_gestor",
        help="Painéis aplicados nesta requisição — alimenta a contagem de "
             "uso de cada painel.")
    painel_id = fields.Many2one(
        "gz.clinica.exame.painel", string="Aplicar painel",
        store=False,
        help="Escolha uma rotina para preencher os exames de uma vez. "
             "O campo não é gravado: serve só para popular a lista.")

    @api.depends("item_ids", "item_ids.catalogo_id",
                 "item_ids.resultado_texto", "item_ids.alterado")
    def _compute_item_count(self):
        for rec in self:
            itens = rec.item_ids
            rec.item_count = len(itens)
            rec.itens_resumo = ", ".join(
                itens.mapped(lambda i: i.catalogo_id.name or i.descricao or "")
            )[:250]
            rec.itens_pendentes = len(
                itens.filtered(lambda i: not i.resultado_texto))
            rec.tem_alterado = any(itens.mapped("alterado"))

    @api.onchange("painel_id")
    def _onchange_painel(self):
        """Aplica o painel ACRESCENTANDO, não substituindo.

        O médico pode combinar duas rotinas, ou acrescentar um exame
        avulso ao painel. Substituir apagaria o que ele já escolheu — e
        um clique que apaga trabalho é um clique que ninguém dá duas
        vezes.

        Não duplica: exame já na lista é ignorado.
        """
        if not self.painel_id:
            return
        ja_tem = self.item_ids.mapped("catalogo_id").ids
        novos = [
            (0, 0, {"catalogo_id": exame.id})
            for exame in self.painel_id.exame_ids
            if exame.id not in ja_tem
        ]
        if novos:
            self.item_ids = novos
        # Rastro do uso (26/09/2026): sem isto, aplicar um painel não
        # deixava marca, e não havia como saber quais painéis são usados.
        # `_origin`: numa tela ainda não salva o painel é uma cópia
        # provisória; grava-se o painel REAL.
        self.gz_paineis_usados_ids |= self.painel_id._origin
        # Limpa a escolha para o campo poder ser usado de novo.
        self.painel_id = False

    def action_confirmar_resultado(self):
        """Só confirma quando todos os itens têm resultado.

        Pedido com oito exames e três resultados não está pronto — e
        marcar como pronto faria o paciente ser chamado para uma
        consulta em que faltam dados.
        """
        for rec in self:
            if rec.item_ids and rec.itens_pendentes:
                raise UserError(_(
                    "Faltam %(faltam)s de %(total)s exames sem "
                    "resultado registrado.\n\n"
                    "Registre o que chegou, ou remova do pedido o que "
                    "o paciente não fez."
                ) % {"faltam": rec.itens_pendentes,
                     "total": rec.item_count})
        return super().action_confirmar_resultado()


class GzClinicaExameItem(models.Model):
    """Um exame dentro do pedido, com o resultado dele.

    **Resultado em texto livre, e é decisão.** Ver o docstring do
    módulo: a clínica não recebe dado eletrônico, e campos por analito
    ficariam vazios.

    `alterado` é o que dá utilidade ao registro: permite achar depois
    quem teve resultado fora do normal, sem ler laudo por laudo.
    """

    _name = "gz.clinica.exame.item"
    _description = "Exame solicitado"
    _order = "exame_id, sequence, id"

    exame_id = fields.Many2one(
        "gz.clinica.exame", string="Pedido", required=True,
        ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)

    catalogo_id = fields.Many2one(
        "gz.clinica.exame.catalogo", string="Exame",
        ondelete="restrict",
        help="Escolha do catálogo. Digitando um nome que não existe, o "
             "Odoo oferece criar.")
    descricao = fields.Char(
        string="Descrição",
        help="Preenchido pelo catálogo. Editável para o caso de o "
             "médico precisar detalhar — 'com contraste', por exemplo.")
    observacao = fields.Char(
        string="Observação ao laboratório",
        help="Instrução específica deste exame. Aparece no pedido "
             "impresso.")

    # ── Resultado ────────────────────────────────────────────────────
    resultado_texto = fields.Text(
        string="Resultado",
        help="O que importa do laudo. 'Hb 9,2 — anemia' vale mais que "
             "trinta valores digitados: o PDF completo fica anexado no "
             "chatter.")
    alterado = fields.Boolean(
        string="Alterado",
        help="Marque quando o resultado está fora do normal. É o que "
             "permite achar depois quem precisa de retorno.")
    data_resultado = fields.Date(string="Data do resultado", help="Quando o resultado deste exame chegou.")

    paciente_id = fields.Many2one(
        related="exame_id.paciente_id", store=True, readonly=True)
    company_id = fields.Many2one(
        string="Empresa",
        related="exame_id.company_id", store=True, readonly=True)

    @api.onchange("catalogo_id")
    def _onchange_catalogo(self):
        """Copia o nome e o preparo do catálogo.

        `descricao` fica editável: o médico às vezes precisa detalhar,
        e travar o campo o obrigaria a escrever na observação — onde a
        informação some do pedido impresso.
        """
        if not self.catalogo_id:
            return
        self.descricao = self.catalogo_id.name
        if self.catalogo_id.observacao and not self.observacao:
            self.observacao = self.catalogo_id.observacao

    #: **`exame_id` no `depends` também.**
    #:
    #: `@api.constrains` só dispara para os campos TOCADOS na gravação.
    #: Criar um item passando apenas `exame_id` não mexia em
    #: `catalogo_id` nem em `descricao` — e a validação nunca rodava.
    #:
    #: Achado ao rodar a suíte em 31/08/2026: o teste criava a linha em
    #: branco e nenhum erro subia. Em produção, um item vazio iria para
    #: o pedido impresso.
    #:
    #: `exame_id` é `required`, então está SEMPRE nos vals — e é o que
    #: garante que a validação rode em toda criação.
    @api.constrains("catalogo_id", "descricao", "exame_id")
    def _check_identificacao(self):
        """Item precisa de exame ou de descrição.

        Linha em branco num pedido vira um exame que o laboratório não
        sabe fazer — e o paciente descobre no balcão.
        """
        for rec in self:
            if not rec.catalogo_id and not (rec.descricao or "").strip():
                raise ValidationError(_(
                    "Escolha o exame ou escreva a descrição."))

    def action_gz_marcar_recebido(self):
        """Atalho para quando o resultado chegou sem alteração.

        A recepção recebe o envelope, confere que está tudo normal e
        marca — sem precisar digitar "normal" oito vezes.
        """
        for rec in self:
            if not rec.resultado_texto:
                rec.resultado_texto = _("Resultado dentro da "
                                        "normalidade.")
            if not rec.data_resultado:
                rec.data_resultado = fields.Date.context_today(rec)
        return True
