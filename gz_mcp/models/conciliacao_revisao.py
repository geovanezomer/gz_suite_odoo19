# -*- coding: utf-8 -*-
"""Revisão de conciliação: onde o extrato e o sistema divergem.

O problema que resolve
----------------------
Alguém lançou tudo, conciliou pelo Odoo, e o saldo não bate com o do
banco. A pergunta é "onde está o erro" — e achá-la é o trabalho difícil,
não corrigi-la.

Encontrar exige comparar dezenas de linhas do extrato com dezenas de
lançamentos, olhando valor, data e descrição. É exatamente o tipo de
tarefa que consome uma tarde e que a máquina faz em segundos.

Por que só diagnostica
----------------------
Esta ferramenta **não estorna, não concilia, não corrige**. E é decisão,
não limitação.

Quando o saldo não fecha, a causa costuma exigir julgamento: tarifa não
lançada, pagamento com desconto, estorno do banco, transação em
duplicidade. Cada uma pede ação diferente, e o extrato sozinho não diz
qual é.

Estorno mexe em lançamento contábil postado. Se o diagnóstico automático
errar — e erra —, desfazer uma conciliação correta cria trabalho em vez
de resolver.

A divisão que faz sentido: a máquina acha, a pessoa decide, e as
ferramentas de escrita que já existem executam.
"""
import logging
from collections import defaultdict
from datetime import timedelta

from odoo import _, fields
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Tolerância de valor ao procurar correspondência. Dois centavos cobrem
# arredondamento sem casar coisas diferentes.
TOLERANCIA = 0.02

# Janela de data. O banco às vezes registra num dia e o lançamento é de
# outro — fim de semana, feriado, ou digitação com a data do documento.
JANELA_DIAS = 5


class RevisaoConciliacao:
    """Compara um extrato com o que está lançado no Odoo.

    Não é modelo Odoo: é lógica pura sobre dados já carregados, e mantê-la
    fora do ORM torna cada regra testável isoladamente.
    """

    def __init__(self, env, extrato, diario, company):
        self.env = env
        self.extrato = extrato
        self.diario = diario
        self.company = company

    # ------------------------------------------------------------------
    # Entrada
    # ------------------------------------------------------------------
    def revisar(self):
        lancamentos = self._carregar_lancamentos()
        transacoes = self.extrato.get("transacoes") or []

        pares, sem_par_extrato, sem_par_sistema = self._parear(
            transacoes, lancamentos)

        saldos = self._comparar_saldos(lancamentos)
        achados = []
        achados += self._achados_sem_par_extrato(sem_par_extrato)
        achados += self._achados_sem_par_sistema(sem_par_sistema)
        achados += self._achados_data_distante(pares)
        achados += self._achados_duplicidade(transacoes)
        achados += self._achados_nao_conciliados(lancamentos)

        # Do maior valor para o menor: uma diferença de R$ 3.000 explica
        # o descasamento; uma de R$ 0,05 é ruído que se resolve depois.
        achados.sort(key=lambda a: -abs(a.get("valor") or 0))

        return {
            "extrato": {
                "banco": self.extrato.get("banco") or "",
                "conta": self.extrato.get("conta") or "",
                "periodo": "%s a %s" % (
                    self.extrato.get("data_inicio"),
                    self.extrato.get("data_fim")),
                "transacoes": len(transacoes),
                "saldo_final": self.extrato.get("saldo_final"),
            },
            "diario": self.diario.get("nome") or "",
            "saldos": saldos,
            "achados": achados,
            "resumo": self._resumo(saldos, achados),
        }

    # ------------------------------------------------------------------
    # Carga
    # ------------------------------------------------------------------
    def _carregar_lancamentos(self):
        """Linhas contábeis do diário no período do extrato.

        Janela alargada em cinco dias de cada lado: o lançamento pode
        estar um pouco fora do intervalo do extrato e ainda assim ser o
        par de uma transação da borda.
        """
        # O _gz_buscar_diario_banco devolve {id, nome}; a conta contábil
        # sai do próprio diário. Conferido no código, não presumido.
        journal = self.env["account.journal"].sudo().browse(
            self.diario.get("id")).exists()
        conta = journal.default_account_id.id if journal else False
        if not conta:
            raise UserError(_(
                "O diário %s não tem conta contábil padrão. Sem ela não "
                "há como comparar com o extrato."
            ) % (self.diario.get("nome") or "?"))

        inicio = fields.Date.to_date(self.extrato["data_inicio"])
        fim = fields.Date.to_date(self.extrato["data_fim"])

        linhas = self.env["account.move.line"].sudo().search([
            ("account_id", "=", conta),
            ("company_id", "=", self.company.id),
            ("parent_state", "=", "posted"),
            ("date", ">=", inicio - timedelta(days=JANELA_DIAS)),
            ("date", "<=", fim + timedelta(days=JANELA_DIAS)),
        ], order="date, id")

        return [{
            "id": l.id,
            "move_id": l.move_id.id,
            "documento": l.move_id.name or "",
            "data": l.date,
            "descricao": (l.name or l.move_id.ref or "")[:120],
            "parceiro": l.partner_id.display_name or "",
            "valor": round(float(l.balance), 2),
            "conciliado": bool(l.reconciled or l.matched_debit_ids
                               or l.matched_credit_ids),
        } for l in linhas]

    # ------------------------------------------------------------------
    # Pareamento
    # ------------------------------------------------------------------
    def _parear(self, transacoes, lancamentos):
        """Casa cada transação do extrato com um lançamento.

        Duas passadas, e a ordem importa: primeiro os casamentos exatos de
        valor E data, depois os de valor com data próxima. Sem isso, uma
        transação de valor repetido poderia consumir o par de outra e
        empurrar o erro para o lugar errado.
        """
        usados = set()
        pares = []

        for passada in (0, JANELA_DIAS):
            for transacao in transacoes:
                if transacao.get("_pareado"):
                    continue
                valor = round(float(transacao["valor"]), 2)
                data = fields.Date.to_date(transacao["data"])

                for lancamento in lancamentos:
                    if lancamento["id"] in usados:
                        continue
                    if abs(lancamento["valor"] - valor) > TOLERANCIA:
                        continue
                    distancia = abs((lancamento["data"] - data).days)
                    if distancia > passada:
                        continue
                    usados.add(lancamento["id"])
                    transacao["_pareado"] = True
                    pares.append({
                        "transacao": transacao,
                        "lancamento": lancamento,
                        "distancia_dias": distancia,
                    })
                    break

        sem_par_extrato = [t for t in transacoes if not t.get("_pareado")]
        sem_par_sistema = [l for l in lancamentos if l["id"] not in usados]
        return pares, sem_par_extrato, sem_par_sistema

    # ------------------------------------------------------------------
    # Saldos
    # ------------------------------------------------------------------
    def _comparar_saldos(self, lancamentos):
        """Saldo do banco contra o contábil, e a diferença.

        É o número que motivou a revisão. Se ele fechar, os achados
        abaixo são detalhes; se não fechar, a soma deles deveria explicar
        a diferença — e quando não explica, falta algo fora do período.
        """
        journal = self.env["account.journal"].sudo().browse(
            self.diario.get("id"))
        conta = journal.default_account_id.id
        fim = fields.Date.to_date(self.extrato["data_fim"])

        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(l.balance), 0.0)
              FROM account_move_line l
              JOIN account_move m ON m.id = l.move_id
             WHERE l.account_id = %s
               AND l.company_id = %s
               AND m.state = 'posted'
               AND l.date <= %s
            """,
            (conta, self.company.id, fim),
        )
        contabil = round(float(self.env.cr.fetchone()[0] or 0), 2)
        banco = round(float(self.extrato.get("saldo_final") or 0), 2)
        diferenca = round(banco - contabil, 2)

        return {
            "banco": banco,
            "contabil": contabil,
            "diferenca": diferenca,
            "fecha": abs(diferenca) <= TOLERANCIA,
            "data_referencia": str(fim),
        }

    # ------------------------------------------------------------------
    # Achados
    # ------------------------------------------------------------------
    def _achados_sem_par_extrato(self, transacoes):
        """Está no banco e não no sistema — o caso mais comum."""
        achados = []
        for transacao in transacoes:
            achados.append({
                "tipo": "falta_lancar",
                "gravidade": "alta",
                "titulo": _("No extrato, sem lançamento no sistema"),
                "data": str(transacao["data"]),
                "descricao": transacao.get("descricao") or "",
                "valor": round(float(transacao["valor"]), 2),
                "hipotese": self._hipotese(transacao),
                "acao": _(
                    "Lance o documento correspondente e concilie, ou "
                    "importe o extrato para conciliar por lá."),
            })
        return achados

    def _achados_sem_par_sistema(self, lancamentos):
        """Está no sistema e não no banco.

        Costuma ser lançamento com data errada, valor digitado errado, ou
        pagamento registrado que ainda não saiu da conta.
        """
        achados = []
        for lancamento in lancamentos:
            achados.append({
                "tipo": "sem_extrato",
                "gravidade": "alta",
                "titulo": _("Lançado no sistema, sem correspondente no extrato"),
                "data": str(lancamento["data"]),
                "descricao": lancamento["descricao"],
                "documento": lancamento["documento"],
                "move_id": lancamento["move_id"],
                "valor": lancamento["valor"],
                "hipotese": _(
                    "Data ou valor digitado diferente do que o banco "
                    "registrou, ou pagamento lançado que ainda não saiu "
                    "da conta."),
                "acao": _(
                    "Confira a data e o valor no documento. Se o "
                    "pagamento não saiu, o lançamento pode estar "
                    "antecipado."),
            })
        return achados

    def _achados_data_distante(self, pares):
        """Casou por valor, mas com data distante.

        Não é erro por si — banco registra em D+1, fim de semana empurra.
        Mas quando a distância é grande vale conferir se é mesmo o par.
        """
        achados = []
        for par in pares:
            if par["distancia_dias"] < 3:
                continue
            achados.append({
                "tipo": "data_distante",
                "gravidade": "baixa",
                "titulo": _("Valor bate, data com %s dias de diferença")
                % par["distancia_dias"],
                "data": str(par["transacao"]["data"]),
                "descricao": par["transacao"].get("descricao") or "",
                "documento": par["lancamento"]["documento"],
                "move_id": par["lancamento"]["move_id"],
                "valor": round(float(par["transacao"]["valor"]), 2),
                "hipotese": _(
                    "Provavelmente o mesmo movimento, com a data do "
                    "documento em vez da data bancária."),
                "acao": _("Confirme que é o mesmo movimento."),
            })
        return achados

    def _achados_duplicidade(self, transacoes):
        """Mesma transação aparecendo duas vezes no extrato.

        Acontece quando o arquivo é baixado com períodos sobrepostos, ou
        quando o banco reemite. Se as duas forem lançadas, o saldo
        contábil fica errado para sempre.
        """
        vistos = defaultdict(list)
        for transacao in transacoes:
            chave = (
                str(transacao["data"]),
                round(float(transacao["valor"]), 2),
                (transacao.get("descricao") or "")[:40].upper(),
            )
            vistos[chave].append(transacao)

        achados = []
        for (data, valor, descricao), grupo in vistos.items():
            if len(grupo) < 2:
                continue
            achados.append({
                "tipo": "duplicidade",
                "gravidade": "alta",
                "titulo": _("%s transações idênticas no extrato") % len(grupo),
                "data": data,
                "descricao": descricao,
                "valor": valor,
                "hipotese": _(
                    "Extrato baixado com períodos sobrepostos, ou "
                    "reemissão do banco. Também pode ser cobrança "
                    "legítima repetida no mesmo dia."),
                "acao": _(
                    "Confira no internet banking se são dois movimentos "
                    "reais. Se for um só, lance apenas uma vez."),
            })
        return achados

    def _achados_nao_conciliados(self, lancamentos):
        """Lançamentos do período que ninguém conciliou.

        Não afeta o saldo — mas é trabalho pendente, e costuma ser a
        razão de alguém achar que a conciliação está feita quando não
        está.
        """
        pendentes = [l for l in lancamentos if not l["conciliado"]]
        if not pendentes:
            return []
        total = round(sum(l["valor"] for l in pendentes), 2)
        return [{
            "tipo": "nao_conciliado",
            "gravidade": "media",
            "titulo": _("%s lançamento(s) do período sem conciliação")
            % len(pendentes),
            "data": str(pendentes[0]["data"]),
            "descricao": _("Somam %s") % total,
            "valor": total,
            "hipotese": _(
                "A conciliação não foi concluída, ou foi feita fora do "
                "Odoo."),
            "acao": _(
                "Abra a conciliação bancária e conclua — o saldo pode "
                "estar certo e o trabalho, incompleto."),
        }]

    def _hipotese(self, transacao):
        """Palpite sobre a natureza de uma transação sem par.

        Baseado no texto do extrato. É palpite mesmo, e a redação diz
        isso: sugerir com certeza o que se está adivinhando faria alguém
        lançar errado com confiança.
        """
        texto = (transacao.get("descricao") or "").upper()
        valor = float(transacao.get("valor") or 0)

        padroes = [
            (("TARIFA", "TAR ", "CESTA", "MANUTEN", "PACOTE"),
             _("A descrição sugere tarifa bancária.")),
            (("JUROS", "IOF", "ENCARGO", "MULTA"),
             _("A descrição sugere encargo ou juros.")),
            (("PIX",),
             _("Transferência PIX.")),
            (("TED", "DOC", "TRANSFER"),
             _("Transferência entre contas.")),
            (("SALARIO", "FOLHA", "FGTS", "INSS", "PAGAMENTO FUNC"),
             _("A descrição sugere folha de pagamento.")),
            (("ESTORNO", "DEVOLUC", "CANCELA"),
             _("A descrição sugere estorno de um movimento anterior.")),
            (("APLICA", "RESGATE", "CDB", "POUPAN"),
             _("Movimentação de aplicação financeira.")),
        ]
        for chaves, texto_hipotese in padroes:
            if any(c in texto for c in chaves):
                return texto_hipotese

        return (_("Entrada não identificada.") if valor > 0
                else _("Saída não identificada."))

    # ------------------------------------------------------------------
    # Resumo
    # ------------------------------------------------------------------
    def _resumo(self, saldos, achados):
        """Leitura em português do que foi encontrado.

        O objetivo é que quem lê saiba o que fazer sem precisar
        interpretar os números.
        """
        if saldos["fecha"] and not achados:
            return _(
                "O saldo do extrato bate com o contábil e não há "
                "divergência no período. A conciliação está correta.")

        partes = []
        if saldos["fecha"]:
            partes.append(_(
                "O saldo BATE (%(banco).2f), mas há pontos a conferir no "
                "período."
            ) % {"banco": saldos["banco"]})
        else:
            partes.append(_(
                "Diferença de %(dif).2f entre o extrato (%(banco).2f) e o "
                "contábil (%(contabil).2f) em %(data)s."
            ) % {
                "dif": saldos["diferenca"],
                "banco": saldos["banco"],
                "contabil": saldos["contabil"],
                "data": saldos["data_referencia"],
            })

        por_tipo = defaultdict(int)
        soma_alta = 0.0
        for achado in achados:
            por_tipo[achado["tipo"]] += 1
            if achado["gravidade"] == "alta":
                soma_alta += abs(achado.get("valor") or 0)

        rotulos = {
            "falta_lancar": _("no extrato sem lançamento"),
            "sem_extrato": _("lançado sem correspondente no extrato"),
            "duplicidade": _("possíveis duplicidades"),
            "data_distante": _("com data distante"),
            "nao_conciliado": _("sem conciliação"),
        }
        detalhes = ["%s %s" % (qtd, rotulos.get(tipo, tipo))
                    for tipo, qtd in sorted(por_tipo.items())]
        if detalhes:
            partes.append(_("Encontrado: %s.") % "; ".join(detalhes))

        if not saldos["fecha"] and soma_alta:
            if abs(abs(saldos["diferenca"]) - soma_alta) <= TOLERANCIA:
                partes.append(_(
                    "A soma das divergências explica exatamente a "
                    "diferença de saldo."))
            else:
                partes.append(_(
                    "As divergências somam %(soma).2f, o que NÃO explica "
                    "a diferença de %(dif).2f — provavelmente há algo "
                    "fora do período do extrato."
                ) % {"soma": soma_alta,
                     "dif": abs(saldos["diferenca"])})

        return " ".join(partes)
