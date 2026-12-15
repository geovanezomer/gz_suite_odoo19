# -*- coding: utf-8 -*-
"""Importar extrato OFX — com prévia e sem duplicar.

POR QUE ESTE WIZARD
===================
O importador do `base_accounting_kit` é o único alcançável pela tela, e
não serve para extrato brasileiro. Quatro defeitos encontrados em
sequência, cada um só aparecendo depois de corrigir o anterior:

  * lê o arquivo como UTF-8 fixo — o "ó" de "Histórico" quebra;
  * toma a linha de agência/conta como cabeçalho;
  * chama `csv.DictReader` sem `delimiter`, e o CSV daqui usa `;`;
  * interpreta "141.635,98" como 141,63 — ponto de milhar lido como
    decimal.

E o mais grave: **não grava o FITID**. Sem ele não há detecção de
duplicidade, e importar o mesmo arquivo duas vezes cria tudo de novo.
Aconteceu: 37 linhas onde deveriam existir 19.

O `ofx_importar` da suíte resolve os cinco — lê o SGML do Santander,
grava `gz_fitid` e pula o que já entrou. Só que era ferramenta MCP, sem
tela. Este wizard é a porta.

A PRÉVIA
========
Antes de gravar, o `ofx_analisar` diz o que vai acontecer: quantas
transações, quantas já existem, período, saldo e de qual conta é o
arquivo. É a diferença entre importar e descobrir depois, ou conferir e
decidir.
"""
import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzImportarOfxWizard(models.TransientModel):
    _name = "gz.importar.ofx.wizard"
    _description = "Importar extrato OFX"

    arquivo = fields.Binary(string="Arquivo OFX", required=True)
    nome_arquivo = fields.Char(string="Nome do arquivo")

    journal_id = fields.Many2one(
        "account.journal", string="Diário bancário",
        domain="[('type', '=', 'bank')]",
        help="Deixe em branco para o sistema identificar pela conta "
             "declarada no arquivo. Informe apenas quando o diário não "
             "tiver a conta bancária cadastrada.")

    previa = fields.Html(string="O que será importado", readonly=True)
    conferido = fields.Boolean(default=False)
    # Só habilita Importar quando a conta do arquivo confere com a do
    # diário. Sem isto, dava para importar o extrato de uma empresa no
    # banco de outra — e o saldo das duas ficava errado sem aviso.
    pode_importar = fields.Boolean(default=False)

    # ------------------------------------------------------------------
    def _ferramenta(self):
        if "ai.tool" not in self.env:
            raise UserError(_(
                "A importação de OFX depende do módulo gz_mcp, que não "
                "está instalado."))
        return self.env["ai.tool"].sudo()

    def _params(self):
        self.ensure_one()
        if not self.arquivo:
            raise UserError(_("Escolha o arquivo OFX."))
        params = {"ofx_base64": self.arquivo.decode()
                  if isinstance(self.arquivo, bytes) else self.arquivo}
        if self.journal_id:
            params["journal_id"] = self.journal_id.id
        return params

    # ------------------------------------------------------------------
    def action_analisar(self):
        """Lê o arquivo e mostra o que aconteceria, sem gravar nada."""
        self.ensure_one()
        dados = self._ferramenta()._gz_ofx_analisar(self._params())

        conta = dados.get("conta") or {}
        # O Santander manda ACCTID como agência+conta grudadas —
        # "2494130008764". O parser põe tudo em `numero` e deixa
        # `agencia` vazia; separar aqui é só apresentação, e a
        # conferência usa os dígitos inteiros de qualquer jeito.
        ag = conta.get("agencia") or ""
        num = conta.get("numero") or ""
        if not ag and len(num) > 9 and num.isdigit():
            ag, num = num[:4], num[4:]
        numero = "%s / %s" % (ag or "?", num or "?")
        periodo = dados.get("periodo") or {}
        diario = dados.get("diario") or {}
        novas = dados.get("transacoes_novas", 0)
        duplicadas = dados.get("transacoes_duplicadas", 0)

        blocos = []
        # É esta linha que habilita o botão Importar. Ela existia na
        # versão original e se perdeu numa edição — o campo ficou
        # declarado e nunca atribuído, então era sempre False e o botão
        # nunca aparecia, mesmo com a conta conferindo.
        self.pode_importar = bool(diario.get("encontrado"))
        if not diario.get("encontrado"):
            blocos.append(
                "<div class='alert alert-danger'><b>Diário não "
                "identificado.</b><br/>O arquivo declara a conta "
                "<b>%s</b>. %s<br/>Informe o diário acima, ou cadastre "
                "a conta bancária nele.</div>" % (
                    numero, diario.get("motivo") or ""))
        else:
            blocos.append(
                "<div class='alert alert-info'>"
                "Conta do arquivo: <b>%s</b> (%s)<br/>"
                "Diário: <b>%s</b><br/>"
                "Período: <b>%s</b> a <b>%s</b><br/>"
                "Saldo final no extrato: <b>%s</b></div>" % (
                    numero, conta.get("banco") or "",
                    diario.get("nome") or "",
                    periodo.get("inicio") or "?",
                    periodo.get("fim") or "?",
                    dados.get("saldo_final_extrato") or "—"))

        for alerta in (dados.get("alertas") or []):
            blocos.append(
                "<div class='alert alert-warning'>%s</div>" % alerta)

        if duplicadas:
            # Isto é o motivo do wizard existir. Sem FITID, estas
            # transações entrariam de novo e ninguém perceberia.
            blocos.append(
                "<div class='alert alert-warning'>"
                "<b>%s transação(ões) já existem</b> neste diário "
                "(mesmo identificador do banco) e serão <b>puladas</b>."
                "</div>" % duplicadas)

        blocos.append(
            "<div class='alert alert-success'><b>%s transação(ões) "
            "nova(s)</b> serão importadas.</div>" % novas)

        self.previa = "".join(blocos)
        self.conferido = True
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_importar(self):
        """Grava as linhas. Só depois da prévia."""
        self.ensure_one()
        if not self.conferido:
            raise UserError(_(
                "Analise o arquivo antes de importar.\\n\\n"
                "A prévia diz de qual conta ele é e quantas transações "
                "já existem — e é ela que evita importar o extrato da "
                "empresa errada."))

        # A prévia já foi rodada e guardou os dados do arquivo — usa
        # os mesmos para o registro da importação.
        dados = self._ferramenta()._gz_ofx_analisar(self._params())
        resultado = self._ferramenta()._gz_ofx_importar(self._params())
        criadas = resultado.get("linhas_criadas", 0)
        puladas = resultado.get("linhas_puladas_duplicadas", 0)
        erros = resultado.get("erros") or []
        diario = resultado.get("diario") or {}

        _logger.info(
            "Importação OFX: %s linha(s) criada(s), %s pulada(s), "
            "%s erro(s) no diário %s.",
            criadas, puladas, len(erros), diario.get("nome"))

        if erros:
            # Importação parcial é resultado legítimo — o que entrou
            # fica. Mas o operador precisa saber o que ficou de fora,
            # senão confia que o extrato está completo.
            raise UserError(_(
                "%(ok)s linha(s) importada(s), %(n)s falharam:\\n\\n"
                "%(quais)s\\n\\n"
                "As que entraram foram gravadas. Corrija o arquivo e "
                "importe de novo — as já existentes serão puladas."
            ) % {
                "ok": criadas, "n": len(erros),
                "quais": "\\n".join(
                    "· %s (%s): %s" % (e.get("transacao", "")[:40],
                                       e.get("valor"), e.get("erro", "")[:80])
                    for e in erros[:5]),
            })

        # Registro do ARQUIVO, para poder desfazer a importação inteira
        # em vez de apagar linha a linha.
        if criadas:
            conta = dados.get("conta") or {}
            periodo = dados.get("periodo") or {}
            importacao = self.env["gz.extrato.importado"].sudo().create({
                "nome_arquivo": self.nome_arquivo or _("extrato.ofx"),
                "arquivo": self.arquivo,
                "formato": "ofx",
                "journal_id": diario.get("id") or self.journal_id.id,
                "conta_arquivo": "%s / %s" % (
                    conta.get("agencia") or "", conta.get("numero") or ""),
                "data_inicio": periodo.get("inicio") or False,
                "data_fim": periodo.get("fim") or False,
                "saldo_final": dados.get("saldo_final_extrato") or 0.0,
                "duplicadas_puladas": puladas,
            })
            # Liga as linhas recém-criadas a este arquivo. O importador
            # devolve os ids; sem eles, marcar por data e diário pegaria
            # linhas de importações anteriores do mesmo período.
            ids = resultado.get("linhas_criadas_ids") or []
            if ids:
                self.env["account.bank.statement.line"].sudo().browse(
                    ids).write({"gz_importacao_id": importacao.id})

        # Vai DIRETO para a fila, filtrada pelo diário que acabou de
        # ser importado.
        #
        # O OCA tem um módulo-ponte que faz isso ("Import and Start to
        # Reconcile"), mas abre a fila inteira. Com cinco empresas, a
        # fila geral mistura extratos de contas diferentes — e o
        # operador conciliaria linha de Içara achando que é de
        # Forquilhinha. O filtro por diário evita isso.
        jid = diario.get("id") or self.journal_id.id
        return {
            "type": "ir.actions.act_window",
            "name": _("Conciliar — %s") % (
                diario.get("nome") or self.journal_id.name or ""),
            "res_model": "account.bank.statement.line",
            "view_mode": "list,form",
            "domain": [("journal_id", "=", jid),
                       ("is_reconciled", "=", False)],
            "context": {
                "search_default_f_pendentes": 1,
                "gz_importadas": criadas,
                "gz_puladas": puladas,
            },
            "target": "current",
            "help": "<p>%s</p>" % (_(
                "%(ok)s linha(s) importada(s)%(dup)s.") % {
                    "ok": criadas,
                    "dup": _(" · %s já existiam e foram puladas")
                           % puladas if puladas else ""}),
        }
