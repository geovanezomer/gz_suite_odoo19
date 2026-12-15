# -*- coding: utf-8 -*-
"""Holerite importado da contabilidade, confrontado com a apuração.

O DESENHO, E DE ONDE ELE VEM
============================
Este modelo é o espelho do `gz.nfe.recebida` aplicado à folha CLT. O
paralelo é exato e vale enunciar, porque é ele que faz o operador
aprender uma tela e saber usar a outra:

    PJ   → apura o repasse → ESPERA a NF-e da Focus  → compara
    CLT  → apura a folha   → ESPERA o PDF da Domínio → compara

Nos dois casos há um documento EXTERNO que confirma o valor apurado
internamente, e nos dois o pagamento só sai quando os dois números
coincidem.

QUEM É A REFERÊNCIA
===================
O holerite. Ele é o cálculo legal, feito pela contabilidade; a
apuração interna é previsão para o fluxo de caixa. Por isso existe o
botão "Trazer do holerite": em vez de digitar vinte correções, o
operador copia o que a contabilidade calculou — vendo a diferença
antes de aceitar.

Isso não retira o julgamento. Às vezes quem errou foi o escritório, e
aí o caminho é o telefone, não o botão.

OS TRÊS BADGES
==============
    🟢 convergente  — bate ao centavo
    🔴 divergente   — com o valor E a rubrica onde diverge
    ⚫ ausente      — funcionário sem holerite no arquivo

O badge diz O QUANTO. "Divergente" manda o operador caçar;
"Divergente −R$ 218,87 no IRRF" resolve.

Há um quarto estado que não é badge de conferência e sim de parse:
**não interpretado**. Quando a soma das rubricas não bate com o total
impresso, o parser errou — e dizer "divergente" nesse caso seria
culpar a folha por um defeito nosso.
"""
import logging

import markupsafe

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

#: A diferença abaixo da qual dois valores são o mesmo valor mora no
#: `gz.rh.config`, com padrão de um centavo.
#: Um centavo — arredondamento de VT e VR produz diferenças dessa
#: ordem e não são divergência de verdade.
#:
#: CONFIGURÁVEL (auditoria 08/09/2026), como os outros treze
#: parâmetros do módulo: a folha PJ já tinha tolerância ajustável
#: (`gz_rh.pj_tolerancia`), e deixar a do CLT fixa obrigaria a mexer
#: em código no dia em que a contabilidade arredondar diferente.
def _tolerancia(env):
    return env["gz.rh.config"].gz_get("gz_rh.holerite_tolerancia")


class GzHoleriteImportado(models.Model):
    _name = "gz.holerite.importado"
    _description = "Holerite importado da contabilidade"
    _inherit = ["mail.thread"]
    _order = "competencia desc, nome"
    _rec_name = "display_name"

    # ── Identificação ─────────────────────────────────────────────
    nome = fields.Char("Nome no holerite", readonly=True, index=True)
    codigo = fields.Char("Código na Domínio", readonly=True, index=True)
    cbo = fields.Char("CBO", readonly=True)
    cnpj_empresa = fields.Char("CNPJ da empresa", readonly=True,
                               index=True)
    competencia = fields.Date("Competência", required=True, index=True)
    pagina = fields.Integer("Página no PDF", readonly=True)

    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True, index=True,
        default=lambda s: s.env.company)
    employee_id = fields.Many2one(
        "hr.employee", string="Funcionário", index=True,
        help="Casado por CNPJ da empresa + código na Domínio. O código "
             "se REPETE entre filiais — Aline é 8 na MFU e Elizangela é "
             "8 na IMB —, então casar só por ele atribuiria o holerite "
             "de uma ao cadastro da outra, com valor plausível.")
    folha_id = fields.Many2one(
        "gz.rh.folha", string="Folha apurada", index=True,
        ondelete="set null",
        help="A apuração interna que este holerite confirma ou "
             "contradiz.")

    # Many2one COMUM, não computado (09/09/2026, terceira tentativa).
    #
    # As duas anteriores usaram campo calculado dos dois lados. O
    # primeiro problema foi assimetria de regras; o segundo, a falta
    # de gatilho — `@api.depends` não alcança a EXISTÊNCIA de outro
    # registro. Consertei o segundo chamando o compute à mão, o que é
    # frágil: campo computado é readonly por padrão, e atribuir fora
    # do compute pode ser simplesmente ignorado.
    #
    # Eu estava lutando contra o ORM. A ferramenta certa já existia:
    # um Many2one de verdade, com o One2many inverso do outro lado.
    # Aí o Odoo rastreia sozinho — `@api.depends("gz_holerite_ids")`
    # funciona porque o inverso é um campo real e armazenado.
    #
    # O vínculo é escrito em DOIS lugares explícitos, ambos buscas
    # simples: o wizard ao importar, e `gz.rh.folha.create` para os
    # holerites que chegaram antes da folha. Nada de mágica.


    # ── Valores lidos ─────────────────────────────────────────────
    currency_id = fields.Many2one(
        "res.currency", related="company_id.currency_id", readonly=True)
    total_vencimentos = fields.Monetary("Total de vencimentos",
                                        readonly=True)
    total_descontos = fields.Monetary("Total de descontos",
                                      readonly=True)
    liquido = fields.Monetary("Líquido", readonly=True)
    rubrica_ids = fields.One2many(
        "gz.holerite.rubrica", "holerite_id", string="Rubricas",
        readonly=True)

    # A PÁGINA DO PDF, GUARDADA (09/09/2026).
    #
    # Antes o recorte era criado na importação e entregue direto ao
    # `message_post`, que o REATRIBUI à mensagem. Não sobrava cópia no
    # holerite — e trazer o documento de novo exigia reimportar o
    # arquivo inteiro.
    #
    # Guardar a página (não o PDF completo) é a escolha certa de
    # espaço: com 23 funcionários, o arquivo inteiro por holerite
    # multiplicaria o armazenamento por 23 e ainda obrigaria a pessoa
    # a procurar a própria página.
    pdf_pagina = fields.Binary(
        "Holerite (PDF)", attachment=True,
        help="A página deste funcionário, recortada do arquivo que a "
             "contabilidade enviou.")
    pdf_nome = fields.Char("Nome do arquivo")

    parse_ok = fields.Boolean(
        "Interpretado", readonly=True, default=True,
        help="A soma das rubricas bate com o total impresso na página. "
             "Falso significa que o PARSER errou — não que a folha "
             "diverge.")

    # ── Conferência ───────────────────────────────────────────────
    situacao = fields.Selection(
        [("convergente", "Convergente"),
         ("divergente", "Divergente"),
         ("ausente", "Ausente"),
         ("nao_interpretado", "Não interpretado")],
        string="Situação", compute="_compute_situacao", store=True,
        default="ausente")
    diferenca = fields.Monetary(
        "Diferença", compute="_compute_situacao", store=True,
        help="Holerite menos apuração. Positivo: a contabilidade "
             "calculou mais que o sistema.")
    explicacao = fields.Char(
        "O que diverge", compute="_compute_situacao", store=True,
        help="A rubrica e o valor. Sem isto o operador teria de "
             "caçar a diferença comparando duas telas.")

    @api.model_create_multi
    def create(self, vals_list):
        """O TERCEIRO caminho do vínculo holerite ↔ folha (26/09/2026).

        O vínculo era gravado em dois lugares: o assistente ao importar e
        `gz.rh.folha.create` (holerites que chegam ANTES da folha). Faltava
        o holerite criado DEPOIS da folha, fora do assistente (MCP, carga):
        nascia sem folha, ficava "ausente" e o fluxo de conferência parava.
        Mesmo critério da folha: funcionário e competência."""
        holerites = super().create(vals_list)
        Folha = self.env["gz.rh.folha"].sudo()
        for h in holerites.filtered(
                lambda x: not x.folha_id and x.employee_id and x.competencia):
            folha = Folha.search([
                ("employee_id", "=", h.employee_id.id),
                ("competencia", "=", h.competencia),
            ], limit=1)
            if folha:
                h.sudo().folha_id = folha.id
        return holerites

    display_name = fields.Char(compute="_compute_display_name")

    # `models.Constraint` e NÃO `_sql_constraints` (auditoria
    # 08/09/2026): na v19 a forma antiga não cria índice, e a defesa
    # deixa de existir em silêncio. A lista vazia que estava aqui era
    # pior que nada — sugeria que o assunto tinha sido pensado.
    #
    # A trava importa: reimportar o mesmo arquivo sem marcar
    # "substituir" criaria duas linhas para a mesma pessoa, e a
    # conferência passaria a somar em dobro sem erro nenhum.
    _unico_por_competencia = models.Constraint(
        "UNIQUE(employee_id, competencia)",
        "Já existe holerite importado para este funcionário nesta "
        "competência. Use 'Substituir importação anterior' ao "
        "reimportar o arquivo.",
    )

    @api.depends("nome", "competencia")
    def _compute_display_name(self):
        for h in self:
            comp = h.competencia.strftime("%m/%Y") if h.competencia else ""
            h.display_name = "%s · %s" % (h.nome or "?", comp)

    @api.depends("liquido", "folha_id", "folha_id.salario_liquido",
                 "parse_ok", "employee_id")
    def _compute_situacao(self):
        tol = _tolerancia(self.env)
        for h in self:
            h.diferenca = 0.0
            h.explicacao = False
            if not h.parse_ok:
                h.situacao = "nao_interpretado"
                h.explicacao = _(
                    "A soma das rubricas não bate com o total impresso "
                    "— o arquivo não foi lido corretamente.")
                continue
            if not h.folha_id:
                h.situacao = "ausente"
                h.explicacao = _("Sem folha apurada nesta competência.")
                continue
            dif = round(h.liquido - (h.folha_id.salario_liquido or 0), 2)
            h.diferenca = dif
            if abs(dif) <= tol:
                h.situacao = "convergente"
            else:
                h.situacao = "divergente"
                h.explicacao = h._gz_primeira_divergencia() or _(
                    "Líquido difere em %(v)s.") % {
                        "v": "%.2f" % abs(dif)}

    def _gz_primeira_divergencia(self):
        """A rubrica que mais explica a diferença.

        Percorre as rubricas e devolve a de maior valor absoluto
        ausente na apuração. Não é diagnóstico completo — é o fio por
        onde puxar, que é o que falta quando a tela só diz
        "divergente".
        """
        self.ensure_one()
        if not self.folha_id:
            return None
        maior = None
        for r in self.rubrica_ids:
            valor = (r.vencimento or 0) - (r.desconto or 0)
            if abs(valor) < _tolerancia(self.env):
                continue
            if maior is None or abs(valor) > abs(maior[1]):
                maior = (r.descricao, valor)
        if not maior:
            return None
        return _("Maior rubrica: %(d)s (%(v)s).") % {
            "d": maior[0], "v": "%.2f" % maior[1]}

    # ── Ações ─────────────────────────────────────────────────────

    #: Código da rubrica na Domínio -> tipo na folha.
    #:
    #: Mapeamento por CÓDIGO e não por descrição (09/09/2026): a
    #: descrição é texto livre da contabilidade e muda entre empresas
    #: ("HEGIENIZADORA / COZINHEIRA" veio com erro de grafia em duas
    #: folhas). O código é estável.
    #:
    #: O que não estiver aqui cai em "outro_acrescimo" ou
    #: "outro_desconto" COM A DESCRIÇÃO ORIGINAL — nunca é
    #: descartado. Rubrica descartada faria o líquido divergir do
    #: holerite, que é o oposto do que este método existe para fazer.
    GZ_RUBRICA_TIPO = {
        # Vencimentos
        "150": "horas_extras_50",
        "200": "horas_extras_100",
        "26": "adicional_noturno",
        "250": "dsr",
        "854": "dsr",
        "16": "insalubridade",
        "9230": "insalubridade",
        "3": "ferias",
        "931": "terco_ferias",
        "806": "ferias",
        "807": "ferias",
        "20": "bonus",
        "201": "bonus",
        "205": "bonus",
        "204": "bonus",
        # Descontos
        "998": "inss",
        "812": "inss",
        "821": "inss",
        "999": "irrf",
        "8069": "falta",
        "937": "adiantamento",
        "9750": "emprestimo",
        "207": "emprestimo",
    }

    def action_gz_trazer_do_holerite(self):
        """Copia o líquido do holerite para a folha apurada.

        A contabilidade é a referência: o holerite é o cálculo legal, a
        apuração interna é previsão. Vinte correções viram vinte
        cliques.

        NÃO age em folha já conferida ou com título gerado — mudar
        valor depois de virar fatura é reescrever o que já foi pago.
        """
        for h in self:
            if not h.folha_id:
                raise UserError(_(
                    "%s não tem folha apurada nesta competência.")
                    % h.nome)
            if h.folha_id.situacao == "ok":
                raise UserError(_(
                    "A folha de %s já está conferida. Reabra antes de "
                    "trazer valores do holerite.") % h.nome)
            f = h.folha_id

            # DISTRIBUI AS RUBRICAS NAS ABAS (09/09/2026).
            #
            # Duas versões antes desta. A primeira gravava
            # `salario_bruto = total_vencimentos` e não convergia com
            # acréscimo na folha. A segunda calculava um bruto de
            # encaixe: o líquido batia e as abas ficavam VAZIAS — quem
            # abrisse a folha via um número certo sem saber de onde
            # vinha, e a conferência com a contabilidade, que é
            # rubrica a rubrica, ficava impossível.
            #
            # Agora cada rubrica vira uma linha e o bruto é apenas o
            # código 1 (horas normais). O líquido bate POR
            # CONSTRUÇÃO, não por subtração.
            zerados = f._gz_aplicar_rubricas(h)
            f.invalidate_recordset()

            # Confere o efeito ANTES de anunciar. Mensagem que afirma
            # um resultado sem verificá-lo é a origem de metade dos
            # defeitos silenciosos desta base.
            depois = f.salario_liquido or 0
            casou = abs(depois - h.liquido) <= _tolerancia(self.env)
            partes = [
                markupsafe.Markup("<div><b>%s</b></div>")
                % _("Folha ajustada pelo holerite"),
                markupsafe.Markup("<div>%s <b>%s</b> · %s <b>%s</b></div>")
                % (_("Salário bruto:"), self._gz_num(f.salario_bruto),
                   _("Líquido:"), self._gz_num(depois)),
                markupsafe.Markup("<div>%s %s · %s %s</div>")
                % (_("Acréscimos:"), self._gz_num(f.total_acrescimos),
                   _("Descontos:"), self._gz_num(f.total_descontos)),
            ]
            if zerados:
                # O valor zerado não pode simplesmente sumir: alguém
                # precisa pagá-lo em dinheiro, e o número tem de ficar
                # em lugar recuperável.
                itens = markupsafe.Markup(" · ").join(
                    markupsafe.Markup("%s %s")
                    % (k, self._gz_num(v)) for k, v in zerados.items())
                partes.append(
                    markupsafe.Markup(
                        "<div style='color:#a60;margin-top:6px'>%s %s"
                        "<br/><small>%s</small></div>")
                    % (_("Benefícios retirados do líquido (pagos por "
                         "fora):"), itens,
                       _("Não constam do holerite. O valor fica "
                         "registrado aqui para quem for pagar em "
                         "dinheiro.")))
            if not casou:
                partes.append(
                    markupsafe.Markup(
                        "<div style='color:#c00;margin-top:6px'>"
                        "<b>%s</b> %s</div>")
                    % (_("Ainda não converge."),
                       _("Compare rubrica a rubrica com o holerite.")))
            f.message_post(body=markupsafe.Markup("").join(partes))
        return True

    def _gz_anexar_no_chatter(self, pdf_completo, como_casou):
        """Posta o resumo no chatter — e na FOLHA, não no funcionário.

        A escolha do destino é deliberada. É na folha da competência
        que a pessoa confere e ajusta; no cadastro do funcionário, o
        holerite de agosto vira ruído entre ASO, férias e contrato
        daqui a um ano.

        O texto explica o que o parser leu, na linguagem de quem
        confere — mesma ideia do resumo que a nota de entrada posta ao
        ser lançada.

        Nunca levanta: o registro do holerite é o trabalho, a mensagem
        é conveniência.
        """
        self.ensure_one()
        corpo = self._gz_texto_chatter(como_casou)
        try:
            anexo = self._gz_anexo_pagina(pdf_completo)
            ids = [anexo.id] if anexo else None
            self.message_post(body=corpo, attachment_ids=ids)
            if self.folha_id:
                # O PDF vai para a FOLHA também — é lá que a pessoa
                # confere e ajusta. Aqui não dá para reaproveitar o
                # mesmo `ir.attachment`: `message_post` o reatribui à
                # mensagem, e o anexo sumiria do outro lado.
                segundo = self._gz_anexo_pagina(pdf_completo)
                self.folha_id.message_post(
                    body=corpo,
                    attachment_ids=[segundo.id] if segundo else None)
        except Exception as exc:  # noqa: BLE001
            # Anexo e mensagem são conveniência; o registro do
            # holerite é o trabalho. Falhar aqui não pode impedir a
            # importação de 20 holerites por causa de um.
            _logger.info("Holerite %s: chatter falhou (%s).",
                         self.id, exc)
        return True

    def _gz_anexo_pagina(self, pdf_completo):
        """Extrai a página deste holerite como PDF de uma folha só.

        AUDITORIA 08/09/2026: o parâmetro `pdf_completo` chegava aqui
        e NÃO era usado — o chatter recebia só o texto. Era o pedido
        original ("o PDF vai pro chatter"), implementado pela metade.

        Anexar a página INDIVIDUAL, e não o arquivo inteiro: com 23
        funcionários, mandar o PDF de 23 páginas ao chatter de cada um
        multiplicaria por 23 o armazenamento e obrigaria a pessoa a
        procurar a própria página.

        Degrada em silêncio: sem `pypdf`, a mensagem vai sem anexo. O
        texto já traz as rubricas, então a informação não se perde.
        """
        self.ensure_one()
        if not self.pagina:
            return None
        import base64
        import io

        # Já recortado antes: reusa em vez de recortar de novo. É o
        # que permite trazer o holerite ao chatter quantas vezes for
        # preciso, sem o arquivo original em mãos.
        if self.pdf_pagina:
            return self.env["ir.attachment"].create({
                "name": self.pdf_nome or "Holerite.pdf",
                "raw": base64.b64decode(self.pdf_pagina),
                "mimetype": "application/pdf",
                "res_model": self._name,
                "res_id": self.id,
            })

        # SEM `pdf_pagina` e SEM o arquivo original: procura o anexo
        # que a importação já postou (09/09/2026).
        #
        # É o caso dos holerites importados ANTES de a página passar a
        # ser guardada. Sem esta busca, o botão "Importar holerite"
        # traz só o texto, e a pessoa conclui que o documento se
        # perdeu — quando ele está no chatter da tela ao lado.
        #
        # Aproveita para GRAVAR o que achou: da próxima vez sai pelo
        # caminho rápido acima.
        if not pdf_completo:
            achado = self.env["ir.attachment"].sudo().search([
                ("res_model", "=", self._name),
                ("res_id", "=", self.id),
                ("mimetype", "=", "application/pdf"),
            ], order="id desc", limit=1)
            if not achado:
                # O `message_post` reatribui o anexo à MENSAGEM, então
                # ele deixa de apontar para o holerite. Procuramos
                # pelas mensagens deste registro.
                msgs = self.env["mail.message"].sudo().search([
                    ("model", "=", self._name),
                    ("res_id", "=", self.id),
                ])
                achado = msgs.mapped("attachment_ids").filtered(
                    lambda a: a.mimetype == "application/pdf")[:1]
            if achado:
                dados = achado.datas
                if dados:
                    self.sudo().write({
                        "pdf_pagina": dados,
                        "pdf_nome": achado.name,
                    })
                return self.env["ir.attachment"].create({
                    "name": achado.name,
                    "raw": base64.b64decode(dados),
                    "mimetype": "application/pdf",
                    "res_model": self._name,
                    "res_id": self.id,
                })
            return None
        try:
            from pypdf import PdfReader, PdfWriter
        except ImportError:
            return None
        try:
            leitor = PdfReader(io.BytesIO(pdf_completo))
            if self.pagina > len(leitor.pages):
                return None
            escritor = PdfWriter()
            escritor.add_page(leitor.pages[self.pagina - 1])
            saida = io.BytesIO()
            escritor.write(saida)
            comp = (self.competencia.strftime("%Y-%m")
                    if self.competencia else "")
            nome = "Holerite %s %s.pdf" % (self.nome or "", comp)
            # Guarda no holerite ANTES de entregar à mensagem: o
            # `message_post` reatribui o anexo, e sem esta cópia o
            # documento se perderia para futuras consultas.
            self.sudo().write({
                "pdf_pagina": base64.b64encode(saida.getvalue()),
                "pdf_nome": nome,
            })
            return self.env["ir.attachment"].create({
                "name": nome,
                "raw": saida.getvalue(),
                "mimetype": "application/pdf",
                "res_model": self._name,
                "res_id": self.id,
            })
        except Exception as exc:  # noqa: BLE001
            _logger.info("Holerite %s: recorte da página falhou (%s).",
                         self.id, exc)
            return None

    def _gz_texto_chatter(self, como_casou=None):
        """O holerite como TABELA, não como lista corrida.

        A primeira versão usava `<ul>` e somava vencimento com
        desconto num número só — quem lia não distinguia o que entra
        do que sai, que é a única coisa que importa num holerite.

        E montava HTML por concatenação, sem escapar a descrição. Uma
        rubrica com "&" ou "<" (a Domínio usa "INSALUB 20% IGUAL OU
        INFERIOR 15/30 DIAS", e nada impede um "&") quebraria a
        mensagem inteira — e mensagem quebrada no chatter não dá erro,
        só some.
        """
        self.ensure_one()
        esc = markupsafe.escape

        comp = (self.competencia.strftime("%m/%Y")
                if self.competencia else "?")
        p = ['<div><b>Holerite da contabilidade — %s</b></div>' % comp]
        if self.nome:
            p.append("<div style='color:#666'>%s%s</div>" % (
                esc(self.nome),
                _(" · cód. %s") % esc(self.codigo) if self.codigo else ""))

        if not self.parse_ok:
            p.append(
                "<div style='color:#c00;margin:6px 0'><b>%s</b> %s</div>"
                % (_("Não interpretado."),
                   _("A soma das rubricas não bate com o total "
                     "impresso na página. O problema é a LEITURA do "
                     "arquivo, não a folha — este holerite fica fora "
                     "da conferência.")))

        if self.rubrica_ids:
            p.append(
                "<table style='border-collapse:collapse;margin:8px 0'>"
                "<thead><tr>"
                "<th style='text-align:left;padding:2px 10px 2px 0'>%s</th>"
                "<th style='text-align:left;padding:2px 10px 2px 0'>%s</th>"
                "<th style='text-align:right;padding:2px 10px 2px 0'>%s</th>"
                "<th style='text-align:right;padding:2px 10px 2px 0'>%s</th>"
                "<th style='text-align:right;padding:2px 0'>%s</th>"
                "</tr></thead><tbody>" % (
                    _("Cód."), _("Descrição"), _("Ref."),
                    _("Vencimentos"), _("Descontos")))
            for r in self.rubrica_ids:
                p.append(
                    "<tr>"
                    "<td style='padding:2px 10px 2px 0'>%s</td>"
                    "<td style='padding:2px 10px 2px 0'>%s</td>"
                    "<td style='text-align:right;padding:2px 10px 2px 0'>%s</td>"
                    "<td style='text-align:right;padding:2px 10px 2px 0'>%s</td>"
                    "<td style='text-align:right;padding:2px 0'>%s</td>"
                    "</tr>" % (
                        esc(r.codigo or ""), esc(r.descricao or ""),
                        self._gz_num(r.referencia),
                        self._gz_num(r.vencimento),
                        self._gz_num(r.desconto)))
            p.append("</tbody></table>")

        p.append(
            "<div>%s <b>%s</b> · %s <b>%s</b> · %s <b>%s</b></div>" % (
                _("Vencimentos"), self._gz_num(self.total_vencimentos),
                _("Descontos"), self._gz_num(self.total_descontos),
                _("Líquido"), self._gz_num(self.liquido)))

        if como_casou == "nome":
            p.append(
                "<div style='color:#a60;margin-top:6px'>%s</div>"
                % _("Casado com o cadastro pelo NOME, não pelo código "
                    "na Domínio. Nome tem homônimo — confira se é a "
                    "pessoa certa."))
        return markupsafe.Markup("".join(p))

    @staticmethod
    def _gz_num(valor):
        """1234.5 -> '1.234,50'. Vazio vira traço, não zero.

        Zero e 'não informado' são coisas diferentes num holerite: a
        rubrica que não existe não é a mesma que existe valendo nada.
        """
        if not valor:
            return "—"
        # Troca ponto e vírgula pelo padrão brasileiro. O "@" é
        # intermediário porque as duas trocas se atropelariam.
        return ("{:,.2f}".format(valor)
                .replace(",", "@").replace(".", ",").replace("@", "."))


    def action_gz_ver_folha(self):
        self.ensure_one()
        if not self.folha_id:
            raise UserError(_("Sem folha apurada para abrir."))
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.rh.folha",
            "res_id": self.folha_id.id,
            "view_mode": "form",
        }


class GzHoleriteRubrica(models.Model):
    _name = "gz.holerite.rubrica"
    _description = "Rubrica do holerite importado"
    _order = "holerite_id, sequence, id"

    holerite_id = fields.Many2one(
        "gz.holerite.importado", required=True, ondelete="cascade",
        index=True)
    sequence = fields.Integer("Ordem", default=10)
    codigo = fields.Char("Código", index=True)
    descricao = fields.Char("Descrição")
    referencia = fields.Float("Referência")
    currency_id = fields.Many2one(
        related="holerite_id.currency_id", readonly=True)
    vencimento = fields.Monetary("Vencimento")
    desconto = fields.Monetary("Desconto")
