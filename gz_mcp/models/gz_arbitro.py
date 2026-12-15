# -*- coding: utf-8 -*-
"""O arbitrador: uma resposta a partir de todas as fontes.

O PROBLEMA QUE RESOLVE
======================
O motor cresceu por sessões, e cada uma acrescentou uma fonte:

  `gz.conciliacao.memoria`   assinatura do extrato → conta
  `gz.conta.memoria`         fornecedor + item → conta
  `gz.codigo.servico.conta`  NCM ou código de serviço → conta
  `account.reconcile.model`  regra declarada → contrapartida
  `gz.nfe.parcela`           parcela de nota pendente → lançar a nota
  títulos em aberto          o caminho normal

Elas não conversavam. O `conciliar_sugerir` consultava umas; o
`_gz_sugerir_conta_linha`, outras; e o wizard mostrava tudo em blocos
separados, deixando a escolha para o operador — ou, pior, para a tela.

Escolher qual mostrar é decisão de NEGÓCIO, não de apresentação. Aqui
ela acontece uma vez, com peso explícito, e o resultado carrega a razão.

A ORDEM DOS PESOS
=================
Do mais específico ao mais genérico, e do que não erra ao que estima:

  100  título em aberto que casa           é o fato, não palpite
   95  transferência entre empresas        o dinheiro não saiu do grupo
   90  parcela de nota pendente            documento existe; lance-o
   85  funcionário identificado            salário baixa passivo, não despesa
   80  regra declarada                     alguém decidiu isto
   70  memória por NCM                     o que a mercadoria É
   60  memória por fornecedor + item       o que esta casa fez
   50  memória por assinatura              o que esta descrição virou
   40  memória por fornecedor              o fornecedor costuma ir para

Duas fontes concordando somam 10 ao peso da mais alta, até 100. Isso é
o "verde" da Fase 2: quando NCM e histórico apontam a mesma conta, a
confiança é maior que a de qualquer uma sozinha.

NUNCA DECIDE
============
Devolve `acao`, `confianca` e `razao`. Quem aplica é o operador — ou a
Fase 2, com um clique, para o que estiver acima de 90.
"""
import logging
import re

from odoo import _, api, models

_logger = logging.getLogger(__name__)

PESO = {
    "titulo": 100,
    # Fatura em RASCUNHO: 96, entre o título postado (100) e a
    # transferência (95).
    #
    # É quase tão bom quanto o título — o documento existe, o valor
    # confere, o fornecedor está identificado. Só falta alguém
    # confirmar. E confirmar é o que o cron de rascunho deixou para o
    # humano de propósito: nota traz imposto, vencimento e rateio.
    #
    # Não pode ser 100 porque a AÇÃO é outra: título postado concilia
    # com um clique; rascunho precisa ser conferido e postado antes —
    # `reconcile()` recusa lançamento em rascunho.
    "fatura_rascunho": 96,
    "transferencia": 95,
    "parcela": 90,
    "funcionario": 85,
    "regra": 80,
    "ncm": 70,
    "memoria_item": 60,
    "memoria_assinatura": 50,
    "memoria_fornecedor": 40,
}

# Reconhecidos pelo texto, sem depender de cadastro. São os que se
# repetem em todo extrato e cuja conta nunca muda.
PADROES_FIXOS = [
    ("rendimento", r"(?i)rendimento\s+l.quido|remunera..o\s+de\s+aplica|"
                   r"cdb\s+resgate|aplica..o\s+autom"),
    ("cheque_emitido", r"(?i)cheque\s+emitido|cheque\s+debitado|"
                       r"cheque\s+compensado"),
    ("cheque_devolvido", r"(?i)cheque\s+devolvid|devolu..o\s+de\s+cheque"),
]


class AiToolArbitro(models.Model):
    _inherit = "ai.tool"

    # ------------------------------------------------------------------
    def _gz_arbitrar(self, linha):
        """A melhor sugestão para uma linha de extrato.

        :returns: dict com `acao`, `confianca` (0-100), `razao`,
            `alternativas` e os ids necessários para aplicar.
        """
        linha.ensure_one()
        # O sugeridor é caro (varre títulos e parcelas) e duas fontes
        # precisam dele. Uma chamada, resultado compartilhado.
        try:
            sugerido = self._gz_conciliar_sugerir(
                {"statement_line_id": linha.id})
        except Exception as exc:  # noqa: BLE001
            _logger.warning("Arbitragem da linha %s: sugeridor falhou: %s",
                            linha.id, str(exc)[:120])
            sugerido = {}

        fontes = []
        for coleta in (self._gz_fonte_titulo,
                       self._gz_fonte_fatura_rascunho,
                       self._gz_fonte_transferencia,
                       self._gz_fonte_parcela, self._gz_fonte_funcionario,
                       self._gz_fonte_regra, self._gz_fonte_memorias,
                       self._gz_fonte_padrao_fixo):
            try:
                fontes.extend(coleta(linha, sugerido) or [])
            except Exception as exc:  # noqa: BLE001
                # Uma fonte que falha não pode calar as outras. O
                # operador prefere três sugestões a nenhuma porque a
                # quarta quebrou.
                #
                # `getattr(coleta, "__name__", ...)` e não
                # `coleta.__name__`: nem todo chamável tem esse
                # atributo — método decorado, functools.partial, mock de
                # teste. Ler direto levantava AttributeError DENTRO do
                # except, e a exceção original escapava junto: a
                # proteção que existe para não calar as fontes era
                # exatamente o que as calava.
                _logger.warning(
                    "Arbitragem da linha %s: fonte %s falhou: %s",
                    linha.id,
                    getattr(coleta, "__name__", repr(coleta)[:60]),
                    str(exc)[:120])

        if not fontes:
            return {
                "acao": "nenhuma",
                "confianca": 0,
                "razao": _(
                    "Nenhuma fonte reconhece esta linha. Resolva "
                    "manualmente — a escolha vira memória e a próxima "
                    "linha igual já vem sugerida."),
                "alternativas": [],
            }

        # Convergência: fontes diferentes apontando o MESMO destino
        # valem mais que a melhor delas sozinha.
        por_destino = {}
        for f in fontes:
            chave = (f.get("acao"), f.get("account_id"),
                     f.get("move_line_id"), f.get("parcela_id"))
            por_destino.setdefault(chave, []).append(f)

        melhor = None
        for chave, grupo in por_destino.items():
            base = max(g["peso"] for g in grupo)
            bonus = 10 * (len(grupo) - 1)
            score = min(100, base + bonus)
            cand = dict(max(grupo, key=lambda g: g["peso"]))
            cand["confianca"] = score
            if len(grupo) > 1:
                cand["razao"] = _("%(r)s — e mais %(n)s fonte(s) "
                                  "concordam.") % {
                    "r": cand["razao"], "n": len(grupo) - 1}
            if melhor is None or score > melhor["confianca"]:
                melhor = cand

        outras = sorted(
            (f for f in fontes if f is not melhor),
            key=lambda f: -f["peso"])[:4]
        melhor["alternativas"] = [
            {"acao": o["acao"], "razao": o["razao"], "peso": o["peso"]}
            for o in outras]
        return melhor

    # ---- fontes ------------------------------------------------------

    def _gz_fonte_titulo(self, linha, sugerido=None):
        dados = sugerido or {}
        saida = []
        for s in (dados.get("sugestoes") or [])[:3]:
            # A pontuação do sugeridor (0-1) modula o peso: candidato
            # fraco não deve virar sugestão de confiança máxima só por
            # ser título.
            fator = float(s.get("pontuacao") or s.get("score") or 1.0)
            saida.append({
                "acao": "titulo",
                "peso": int(PESO["titulo"] * min(1.0, max(0.3, fator))),
                "move_line_id": s.get("move_line_id"),
                "razao": _("Título em aberto: %(doc)s, %(parc)s") % {
                    "doc": s.get("documento") or "",
                    "parc": s.get("parceiro") or ""},
            })
        return saida

    def _gz_fonte_fatura_rascunho(self, linha, sugerido=None):
        """Fatura em RASCUNHO cujo valor casa com a linha.

        O cron `_cron_lancar_rascunho` cria fatura provisória para cada
        nota recebida a partir da data configurada. Essa fatura não
        aparece em `conciliar_sugerir` — ele busca só lançamentos
        POSTADOS, porque é contra eles que se concilia.

        Sem esta fonte, o rascunho existiria e a conciliação diria "não
        localizei nada", mandando o operador lançar a nota de novo — e
        criando fatura duplicada.

        A ordem que isto estabelece, e que é a certa:
          1. título postado        → casar, um clique
          2. fatura em rascunho    → conferir, confirmar, concilia só
          3. nota sem fatura       → lançar a nota (o que existia)

        A três é FALLBACK: nota anterior à data de corte, ou aquela em
        que o cron falhou.
        """
        if linha.amount >= 0:
            tipos = ("out_invoice", "out_refund")
        else:
            tipos = ("in_invoice", "in_refund")

        alvo = abs(float(linha.amount))
        dominio = [
            ("company_id", "=", linha.company_id.id),
            ("state", "=", "draft"),
            ("move_type", "in", tipos),
            ("amount_total", ">=", alvo - 0.50),
            ("amount_total", "<=", alvo + 0.50),
        ]
        if linha.partner_id:
            dominio.append(("partner_id", "=", linha.partner_id.id))

        rascunhos = self.env["account.move"].sudo().search(
            dominio, order="invoice_date desc", limit=3)
        if not rascunhos:
            return []

        return [{
            "acao": "confirmar_fatura",
            "peso": PESO["fatura_rascunho"],
            "move_id": f.id,
            "partner_id": f.partner_id.id,
            "razao": _(
                "Fatura em rascunho: %(ref)s de %(parc)s, R$ %(v).2f. "
                "Confira e confirme — ao postar, ela concilia com esta "
                "linha sozinha."
            ) % {"ref": f.ref or f.name or "",
                 "parc": (f.partner_id.display_name or "")[:34],
                 "v": f.amount_total},
        } for f in rascunhos]

    def _gz_fonte_parcela(self, linha, sugerido=None):
        """FALLBACK: nota que ainda não virou fatura.

        Nota anterior à data de corte, ou aquela em que o cron de
        rascunho falhou. Quando a fatura existe, a fonte acima vence —
        e evita lançar a mesma nota duas vezes.
        """
        dados = sugerido or {}
        return [{
            "acao": "lancar_nota",
            "peso": PESO["parcela"],
            "parcela_id": n.get("parcela_id"),
            "nfe_recebida_id": n.get("nfe_recebida_id"),
            "razao": _(
                "NF %(nota)s de %(emit)s tem parcela de R$ %(v).2f "
                "vencendo em %(venc)s. Lance a nota — a competência é "
                "dela, não do pagamento.") % {
                    "nota": n.get("nota"), "emit": (n.get("emitente") or "")[:30],
                    "v": n.get("valor") or 0, "venc": n.get("vencimento") or "?"},
        } for n in (dados.get("notas_pendentes") or [])[:2]]

    def _gz_fonte_transferencia(self, linha, sugerido=None):
        """A linha par em outra empresa do grupo.

        Transferência não é despesa nem receita: o dinheiro mudou de
        conta. Tratar como despesa faz o resultado de uma empresa
        afundar e o da outra inflar, sem que nada tenha acontecido.
        """
        ref = (linha.payment_ref or "").upper()
        empresas = self.env["res.company"].sudo().search([])
        docs = {"".join(c for c in (e.vat or "") if c.isdigit()): e
                for e in empresas if e.vat}
        citada = None
        for doc, emp in docs.items():
            if doc and doc in ref:
                citada = emp
                break
        if not citada:
            for emp in empresas:
                primeiro = (emp.name or "").split()[0].upper()
                if len(primeiro) >= 5 and primeiro in ref:
                    citada = emp
                    break
        if not citada:
            return []

        # A linha do outro lado: valor oposto, na EMPRESA CITADA, e
        # que também cite uma empresa do grupo no histórico.
        #
        # A primeira versão buscava qualquer linha de qualquer outra
        # empresa com valor oposto no mesmo dia. Um PIX de R$ 500 pago
        # em Içara e um de R$ 500 recebido de CLIENTE em Imbituba no
        # mesmo dia viravam "par" — e o clique lançaria transferência
        # onde havia venda. Três restrições novas:
        #
        #   * empresa do par = a citada no histórico, não "qualquer";
        #   * o histórico do par também cita empresa do grupo (o
        #     Santander escreve o nome do remetente nos dois lados);
        #   * janela de D+1, porque TED entre bancos compensa no dia
        #     seguinte — mas não mais que isso.
        from datetime import timedelta as _td
        Linha = self.env["account.bank.statement.line"].sudo()
        candidatas = Linha.search([
            ("company_id", "=", citada.id),
            ("is_reconciled", "=", False),
            # Faixa e não igualdade: `=` com float em domínio SQL
            # compara a representação binária, e 7000.00 gravado por
            # caminhos diferentes pode não bater bit a bit. Um centavo
            # de folga não introduz falso positivo — transferência tem
            # o valor exato dos dois lados — e elimina a fragilidade.
            ("amount", ">=", -linha.amount - 0.01),
            ("amount", "<=", -linha.amount + 0.01),
            ("date", ">=", linha.date - _td(days=1)),
            ("date", "<=", linha.date + _td(days=1)),
        ], limit=5)
        nomes_grupo = [(e.name or "").split()[0].upper()
                       for e in empresas if e.name]
        par = candidatas.filtered(
            lambda c: any(d and d in (c.payment_ref or "").upper()
                          for d in docs)
            or any(n and len(n) >= 5 and n in (c.payment_ref or "").upper()
                   for n in nomes_grupo))[:1]
        # A transferência JÁ LANÇADA, esperando esta linha.
        #
        # Quando o operador transfere pela linha de Içara e só depois
        # importa o extrato de Imbituba, o lançamento já existe — e a
        # linha nova tem que casar com ele, não lançar de novo. Sem
        # isto, a transferência seria feita duas vezes e o dinheiro
        # apareceria em dobro nas duas empresas.
        # `AML` e não `Linha`: `Linha` já é a statement.line acima, e
        # reatribuir dentro do mesmo método é o tipo de coisa que passa
        # despercebida numa leitura e quebra na edição seguinte.
        AML = self.env["account.move.line"].sudo()
        ja_lancada = AML.search([
            ("company_id", "=", linha.company_id.id),
            ("account_id", "=", linha.journal_id.default_account_id.id),
            ("reconciled", "=", False),
            ("parent_state", "=", "posted"),
            ("balance", ">=", float(linha.amount) - 0.01),
            ("balance", "<=", float(linha.amount) + 0.01),
            ("date", ">=", linha.date - _td(days=1)),
            ("date", "<=", linha.date + _td(days=1)),
        ], limit=1)
        if ja_lancada:
            return [{
                "acao": "titulo",
                "peso": PESO["titulo"],
                "move_line_id": ja_lancada.id,
                "razao": _(
                    "Transferência com %(emp)s JÁ LANÇADA (%(doc)s). "
                    "Esta linha é o outro lado — casar, não lançar de "
                    "novo."
                ) % {"emp": citada.name,
                     "doc": ja_lancada.move_id.name or ""},
            }]

        return [{
            "acao": "transferencia",
            "peso": PESO["transferencia"] if par else PESO["transferencia"] - 15,
            "linha_par_id": par.id if par else False,
            "empresa_par_id": citada.id,
            "razao": _("Transferência com %(emp)s%(par)s. Não é despesa "
                       "nem receita — o dinheiro mudou de conta.") % {
                "emp": citada.name,
                "par": _(" — a linha do outro lado está no extrato")
                       if par else _(" — o outro lado ainda não foi importado")},
        }]

    def _gz_fonte_funcionario(self, linha, sugerido=None):
        """Contraparte ligada a um funcionário — CLT ou PJ.

        A distinção é contábil, não conveniência:

        **CLT** — o PIX baixa "Salários a Pagar", passivo que a folha
        criou. Lançar como despesa direta coloca o custo no mês do
        PAGAMENTO, não no da competência, e desloca o resultado.

        **PJ** — não há folha. O prestador emite nota pela empresa dele,
        e o pagamento é a fornecedor: baixa "Fornecedores" se a nota já
        foi lançada, ou vai para serviços de terceiros. E tem retenção
        própria — ISS, e conforme o serviço, IRRF e INSS.

        Chegar ao funcionário por dois caminhos:
          * o parceiro é o CONTATO da pessoa (`work_contact_id`) — é o
            caso do CLT, que recebe em conta própria;
          * o parceiro é a EMPRESA do prestador (`gz_pj_partner_id`) —
            é o caso do PJ, e o PIX vai para o CNPJ dela.

        Não adivinha pelo nome sem cadastro: homônimo virando
        funcionário é pior que nenhuma sugestão.
        """
        if "hr.employee" not in self.env or linha.amount >= 0:
            return []
        # Só o parceiro JÁ gravado. A importação já rodou
        # `_gz_adivinhar_parceiro` — quatro buscas — e gravou o que
        # achou. Se `partner_id` está vazio é porque não achou, e
        # tentar de novo aqui é repetir as quatro buscas para o mesmo
        # resultado, em cada linha da fila.
        partner = linha.partner_id
        if not partner:
            return []

        Emp = self.env["hr.employee"].sudo()
        campos = Emp._fields
        contato = ("work_contact_id" if "work_contact_id" in campos
                   else "address_home_id")

        # PJ primeiro: se o parceiro é a EMPRESA de um prestador, é
        # pagamento a fornecedor, e isso manda mais que qualquer
        # semelhança de nome.
        func = pj = None
        if "gz_pj_partner_id" in campos:
            pj = Emp.search([("gz_pj_partner_id", "=", partner.id)], limit=1)
        if pj:
            func, vinculo = pj, "pj"
        else:
            func = Emp.search([(contato, "=", partner.id)], limit=1)
            if not func:
                return []
            vinculo = (func.gz_vinculo if "gz_vinculo" in campos
                       else None) or "clt"

        if vinculo == "pj":
            conta = self._gz_conta_servicos_pj(linha.company_id)
            razao = _(
                "%(emp)s é a empresa de %(nome)s, prestador PJ. É "
                "pagamento a FORNECEDOR — se a nota de serviço já foi "
                "lançada, concilie contra o título dela; senão, lance "
                "a nota. Atenção às retenções de ISS e IRRF."
            ) % {"emp": partner.name, "nome": func.name}
        else:
            conta = self._gz_conta_salarios(linha.company_id)
            razao = _(
                "%(nome)s é funcionário CLT. O pagamento baixa "
                "%(conta)s — o custo pertence ao mês da competência, "
                "não ao do pagamento."
            ) % {"nome": func.name,
                 "conta": conta.display_name if conta
                          else _("a conta de salários a pagar")}

        return [{
            "acao": "conta",
            "peso": PESO["funcionario"],
            "account_id": conta.id if conta else False,
            "partner_id": partner.id,
            "employee_id": func.id,
            "vinculo": vinculo,
            "razao": razao,
        }]

    @api.model
    def _gz_conta_servicos_pj(self, company):
        """Conta de serviços de terceiros pessoa jurídica.

        Separada de salários porque a natureza é outra: PJ não tem
        folha, tem nota. E separada de "fornecedores" genérico porque
        serviço de prestador recorrente merece linha própria no
        resultado — é o segundo maior custo de uma clínica depois da
        folha.
        """
        Conta = self.env["account.account"].sudo().with_company(company)
        for dominio in (
                [("name", "ilike", "servi.os%pessoa jur")],
                [("name", "ilike", "servi.os%terceiro")],
                [("name", "ilike", "servi.os%prestad")],
                [("name", "ilike", "honor.rio")]):
            achada = Conta.search(
                dominio + [("account_type", "in",
                            ("expense", "expense_direct_cost"))], limit=1)
            if achada:
                return achada
        return Conta.browse()

    @api.model
    def _gz_conta_salarios(self, company):
        """A conta de salários a pagar da empresa.

        Procura por código e por nome, nessa ordem — plano de contas
        brasileiro costuma ter "2.01.01.01 Salários a Pagar", mas o
        código varia entre planos.
        """
        Conta = self.env["account.account"].sudo().with_company(company)
        for dominio in (
                [("code", "=like", "2.01.01.01%")],
                [("name", "ilike", "sal.rio%pagar")],
                [("name", "ilike", "obriga..es%trabalhista")]):
            achada = Conta.search(
                dominio + [("account_type", "=", "liability_current")],
                limit=1)
            if achada:
                return achada
        return Conta.browse()

    def _gz_fonte_regra(self, linha, sugerido=None):
        # `_gz_regra_configurada` devolve DICIONÁRIO, não recordset —
        # com 'nome', 'conta_id' e 'orientacao'.
        regra = self._gz_regra_configurada(linha)
        if not regra or not regra.get("conta_id"):
            return []
        return [{
            "acao": "conta",
            "peso": PESO["regra"],
            "account_id": regra["conta_id"],
            "razao": _("Regra cadastrada: %s") % regra.get("nome", ""),
        }]

    def _gz_fonte_padrao_fixo(self, linha, sugerido=None):
        """Rendimento, cheque — o que se repete e a conta nunca muda."""
        ref = linha.payment_ref or ""
        saida = []
        for nome, padrao in PADROES_FIXOS:
            if not re.search(padrao, ref):
                continue
            conta = self._gz_conta_padrao_fixo(nome, linha.company_id)
            if not conta:
                continue
            saida.append({
                "acao": "conta",
                "peso": PESO["regra"] - 5,
                "account_id": conta.id,
                "razao": {
                    "rendimento": _("Rendimento de aplicação — receita "
                                    "financeira."),
                    "cheque_emitido": _("Cheque emitido — baixa a conta "
                                        "de cheques a compensar."),
                    "cheque_devolvido": _("Cheque devolvido — o título "
                                          "do cliente volta a ficar em "
                                          "aberto."),
                }[nome],
            })
        return saida

    @api.model
    def _gz_conta_padrao_fixo(self, nome, company):
        Conta = self.env["account.account"].sudo().with_company(company)
        mapa = {
            "rendimento": ([("name", "ilike", "receita%financeir")],
                           "income_other"),
            "cheque_emitido": ([("name", "ilike", "cheques emitidos%")],
                               "liability_current"),
            "cheque_devolvido": ([("name", "ilike", "cheques a compensar")],
                                 "asset_current"),
        }
        dominio, tipo = mapa[nome]
        return Conta.search(dominio + [("account_type", "=", tipo)], limit=1)

    def _gz_fonte_memorias(self, linha, sugerido=None):
        """As três memórias, cada uma com seu peso."""
        saida = []
        # `env` não é dicionário: `in` verifica o registry, `.get` não
        # existe. E o método é `gz_consultar`, não `gz_sugerir`.
        if "gz.conciliacao.memoria" in self.env:
            m = self.env["gz.conciliacao.memoria"].sudo().gz_consultar(
                linha.payment_ref, company=linha.company_id)
            if m and m.account_id:
                saida.append({
                    "acao": "conta",
                    "peso": PESO["memoria_assinatura"],
                    "account_id": m.account_id.id,
                    "razao": _("Descrição igual foi lançada assim "
                               "%s vez(es).") % m.ocorrencias,
                })

        conta_sug = self._gz_sugerir_conta_linha(
            partner=linha.partner_id, descricao=linha.payment_ref,
            company=linha.company_id,
            move_type="in_invoice" if linha.amount < 0 else "out_invoice")
        for f in (conta_sug.get("sugestoes") or []):
            saida.append({
                "acao": "conta",
                "peso": (PESO["ncm"] if f["origem"] == "fiscal"
                         else PESO["memoria_item"]),
                "account_id": f["account_id"],
                "razao": f["razao"],
            })
        return saida
