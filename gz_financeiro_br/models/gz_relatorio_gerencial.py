# -*- coding: utf-8 -*-
"""Motor único da DRE gerencial e do Caminho do Dinheiro (21/09/2026).

UM MOTOR, DUAS PORTAS
=====================
A tela (`gz.relatorio.gerencial.wizard`) e a ferramenta MCP
(`relatorio_gerencial`) chamam os MESMOS métodos deste modelo. Duas
lógicas divergem com o tempo; uma não tem com quem divergir.

AS TRÊS PERGUNTAS
=================
A contabilidade fiscal continua sendo da contabilidade. Este motor
responde o que o dono precisa: dá margem, tem lucro, onde está o maior
custo — e para onde foi o dinheiro.

DE ONDE VEM A CATEGORIA DE CADA LINHA (precedência)
===================================================
1. Produto na linha  → sigla da categoria "[SIGLA] Nome"
2. Sem produto       → `account.account.gz_sigla_gerencial` (por código)
3. Nenhum dos dois   → "Não classificado", com valor, quantidade e
                        drill-down. NUNCA descartado em silêncio.

ARMADILHAS QUE ESTE CÓDIGO RESPEITA (todas já produziram número errado)
=====================================================================
* `code` da conta é dependente de empresa no Odoo 19 (`code_store`):
  toda busca por código roda em laço por empresa, com `with_company`.
* Saldo inicial é ACUMULADO: tudo antes da data de início, sem filtro.
* `999999` é contrapartida de abertura e de obrigações anteriores ao
  corte: fora da DRE e fora da ponte (entra como abertura de saldo).
* Totais saem daqui, nunca do rodapé de lista da tela.
"""
import json
import logging
import re
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

_logger = logging.getLogger(__name__)

RE_SIGLA = re.compile(r"^\s*\[([A-Z]+)\]")

#: Estrutura da DRE gerencial: (chave, rótulo, tipo). "cat" soma uma
#: sigla; "sub" é subtotal das chaves anteriores indicadas.
ESTRUTURA_DRE = [
    ("REC", "Receita de serviços", "cat"),
    ("DED", "(−) Impostos sobre a receita", "cat"),
    ("=RL", "= Receita líquida", ("REC", "DED")),
    ("REDE", "(−) Rede credenciada", "cat"),
    ("MAT", "(−) Material clínico", "cat"),
    ("=MC", "= Margem de contribuição", ("REC", "DED", "REDE", "MAT")),
    ("CLT", "(−) Pessoal CLT", "cat"),
    ("PLAB", "(−) Pró-labore e remuneração fora da folha", "cat"),
    ("OCUP", "(−) Ocupação e utilidades", "cat"),
    ("TERC", "(−) Serviços de terceiros", "cat"),
    ("MANUT", "(−) Manutenção e conservação", "cat"),
    ("VEIC", "(−) Veículos e deslocamento", "cat"),
    ("MKT", "(−) Marketing e relacionamento", "cat"),
    ("ADM", "(−) Administrativas gerais", "cat"),
    ("CONT", "(−) Contingências e penalidades", "cat"),
    ("=RO", "= Resultado operacional",
     ("REC", "DED", "REDE", "MAT", "CLT", "PLAB", "OCUP", "TERC",
      "MANUT", "VEIC", "MKT", "ADM", "CONT")),
    ("FIN", "± Resultado financeiro", "cat"),
    ("NOP", "± Resultado não operacional", "cat"),
    ("IRCS", "(−) Tributos sobre o lucro", "cat"),
    ("NC", "± Não classificado", "cat"),
    ("=RP", "= Resultado do período", None),  # soma de tudo
]
SIGLAS_DRE = {k for k, _l, t in ESTRUTURA_DRE if t == "cat"}
SIGLAS_CUSTO = ("REDE", "MAT", "CLT", "PLAB", "OCUP", "TERC", "MANUT",
                "VEIC", "MKT", "ADM", "CONT")

#: Cascata do Caminho do Dinheiro.
OPERACAO = ("REC", "REDE", "MAT", "CLT", "PLAB", "OCUP", "TERC", "MANUT",
            "VEIC", "MKT", "ADM", "CONT", "FIN", "NOP", "ABERTO")
ROTULO = {
    "REC": "+ Receita recebida", "REDE": "− Rede credenciada paga",
    "MAT": "− Material clínico pago", "CLT": "− Pessoal CLT pago",
    "PLAB": "− Pró-labore e remuneração fora da folha",
    "OCUP": "− Ocupação e utilidades", "TERC": "− Serviços de terceiros",
    "MANUT": "− Manutenção e conservação",
    "VEIC": "− Veículos e deslocamento",
    "MKT": "− Marketing e relacionamento", "ADM": "− Administrativas gerais",
    "CONT": "− Contingências e penalidades", "FIN": "± Financeiro",
    "NOP": "± Não operacional",
    # 01/10/2026: pagamento a fornecedor (ou recebimento de cliente) que
    # SAIU (ou entrou) do banco, mas ainda não está conciliado com a nota.
    # É caixa da operação; como não está na DRE, aparece na ponte
    # "competência x caixa" — e o saldo continua fechando.
    "ABERTO": "± Pagamentos e recebimentos sem documento conciliado",
    "TRIB": "− Tributos e obrigações pagos", "INV": "− Investimentos",
    "SOC": "± Sócio — retiradas e aportes",
    "MUT": "± Mútuos — entradas e saídas",
    "FINAN": "± Financiamentos e antecipações",
    "TRF": "± Transferências entre estabelecimentos",
    "PROPRIA": "± Transferências entre contas próprias",
    "SEM_EXTRATO": "± Movimento contábil sem extrato",
    # 09/10/2026 — degraus que tiraram valor do "não classificado":
    # IMPL (A3): implantação de saldo casada com o extrato. Fica logo
    #   abaixo do saldo inicial, fora da operação.
    # EST (A5): pagamento e o seu estorno, os dois no banco. Soma zero
    #   quando os dois caem no período.
    # CONC (A1/A12): passou pelo banco, mas a contrapartida está parada
    #   numa conta de passagem (transitória do diário, pagamentos ou
    #   recebimentos pendentes, trânsito) sem conciliação.
    "IMPL": "± Implantação de saldo casada com o extrato",
    "EST": "± Pagamentos estornados (pagamento e estorno)",
    "CONC": "± No extrato, aguardando conciliação",
    "NC": "± Não classificado",
}
NAO_OPERACAO = ("TRIB", "INV", "SOC", "MUT", "FINAN", "TRF", "PROPRIA",
                "EST", "SEM_EXTRATO", "CONC", "NC")
#: A13 (09/10/2026): conta de resultado é dita pelo TIPO, não pelo prefixo
#: do código — o prefixo "3" divergia da DRE contábil e do balancete
#: sempre que uma conta de resultado nascia fora dele.
TIPOS_RESULTADO = ("income", "income_other", "expense",
                   "expense_depreciation", "expense_direct_cost")
#: A4: janela para achar a outra perna da transferência na empresa irmã.
DIAS_PAR_TRF = 5
#: Siglas de resultado que, pagas em caixa, são tributo.
PARA_TRIB = ("DED", "IRCS")

PARAM_PADRAO = {
    # 09/10/2026 (A1): as contas de passagem vêm do PRÓPRIO Odoo (ver
    # `_contas_passagem_odoo`). Este parâmetro ficou só para acrescentar
    # alguma conta que o Odoo não saiba dizer — vazio por padrão. A lista
    # fixa de códigos antiga esquecia toda conta que não estivesse nela.
    "gz_fin.contas_passagem": "",
    "gz_fin.contas_pago_maior": "1.01.02.03.93",
    "gz_fin.diario_folha": "ROL",
    "gz_fin.prefixo_resultado": "3",
    "gz_fin.conta_abertura": "999999",
    # Regra 2 do Caminho (01/10/2026): degrau pela CONTA, por prefixo de
    # código (nunca id: as contas de mútuo têm id diferente por empresa).
    "gz_fin.contas_sigla_caixa":
        "1.01.01.12.00=TRF,1.01.02.03.92=MUT,1.02.01.01.03=MUT,"
        "2.01.01.17.03=MUT,2.02.01.11.03=MUT,2.03.04.01.02=SOC,1.02.03=INV",
}


class GzRelatorioGerencial(models.AbstractModel):
    _name = "gz.relatorio.gerencial"
    _description = "Motor da DRE gerencial e do Caminho do Dinheiro"

    # ── utilidades ──────────────────────────────────────────────────
    def _param(self, chave):
        return self.env["ir.config_parameter"].sudo().get_param(
            chave, PARAM_PADRAO[chave])

    def _lista(self, chave):
        return [p.strip() for p in self._param(chave).split(",") if p.strip()]

    def _contas_por_prefixo(self, empresa, prefixos):
        """Contas cujo código começa pelos prefixos, NESTA empresa."""
        if not prefixos:
            return self.env["account.account"]
        dom = ["|"] * (len(prefixos) - 1) + [
            ("code", "=like", p + "%") for p in prefixos]
        return self.env["account.account"].sudo().with_company(
            empresa).with_context(active_test=False).search(dom)

    def _contas_resultado(self, empresa):
        """Contas de resultado desta empresa, pelo TIPO (A13)."""
        return self.env["account.account"].sudo().with_company(
            empresa).with_context(active_test=False).search(
                [("account_type", "in", TIPOS_RESULTADO)])

    def _gz_conferir_empresas(self, empresa_ids):
        """A10 (09/10/2026): os métodos públicos leem em sudo(). Por RPC,
        qualquer usuário interno lia qualquer empresa passando o id. Agora
        só as empresas do próprio usuário — o superusuário (rotinas,
        testes, servidor) segue livre."""
        empresas = self.env["res.company"].sudo().browse(
            [int(i) for i in (empresa_ids or [])]).exists()
        if self.env.su or self.env.is_superuser():
            return empresas
        negadas = empresas - self.env.user.company_ids
        if negadas:
            raise AccessError(_(
                "Sem acesso às empresas: %s. Peça ao administrador para "
                "liberar a empresa no seu usuário.") % ", ".join(
                    negadas.mapped("name")))
        return empresas

    def _sigla_categoria(self, categ, cache):
        if not categ:
            return None
        if categ.id not in cache:
            m = RE_SIGLA.match(categ.name or "")
            cache[categ.id] = m.group(1) if m else None
        return cache[categ.id]

    def _classificar_linha(self, linha, cache):
        """(sigla, origem) pela precedência produto → conta → NC."""
        sigla = self._sigla_categoria(linha.product_id.categ_id, cache)
        if sigla:
            return sigla, "produto"
        sigla = linha.account_id.gz_sigla_gerencial
        if sigla:
            return sigla, "conta"
        return "NC", "nc"

    @staticmethod
    def _prefixo_produto(produto):
        m = RE_SIGLA.match(produto.name or "") if produto else None
        return m.group(1) if m else None

    @staticmethod
    def _nome_sem_prefixo(produto):
        return RE_SIGLA.sub("", produto.name or "").strip() if produto \
            else _("sem produto")

    # ── DRE gerencial ───────────────────────────────────────────────
    @api.model
    def gz_dre(self, empresa_ids, data_inicio, data_fim):
        """DRE gerencial. Receita +, custo e despesa −, resultado real."""
        empresas = self._gz_conferir_empresas(empresa_ids)
        AML = self.env["account.move.line"].sudo()
        cache = {}
        por_empresa, avisos = {}, []

        for emp in empresas:
            contas = self._contas_resultado(emp)
            abertura = self._contas_por_prefixo(
                emp, [self._param("gz_fin.conta_abertura")])
            linhas = AML.search([
                ("company_id", "=", emp.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", data_inicio), ("date", "<=", data_fim),
                ("account_id", "in", (contas - abertura).ids),
            ])
            tot = defaultdict(float)
            ids = defaultdict(list)
            sub = defaultdict(lambda: defaultdict(float))
            nc_qtd = 0
            for ln in linhas:
                sigla, origem = self._classificar_linha(ln, cache)
                if sigla not in SIGLAS_DRE:
                    # Classificada, mas numa sigla de caixa ([SOC],
                    # [MUT]...) usada em conta de resultado: não some,
                    # vai para NC com a sigla dita.
                    sub["NC"][_("sigla %s em conta de resultado") % sigla] \
                        += -ln.balance
                    sigla = "NC"
                valor = -ln.balance
                tot[sigla] += valor
                ids[sigla].append(ln.id)
                if sigla == "NC":
                    nc_qtd += 1
                    if origem == "nc":
                        # A7: código da conta na empresa do LANÇAMENTO.
                        sub["NC"][self._rotulo_conta(
                            ln, {"empresa": emp})] += valor
                elif sigla == "REC":
                    pref = self._prefixo_produto(ln.product_id)
                    rot = {"RECN": _("com nota fiscal [RECN]"),
                           "RECR": _("com relatório, sem nota [RECR]")}.get(
                        pref, _("sem produto (pela conta)"))
                    sub["REC"][rot] += valor
                elif sigla == "REDE":
                    sub["REDE"][self._nome_sem_prefixo(ln.product_id)] += valor
            por_empresa[emp.id] = {
                "empresa": emp.display_name, "totais": dict(tot),
                "ids": {k: v for k, v in ids.items()},
                "sub": {k: dict(v) for k, v in sub.items()},
                "nc_qtd": nc_qtd,
            }
            avisos += self._avisos_dre(emp, dict(tot), nc_qtd,
                                       data_inicio, data_fim)
            avisos += self._aviso_fora_do_prefixo(emp, linhas)

        return self._montar_dre(por_empresa, avisos, data_inicio, data_fim)

    def _montar_dre(self, por_empresa, avisos, di, df):
        grupo = defaultdict(float)
        grupo_sub = defaultdict(lambda: defaultdict(float))
        grupo_ids = defaultdict(list)
        for d in por_empresa.values():
            for k, v in d["totais"].items():
                grupo[k] += v
            for k, subs in d["sub"].items():
                for s, v in subs.items():
                    grupo_sub[k][s] += v
            for k, v in d["ids"].items():
                grupo_ids[k] += v
        receita = grupo.get("REC", 0.0)

        def valor(totais, chave, tipo):
            if tipo == "cat":
                return totais.get(chave, 0.0)
            if tipo is None:
                return sum(totais.get(s, 0.0) for s in SIGLAS_DRE)
            return sum(totais.get(s, 0.0) for s in tipo)

        linhas = []
        for chave, rotulo, tipo in ESTRUTURA_DRE:
            linha = {
                "chave": chave, "rotulo": rotulo,
                "subtotal": tipo != "cat",
                "por_empresa": {eid: round(valor(d["totais"], chave, tipo), 2)
                                for eid, d in por_empresa.items()},
                "grupo": round(valor(grupo, chave, tipo), 2),
                "ids": grupo_ids.get(chave, []) if tipo == "cat" else [],
            }
            linha["pct_receita"] = (round(linha["grupo"] / receita * 100, 2)
                                    if receita else None)
            if chave in grupo_sub:
                linha["detalhe"] = [
                    {"rotulo": s, "grupo": round(v, 2)}
                    for s, v in sorted(grupo_sub[chave].items(),
                                       key=lambda kv: -abs(kv[1]))]
            if chave == "IRCS" and not linha["grupo"]:
                linha["aviso"] = _(
                    "Sem tributo sobre o lucro no período — a linha fica "
                    "zerada até haver provisão ou conta de IRPJ/CSLL.")
            linhas.append(linha)

        ranking = sorted(
            ({"sigla": s, "rotulo": dict((k, r) for k, r, _t in
                                          ESTRUTURA_DRE)[s],
              "valor": round(grupo.get(s, 0.0), 2),
              "pct_receita": (round(abs(grupo.get(s, 0.0)) / receita * 100, 2)
                              if receita else None)}
             for s in SIGLAS_CUSTO if grupo.get(s)),
            key=lambda x: x["valor"])
        return {
            "relatorio": "dre_gerencial",
            "periodo": {"inicio": str(di), "fim": str(df)},
            "empresas": {eid: d["empresa"] for eid, d in por_empresa.items()},
            "linhas": linhas,
            "maior_custo": ranking,
            "avisos": avisos,
            "respostas": {
                "margem_de_contribuicao": next(
                    l["grupo"] for l in linhas if l["chave"] == "=MC"),
                "resultado_do_periodo": next(
                    l["grupo"] for l in linhas if l["chave"] == "=RP"),
                "maior_custo": ranking[0]["rotulo"] if ranking else None,
            },
        }

    def _aviso_fora_do_prefixo(self, emp, linhas):
        """A13: conta de resultado com movimento e código fora do prefixo
        configurado — entra na DRE (pelo tipo), mas avisa, porque é sinal
        de plano de contas desarrumado."""
        prefixo = self._param("gz_fin.prefixo_resultado")
        fora = linhas.mapped("account_id").with_company(emp).filtered(
            lambda c: not (c.code or "").startswith(prefixo))
        if not fora:
            return []
        return [_("%(e)s: conta(s) de resultado fora do grupo %(p)s, "
                  "incluída(s) pelo tipo: %(c)s.") % {
                      "e": emp.display_name, "p": prefixo,
                      "c": ", ".join(sorted(
                          "%s %s" % (c.code, c.name) for c in fora))}]

    def _avisos_dre(self, emp, tot, nc_qtd, di, df):
        """O que esta DRE ainda não mostra — detecta, avisa, não bloqueia."""
        av = []
        nome = emp.display_name
        Emp = self.env["hr.employee"].sudo()
        if "gz_vinculo" in Emp._fields:
            clts = Emp.search_count([("company_id", "=", emp.id),
                                     ("gz_vinculo", "=", "clt")])
            if clts:
                folha = self.env["account.move"].sudo().search_count([
                    ("company_id", "=", emp.id), ("state", "=", "posted"),
                    ("journal_id.code", "=", self._param("gz_fin.diario_folha")),
                    ("date", ">=", di), ("date", "<=", df)])
                if not folha:
                    av.append(_("%(e)s: %(n)s empregado(s) CLT e nenhuma "
                                "folha lançada no período.") % {
                                    "e": nome, "n": clts})
        regime = emp.gz_regime_tributario
        if regime == "lucro_real" and not tot.get("IRCS"):
            av.append(_("%s: Lucro Real sem tributo sobre o lucro no "
                        "período — o resultado está antes de IRPJ/CSLL.")
                      % nome)
        if regime == "simples":
            das = self._contas_por_prefixo(emp, ["3.01.01.01.02.09"])
            tem = self.env["account.move.line"].sudo().search_count([
                ("company_id", "=", emp.id), ("parent_state", "=", "posted"),
                ("account_id", "in", das.ids),
                ("date", ">=", di), ("date", "<=", df)])
            if not tem:
                av.append(_("%s: Simples sem DAS no período — o resultado "
                            "está antes do imposto.") % nome)
        Nota = self.env.get("gz.nfe.recebida")
        if Nota is not None:
            pend = Nota.sudo().search([
                ("company_id", "=", emp.id),
                ("estado_lancamento", "=", "pendente"),
                ("data_emissao", ">=", di), ("data_emissao", "<=", df)])
            if pend:
                av.append(_("%(e)s: %(q)s nota(s) de fornecedor pendente(s), "
                            "R$ %(v).2f fora da DRE.") % {
                                "e": nome, "q": len(pend),
                                "v": sum(pend.mapped("valor_total"))})
        if nc_qtd:
            av.append(_("%(e)s: %(q)s linha(s) não classificada(s), "
                        "R$ %(v).2f — ver linha 'Não classificado'.") % {
                            "e": nome, "q": nc_qtd,
                            "v": tot.get("NC", 0.0)})
        abertura = self._contas_por_prefixo(
            emp, [self._param("gz_fin.conta_abertura")])
        if self.env["account.move.line"].sudo().search_count([
                ("company_id", "=", emp.id), ("parent_state", "=", "posted"),
                ("account_id", "in", abertura.ids),
                ("date", ">=", di), ("date", "<=", df)]):
            av.append(_("%s: há lançamento na 999999 dentro do período — "
                        "abertura ou obrigação anterior ao corte; fica fora "
                        "da DRE.") % nome)
        return av

    # ── Caminho do Dinheiro ─────────────────────────────────────────
    @api.model
    def gz_caminho(self, empresa_ids, data_inicio, data_fim):
        """Ponte do saldo inicial ao final, pelo método direto.

        Segue cada linha das contas de liquidez até o documento que ela
        quita, pela cadeia de conciliação. O método indireto, a partir
        da DRE, esconderia exatamente o que se quer ver.
        """
        empresas = self._gz_conferir_empresas(empresa_ids)
        por_empresa = {}
        for emp in empresas:
            por_empresa[emp.id] = self._caminho_empresa(
                emp, data_inicio, data_fim)
        return self._montar_caminho(por_empresa, empresa_ids,
                                    data_inicio, data_fim)

    def _caminho_empresa(self, emp, di, df):
        AML = self.env["account.move.line"].sudo()
        Conta = self.env["account.account"].sudo()
        liq = Conta.search([("account_type", "=", "asset_cash")])
        passagem = Conta.search([("account_type", "in",
                                  ("asset_receivable", "liability_payable"))])
        # A1 (09/10/2026): pelo Odoo, não por lista de códigos.
        pendentes, passagem_odoo = self._contas_passagem_odoo(emp, liq)
        passagem |= passagem_odoo
        passagem |= self._contas_por_prefixo(
            emp, self._lista("gz_fin.contas_passagem"))
        pago_maior = self._contas_por_prefixo(
            emp, self._lista("gz_fin.contas_pago_maior"))
        abertura = self._contas_por_prefixo(
            emp, [self._param("gz_fin.conta_abertura")])
        resultado = self._contas_resultado(emp)
        mapa = []
        for par in self._lista("gz_fin.contas_sigla_caixa"):
            prefixo, _sep, sigla = par.partition("=")
            if prefixo and sigla:
                mapa.append((prefixo.strip(), sigla.strip().upper()))
        mapa.sort(key=lambda par: -len(par[0]))      # o prefixo mais longo vence
        em_aberto = Conta.search([("account_type", "in",
                                   ("asset_receivable", "liability_payable"))])
        ctx = {"liq": liq, "passagem": passagem, "pago_maior": pago_maior,
               "resultado": resultado, "cache": {}, "mapa": mapa,
               "em_aberto": em_aberto, "empresa": emp,
               "abertura": abertura,
               # A4: contas de trânsito (transferência entre bancos) e as
               # empresas irmãs (mesma raiz de CNPJ), onde mora o par.
               "transito": self._contas_transito(emp),
               "irmas": self._empresas_irmas(emp),
               # Referências (01/10/2026): de qual PAGAMENTO e de qual
               # DOCUMENTO veio cada valor de cada degrau.
               "refs": defaultdict(lambda: defaultdict(float)), "docs": {},
               "pagamento": None, "documento": None}

        base = [("company_id", "=", emp.id), ("parent_state", "=", "posted"),
                ("account_id", "in", liq.ids)]
        saldo_ini = sum(AML.search(base + [("date", "<", di)]).mapped(
            "balance"))
        saldo_fim_real = sum(AML.search(base + [("date", "<=", df)]).mapped(
            "balance"))

        degraus = defaultdict(float)
        sub = defaultdict(lambda: defaultdict(float))
        ids = defaultdict(list)
        docs_sem_extrato = []
        abertura_valor = 0.0

        for ln in AML.search(base + [("date", ">=", di), ("date", "<=", df)]):
            mov = ln.move_id
            liq_mov = mov.line_ids.filtered(lambda l: l.account_id in liq)
            outras = mov.line_ids - liq_mov
            if outras.filtered(lambda l: l.account_id in abertura):
                abertura_valor += ln.balance
                continue
            ctx["pagamento"], ctx["documento"] = mov, None
            par_estorno = self._par_estornado(mov, liq)
            if par_estorno:
                # A5 (09/10/2026): pagamento e estorno, os DOIS no banco.
                # Antes, o original seguia a conciliação até o estorno e
                # caía em "documento sem natureza" (NC), e o estorno, sem
                # extrato nem pagamento, ia para "sem extrato".
                degraus["EST"] += ln.balance
                sub["EST"][_("%(a)s × %(b)s") % {
                    "a": (mov.reversed_entry_id and par_estorno or mov).name,
                    "b": (mov.reversed_entry_id and mov or par_estorno).name,
                }] += ln.balance
                ids["EST"].append(ln.id)
                self._gz_ref(ctx, "EST", ln.balance, linha=ln)
                continue
            if not outras:
                degraus["PROPRIA"] += ln.balance
                ids["PROPRIA"].append(ln.id)
                self._gz_ref(ctx, "PROPRIA", ln.balance, linha=ln)
                continue
            if not mov.statement_line_id and not mov.origin_payment_id:
                degraus["SEM_EXTRATO"] += ln.balance
                ids["SEM_EXTRATO"].append(ln.id)
                self._gz_ref(ctx, "SEM_EXTRATO", ln.balance, linha=ln)
                docs_sem_extrato.append({
                    "documento": mov.name, "data": str(mov.date),
                    "valor": round(ln.balance, 2), "ref": mov.ref or ""})
                continue
            # Parte que CABE a esta linha de liquidez, quando o mesmo
            # lançamento tem mais de uma.
            fator = ln.balance / sum(liq_mov.mapped("balance")) \
                if sum(liq_mov.mapped("balance")) else 0.0
            for o in outras:
                self._seguir(o, -o.balance * fator, ctx, degraus, sub,
                             ids, 0, set())

        total = saldo_ini + abertura_valor + sum(degraus.values())
        return {
            "empresa": emp.display_name,
            "saldo_inicial": saldo_ini + abertura_valor,
            "abertura_no_periodo": abertura_valor,
            "degraus": dict(degraus),
            "sub": {k: dict(v) for k, v in sub.items()},
            "ids": dict(ids),
            "referencias": self._gz_referencias_empresa(ctx),
            "sem_extrato": docs_sem_extrato,
            "saldo_final_calculado": total,
            "saldo_final_real": saldo_fim_real,
            "extrato_x_contabil": self._conferir_extrato(emp, df, liq),
            "sem_efeito_caixa": self._sem_efeito_caixa(emp, di, df, ctx),
            # A12 (09/10/2026): registrado e ainda não no extrato.
            "registrado_sem_extrato": self._registrado_sem_extrato(
                emp, df, pendentes),
        }

    def _contas_passagem_odoo(self, emp, liq):
        """(pendentes, passagem) desta empresa, ditas pelo próprio Odoo.

        A1 (09/10/2026). A lista fixa de códigos esquecia o que não
        estivesse nela, e o valor caía em "não classificado". Agora:

        * pendentes: as contas de pagamentos e recebimentos pendentes
          dos métodos de pagamento dos diários
          (`account.payment.method.line.payment_account_id`);
        * passagem: as pendentes, a transitória de cada diário
          (`account.journal.suspense_account_id`), a transitória padrão
          da empresa e a conta de transferência entre bancos
          (`res.company.transfer_account_id`).

        Conta de banco ou caixa nunca é passagem: o pagamento lançado
        direto no banco tem o banco como "pendente"."""
        diarios = self.env["account.journal"].sudo().with_context(
            active_test=False).search([("company_id", "=", emp.id)])
        metodos = (diarios.mapped("inbound_payment_method_line_ids")
                   | diarios.mapped("outbound_payment_method_line_ids"))
        pendentes = metodos.mapped("payment_account_id") - liq
        passagem = (pendentes | diarios.mapped("suspense_account_id")
                    | emp.account_journal_suspense_account_id
                    | emp.transfer_account_id) - liq
        return pendentes, passagem

    def _contas_transito(self, emp):
        """Conta de transferência entre bancos da empresa e as contas que o
        mapa de siglas manda para TRF (1.01.01.12.00 na Convsul)."""
        contas = emp.transfer_account_id
        trf = [prefixo.strip() for prefixo, _s, sigla in (
            par.partition("=") for par in self._lista(
                "gz_fin.contas_sigla_caixa"))
            if sigla.strip().upper() == "TRF" and prefixo.strip()]
        return contas | self._contas_por_prefixo(emp, trf)

    @staticmethod
    def _raiz_cnpj(empresa):
        return re.sub(r"\D", "", empresa.vat or "")[:8]

    def _empresas_irmas(self, emp):
        raiz = self._raiz_cnpj(emp)
        if not raiz:
            return self.env["res.company"]
        return self.env["res.company"].sudo().search(
            [("id", "!=", emp.id)]).filtered(
                lambda c: self._raiz_cnpj(c) == raiz)

    def _transito(self, linha, valor, ctx, degraus, sub, ids, prof=0,
                  vistos=None):
        """A4 (09/10/2026): dinheiro na conta de trânsito.

        * casada com um lançamento que chega ao banco DESTA empresa →
          PROPRIA (de uma conta para outra da mesma empresa). Antes,
          virava TRF pelo código, ou NC como "documento sem natureza";
        * com a perna oposta na empresa irmã (mesma raiz de CNPJ, valor
          oposto, até 5 dias) → TRF, com o par no detalhe;
        * sem par → TRF, avisando que o par não foi achado (pode ser
          mútuo lançado na conta errada)."""
        for p in linha.matched_debit_ids | linha.matched_credit_ids:
            outra = (p.debit_move_id if p.credit_move_id == linha
                     else p.credit_move_id)
            mov = outra.move_id
            if mov.company_id == ctx["empresa"] and (
                    mov.line_ids.filtered(lambda l: l.account_id in ctx["liq"])
                    or self._chega_ao_caixa(mov, ctx,
                                            vistos={linha.move_id.id})):
                degraus["PROPRIA"] += valor
                sub["PROPRIA"][_("%(a)s → %(b)s") % {
                    "a": linha.move_id.name, "b": mov.name}] += valor
                ids["PROPRIA"].append(linha.id)
                self._gz_ref(ctx, "PROPRIA", valor, linha=linha)
                return
        par = self._par_irmao(linha, ctx)
        if par and prof < 3 and self._par_quita_titulo(par, ctx):
            # Caminho v2 (10/10/2026): a perna da irmã NÃO mexe no banco
            # dela — quita um título (a receita da cooperativa recebida na
            # conta da matriz, a nota da filial paga pela matriz). Não é
            # dinheiro que circulou entre as empresas: é receita ou despesa
            # da irmã que passou por esta conta. Segue até a nota.
            anterior = ctx.get("em_nome_de")
            ctx["em_nome_de"] = par.company_id
            self._documento(par, valor, ctx, degraus, sub, ids, prof + 1,
                            (vistos or set()) | {linha.id})
            ctx["em_nome_de"] = anterior
            return
        if par:
            rotulo = _("par em %(e)s: %(m)s") % {
                "e": par.company_id.name, "m": par.move_id.name}
        else:
            rotulo = _("sem par na empresa irmã (confira se não é mútuo)")
        degraus["TRF"] += valor
        sub["TRF"][rotulo] += valor
        ids["TRF"].append(linha.id)
        self._gz_ref(ctx, "TRF", valor, linha=linha,
                     empresa_par=par.company_id if par else None)

    def _par_quita_titulo(self, par, ctx):
        """A perna da irmã só quita título (cliente ou fornecedor), sem
        passar pelo banco dela."""
        mov = par.move_id
        if mov.line_ids.filtered(lambda l: l.account_id in ctx["liq"]):
            return False
        lado = mov.line_ids.filtered(
            lambda l: l != par and abs(l.balance) >= 0.005
            and (l.balance > 0) != (par.balance > 0))
        return bool(lado) and all(l.account_id in ctx["em_aberto"] for l in lado)

    def _par_irmao(self, linha, ctx):
        """A outra perna da transferência numa empresa irmã: conta de
        trânsito, valor oposto, até DIAS_PAR_TRF dias de distância."""
        irmas = ctx.get("irmas")
        if not irmas:
            return self.env["account.move.line"]
        from datetime import timedelta
        contas = self.env["account.account"]
        for irma in irmas:
            contas |= self._contas_transito(irma)
        candidatos = self.env["account.move.line"].sudo().search([
            ("company_id", "in", irmas.ids),
            ("parent_state", "=", "posted"),
            ("account_id", "in", contas.ids),
            ("date", ">=", linha.date - timedelta(days=DIAS_PAR_TRF)),
            ("date", "<=", linha.date + timedelta(days=DIAS_PAR_TRF))])
        alvo = -linha.balance
        return candidatos.filtered(
            lambda l: abs(l.balance - alvo) < 0.005)[:1]

    @staticmethod
    def _par_estornado(mov, liq):
        """O outro lado do estorno, se os DOIS lançamentos mexem no banco.

        A5 (09/10/2026). Só o par em que pagamento e estorno passaram pela
        conta de liquidez: o estorno de uma nota (que nunca tocou o banco)
        não é estorno de pagamento."""
        candidatos = (mov.reversed_entry_id | mov.reversal_move_ids).filtered(
            lambda m: m.state == "posted"
            and m.line_ids.filtered(lambda l: l.account_id in liq))
        return candidatos[:1]

    def _registrado_sem_extrato(self, emp, df, pendentes):
        """O que está parado nas contas pendentes na data final (A12,
        09/10/2026). Não mexe no banco — por isso não entra na ponte —, mas
        antes nada avisava.

        Duas situações diferentes, que a produção mostrou lado a lado:

        * ``valor``: o SALDO das contas pendentes. É o que foi registrado
          (pagamento ou recebimento) e ainda não chegou ao banco — o
          dinheiro ainda vai sair ou entrar;
        * ``pares``: contrapartidas do extrato (lançamentos que não são de
          pagamento) ainda não casadas com o pagamento registrado. O banco
          já se mexeu e o pagamento existe; falta só conciliar um com o
          outro. Em 30/09/2026 era o caso de todo o saldo das pendentes
          (FOR, MFU, IMB e ICA somavam zero, com 25 linhas abertas)."""
        vazio = {"quantidade": 0, "valor": 0.0, "itens": [],
                 "pares": 0, "pares_valor": 0.0}
        if not pendentes:
            return vazio
        abertas = self.env["account.move.line"].sudo().search([
            ("company_id", "=", emp.id), ("parent_state", "=", "posted"),
            ("account_id", "in", pendentes.ids), ("reconciled", "=", False),
            ("date", "<=", df)]).filtered(
                lambda l: abs(l.amount_residual) >= 0.005)
        if not abertas:
            return vazio
        de_pagamento = abertas.filtered(lambda l: l.move_id.origin_payment_id)
        contrapartidas = abertas - de_pagamento
        return {
            "quantidade": len(de_pagamento),
            "valor": round(sum(abertas.mapped("amount_residual")), 2),
            "itens": [{"documento": l.move_id.name, "data": str(l.date),
                       "valor": round(l.amount_residual, 2),
                       "ref": l.move_id.ref or l.name or ""}
                      for l in de_pagamento.sorted("date")[:50]],
            "pares": len(contrapartidas),
            "pares_valor": round(sum(contrapartidas.mapped(
                "amount_residual")), 2),
        }

    def _chega_ao_caixa(self, mov, ctx, prof=0, vistos=None):
        """O lançamento foi liquidado pelo banco ou caixa? Segue a
        conciliação (até 3 saltos, pelas contas de passagem) e procura um
        lançamento com conta de liquidez. A2 (09/10/2026)."""
        vistos = (vistos or set()) | {mov.id}
        for linha in mov.line_ids:
            for p in linha.matched_debit_ids | linha.matched_credit_ids:
                outra = (p.debit_move_id if p.credit_move_id == linha
                         else p.credit_move_id).move_id
                if outra.id in vistos:
                    continue
                if outra.line_ids.filtered(
                        lambda l: l.account_id in ctx["liq"]):
                    return True
                if prof < 3 and self._chega_ao_caixa(outra, ctx, prof + 1,
                                                     vistos):
                    return True
        return False

    def _sigla_caixa(self, linha, ctx):
        """Regras 1 e 2 do degrau (01/10/2026): pelo PRODUTO (categoria do
        catálogo) e, sem produto, pela CONTA — antes da conciliação.

        A conciliação falha em dois casos estruturais: a transferência entre
        empresas nunca se concilia dentro de uma só (o par está no livro da
        outra), e o pagamento ainda não ligado à nota não tem par. As linhas
        de transferência já carregam o produto [TRF] — o relatório só não
        olhava. A categoria da conta a receber/pagar não decide: lá, quem
        decide é o documento quitado (regra 3)."""
        sigla = self._sigla_categoria(linha.product_id.categ_id, ctx["cache"])
        if sigla:
            return sigla
        conta = linha.account_id
        if conta not in ctx["em_aberto"] and conta.gz_sigla_gerencial:
            return conta.gz_sigla_gerencial
        codigo = conta.with_company(ctx["empresa"]).code or ""
        for prefixo, sigla_conta in ctx["mapa"]:
            if codigo.startswith(prefixo):
                return sigla_conta
        return None

    def _seguir(self, linha, valor, ctx, degraus, sub, ids, prof, vistos):
        """Classifica `valor` de caixa pela linha, nesta ordem (01/10/2026):
        1. produto do catálogo; 2. conta; 3. conciliação até o documento;
        4. só então "não classificado"."""
        if linha.id in vistos:
            # A9 (09/10/2026): era um `return` mudo — o valor sumia do
            # degrau e só reaparecia como diferença no fechamento. Agora
            # vai para NC dizendo por quê.
            self._nc(linha, valor, ctx, degraus, sub, ids, _(
                "ciclo de conciliação em %s") % self._rotulo_conta(
                    linha, ctx))
            return
        vistos = vistos | {linha.id}
        if linha.account_id in (ctx.get("transito") or ()):
            self._transito(linha, valor, ctx, degraus, sub, ids, prof, vistos)
            return
        if linha.account_id in ctx["passagem"] and prof < 3:
            sigla = self._sigla_caixa(linha, ctx)
            if sigla:
                self._acumular(linha, valor, ctx, degraus, sub, ids, sigla=sigla)
                return
            parciais = linha.matched_debit_ids | linha.matched_credit_ids
            if not parciais:
                self._sem_conciliacao(linha, valor, ctx, degraus, sub, ids)
                return
            # A6 (09/10/2026): cada conciliação leva a fração DELA sobre o
            # valor da linha — não sobre a soma das conciliações. Recebido
            # 1.000 contra nota de 800, só 800 vão para a natureza da nota;
            # os 200 que sobram ficam em aberto. Antes, os 1.000 iam
            # inteiros para a receita.
            base = abs(linha.balance) or sum(parciais.mapped("amount")) or 1.0
            fracoes = [(p, p.amount / base) for p in parciais]
            soma = sum(f for _p, f in fracoes)
            if soma > 1.0:              # conciliação a maior: nunca passa de 100%
                fracoes = [(p, f / soma) for p, f in fracoes]
                soma = 1.0
            for p, fracao in fracoes:
                outra = (p.debit_move_id if p.credit_move_id == linha
                         else p.credit_move_id)
                self._documento(outra, valor * fracao, ctx,
                                degraus, sub, ids, prof + 1, vistos)
            resto = valor * (1.0 - soma)
            if abs(resto) >= 0.005:
                self._sem_conciliacao(linha, resto, ctx, degraus, sub, ids)
            return
        self._acumular(linha, valor, ctx, degraus, sub, ids)

    def _sem_conciliacao(self, linha, valor, ctx, degraus, sub, ids):
        """Valor de caixa parado numa conta de passagem, sem conciliação.

        * conta a pagar/receber → ABERTO: saiu (ou entrou) do banco e a
          nota ainda não está ligada — caixa da operação;
        * transitória do diário, pagamentos/recebimentos pendentes,
          trânsito → CONC (A1/A12, 09/10/2026): passou pelo banco e espera
          a conciliação com o registro. Antes caía em NC."""
        if linha.account_id in ctx["em_aberto"]:
            sigla = "ABERTO"
            rotulo = self._rotulo_conta(linha, ctx)
        else:
            sigla = "CONC"
            rotulo = _("aguardando conciliação: %s") % self._rotulo_conta(
                linha, ctx)
        degraus[sigla] += valor
        sub[sigla][rotulo] += valor
        ids[sigla].append(linha.id)
        self._gz_ref(ctx, sigla, valor, linha=linha)

    def _nc(self, linha, valor, ctx, degraus, sub, ids, motivo):
        """Não classificado, sempre com o motivo no detalhe."""
        degraus["NC"] += valor
        sub["NC"][motivo] += valor
        ids["NC"].append(linha.id)
        self._gz_ref(ctx, "NC", valor, linha=linha)

    @staticmethod
    def _rotulo_conta(linha, ctx):
        """"1.01.01.02.05 Pagamentos pendentes" pelo código da empresa do
        RELATÓRIO, nunca da empresa ativa de quem abriu a tela."""
        conta = linha.account_id
        if ctx.get("empresa"):
            conta = conta.with_company(ctx["empresa"])
        nome = getattr(conta, "name", None)
        if nome is None:                       # linha simulada nos testes
            return getattr(conta, "display_name", "") or ""
        return ("%s %s" % (conta.code or "", nome or "")).strip()

    def _documento(self, linha_doc, valor, ctx, degraus, sub, ids, prof,
                   vistos):
        """Rateia `valor` pelas linhas de natureza do documento quitado
        (ver `_linhas_de_natureza`). Numa nota de prestador com retenção,
        o valor pago (líquido) vai inteiro para a natureza — a retenção
        aparece depois, quando a guia é paga."""
        doc = linha_doc.move_id
        if doc.line_ids.filtered(lambda l: l.account_id in ctx["abertura"]):
            # A3 (09/10/2026): lançamento de abertura (999999) quitado no
            # período. Título a pagar ou a receber anterior ao corte é
            # caixa da operação sem documento no período (ABERTO); saldo
            # de banco ou transitória implantado é IMPL. Antes, os dois
            # caíam em NC como "documento sem natureza".
            titulo = linha_doc.account_id in ctx["em_aberto"]
            sigla = "ABERTO" if titulo else "IMPL"
            rotulo = (_("título anterior ao corte: %s") if titulo
                      else _("abertura: %s")) % doc.name
            anterior, ctx["documento"] = ctx["documento"], doc
            degraus[sigla] += valor
            sub[sigla][rotulo] += valor
            ids[sigla].append(linha_doc.id)
            self._gz_ref(ctx, sigla, valor, linha=linha_doc)
            ctx["documento"] = anterior
            return
        nat = self._linhas_de_natureza(doc, linha_doc, ctx)
        base = sum(nat.mapped("balance"))
        if not nat or abs(base) < 0.005:
            anterior, ctx["documento"] = ctx["documento"], doc
            self._nc(linha_doc, valor, ctx, degraus, sub, ids,
                     _("documento sem natureza: %s") % doc.name)
            ctx["documento"] = anterior
            return
        anterior, ctx["documento"] = ctx["documento"], doc
        for n in nat:
            # Cada parte segue o próprio caminho: linha de natureza vai para
            # a categoria do produto (ou da conta); perna de passagem
            # (fornecedor, transitória, pendentes) segue a conciliação até
            # a nota — nunca define a categoria.
            self._seguir(n, valor * n.balance / base, ctx, degraus, sub, ids,
                         prof, vistos)
        ctx["documento"] = anterior

    def _linhas_de_natureza(self, doc, linha_doc, ctx):
        """As linhas pelas quais o caixa que quitou `linha_doc` é rateado.

        10/10/2026 (Caminho v2, item 3.2). Antes, havendo QUALQUER linha
        de resultado no documento, só ela entrava no rateio: o DAS de
        R$ 18.852,51 (principal na conta a recolher + R$ 543,77 de multa)
        ia inteiro para "Contingências e penalidades", a retenção paga com
        R$ 0,01 de juros ia inteira para "Financeiro", e o pagamento de
        nota com juros ia inteiro para os juros. Agora:

        * nota fiscal (fatura, nota de fornecedor, recibo): as linhas de
          produto do lado oposto à conta a pagar/receber. Retenção e imposto
          ficam de fora — inclusive a retenção lançada como linha de produto:
          o caixa saiu (ou entrou) pelo líquido, e o líquido é rateado pelo
          que foi comprado ou vendido;
        * lançamento (Diversos, pagamento): todas as demais linhas do
          LADO OPOSTO ao que foi quitado — principal, multa, juros,
          tarifa, a conta do fornecedor —, cada uma na sua proporção. As
          linhas do mesmo lado (retenção, desconto obtido) não receberam
          dinheiro; as outras parcelas da mesma dívida (mesma conta da
          linha quitada) também não."""
        liq = ctx["liq"]
        outras = doc.line_ids.filtered(
            lambda l: l != linha_doc and l.account_id not in liq
            and abs(l.balance) >= 0.005)
        lado = -1 if linha_doc.balance > 0 else 1        # o lado que recebeu
        if doc.is_invoice(include_receipts=True):
            produtos = outras.filtered(lambda l: l.display_type == "product")
            # Retenção lançada como linha de produto (IRRF, CSLL, PIS e
            # COFINS retidos pelo cliente, a compensar) está do MESMO lado
            # da conta a receber: não recebeu caixa (GPR, FAT/2026/00001).
            do_lado = produtos.filtered(lambda l: (l.balance > 0) == (lado > 0))
            if do_lado or produtos:
                return do_lado or produtos
        nat = outras.filtered(
            lambda l: l.account_id != linha_doc.account_id
            and (l.balance > 0) == (lado > 0))
        if nat:
            return nat
        return outras.filtered(lambda l: l.account_id != linha_doc.account_id) \
            or outras

    def _acumular(self, linha, valor, ctx, degraus, sub, ids, sigla=None):
        if not sigla:
            sigla, _origem = self._classificar_linha(linha, ctx["cache"])
            if sigla == "NC":
                # A DRE não muda (usa _classificar_linha); no CAIXA, a conta
                # ainda pode decidir pelo mapa de códigos (regra 2).
                sigla = self._sigla_caixa(linha, ctx) or "NC"
            if sigla == "NC" and linha.account_id in ctx["em_aberto"]:
                # Conta a pagar/receber que chegou aqui DENTRO de um documento
                # quitado pelo banco, sem categoria: saldo em aberto, que é
                # competência x caixa — não "não classificado".
                sigla = "ABERTO"
            if sigla == "NC" and linha.account_id in (
                    ctx.get("abertura") or ()):
                # A3 (09/10/2026): a 999999 é implantação de saldo, com
                # degrau próprio — antes ficava em "não classificado".
                sigla = "IMPL"
        if sigla in PARA_TRIB:
            sigla = "TRIB"
        if sigla not in ROTULO:
            sub["NC"][_("sigla %s sem degrau") % sigla] += valor
            sigla = "NC"
        degraus[sigla] += valor
        ids[sigla].append(linha.id)
        self._gz_ref(ctx, sigla, valor, linha=linha)
        if sigla == "REC":
            pref = self._prefixo_produto(linha.product_id)
            sub["REC"][{"RECN": _("com nota"), "RECR": _("sem nota")}.get(
                pref, _("sem produto"))] += valor
        elif sigla == "TRIB":
            sub["TRIB"][_("pago a maior") if linha.account_id in
                        ctx["pago_maior"] else _("pagos")] += valor
        elif sigla == "MUT":
            # A8 (09/10/2026): pelo SINAL, sem dizer o que não se sabe aqui.
            # "Recebidos/concedidos" chamava a devolução de um mútuo de
            # mútuo novo; entrada e saída de caixa é o que o sinal garante.
            sub["MUT"][_("entradas") if valor > 0 else _("saídas")] += valor
        elif sigla == "SOC":
            sub["SOC"][_("aportes") if valor > 0 else _("retiradas")] += valor
        elif sigla == "NC":
            sub["NC"][self._rotulo_conta(linha, ctx)] += valor
        elif sigla in ("ABERTO", "IMPL"):
            sub[sigla][self._rotulo_conta(linha, ctx)] += valor

    # ── referências por pagamento e documento (01/10/2026) ───────────
    def _gz_ref(self, ctx, sigla, valor, linha=None, empresa_par=None):
        if "refs" not in ctx:
            return
        pag, doc = ctx.get("pagamento"), ctx.get("documento")
        chave = (doc.id if doc else 0, pag.id if pag else 0)
        ctx["refs"][sigla][chave] += valor
        for registro in (doc, pag):
            if registro and registro.id not in ctx["docs"]:
                ctx["docs"][registro.id] = registro
        # Caminho v2 (10/10/2026): TODO valor de caixa passa por aqui — é o
        # ponto único de onde sai a visão para leigo (blocos, intragrupo,
        # destinatários, alertas), sem segunda lógica de classificação.
        if ctx.get("fluxos") is not None and abs(valor) >= 0.000001:
            ctx["fluxos"].append({"sigla": sigla, "valor": valor, "linha": linha,
                                  "pagamento": pag, "documento": doc,
                                  "empresa_par": empresa_par,
                                  "em_nome_de": ctx.get("em_nome_de")})

    @staticmethod
    def _gz_rotulo_documento(mov):
        """"NF-e 22892" para nota de fornecedor; o nome do lançamento nos
        demais casos (com a referência, se houver)."""
        ref = (mov.ref or "").strip()
        if mov.move_type in ("in_invoice", "in_refund") and ref:
            # "NF-e" só quando a referência é um NÚMERO ("22892", "12306/1");
            # se já começa por NF, fica como está; descrição vai com o nome.
            if re.match(r"^(NF|NFS|NFe)", ref, re.I):
                return ref
            if re.match(r"^[\d./-]+$", ref):
                return "NF-e %s" % ref
            return "%s · %s" % (mov.name, ref[:60])
        if mov.move_type in ("out_invoice", "out_refund"):
            return _("Fatura %s") % mov.name
        ref = (mov.ref or "").strip()
        return "%s · %s" % (mov.name, ref[:60]) if ref else mov.name

    def _gz_referencias_empresa(self, ctx):
        """{sigla: [{documento, pagamento, data, valor}]} desta empresa."""
        saida = {}
        for sigla, por_chave in ctx.get("refs", {}).items():
            itens = []
            for (doc_id, pag_id), valor in por_chave.items():
                doc = ctx["docs"].get(doc_id)
                pag = ctx["docs"].get(pag_id)
                alvo = doc or pag
                itens.append({
                    "documento": self._gz_rotulo_documento(alvo) if alvo else _("sem documento"),
                    "documento_id": alvo.id if alvo else False,
                    "pagamento": pag.name if pag else "",
                    "data": str(pag.date) if pag else "",
                    "valor": valor})
            saida[sigla] = itens
        return saida

    @staticmethod
    def _gz_montar_referencias(itens, total, limite=30, prefixo=""):
        """Lista pronta para mostrar: "NF-e 22892 · parcela 1", com o valor.

        * "parcela N" só quando a MESMA nota foi quitada por mais de um
          pagamento, numerada pela data do pagamento;
        * os centavos são distribuídos pelo maior resto: a soma da lista
          bate EXATAMENTE com o total do degrau;
        * passando do limite, as menores viram "+ N outras referências".
        """
        por_doc = defaultdict(list)
        for item in itens:
            por_doc[(item["documento"], item.get("documento_id"))].append(item)
        linhas = []
        for (rotulo, _doc_id), grupo in por_doc.items():
            grupo.sort(key=lambda i: (i.get("data") or "", i.get("pagamento") or ""))
            for n, item in enumerate(grupo, 1):
                texto = prefixo + rotulo
                if len(grupo) > 1:
                    texto += " · parcela %s" % n
                linhas.append({"rotulo": texto, "valor": item["valor"],
                               "documento_id": item.get("documento_id")})
        linhas = [l for l in linhas if round(l["valor"], 2) or abs(l["valor"]) >= 0.005]
        linhas.sort(key=lambda l: -abs(l["valor"]))
        # Maior resto: arredonda cada um e entrega a diferença de centavos
        # aos de maior fração, para a soma bater com o total arredondado.
        centavos = [l["valor"] * 100 for l in linhas]
        base = [int(c // 1) if c >= 0 else -int((-c) // 1) for c in centavos]
        alvo = round(round(total, 2) * 100)
        falta = alvo - sum(base)
        ordem = sorted(range(len(linhas)), key=lambda i: -abs(centavos[i] - base[i]))
        passo = 1 if falta > 0 else -1
        for i in ordem[:abs(falta)]:
            base[i] += passo
        for linha_, c in zip(linhas, base):
            linha_["valor"] = c / 100.0
        if len(linhas) > limite:
            resto = linhas[limite - 1:]
            linhas = linhas[:limite - 1] + [{
                "rotulo": _("+ %s outras referências") % len(resto),
                "valor": round(sum(l["valor"] for l in resto), 2), "documento_id": False}]
        for linha_ in linhas:
            texto = "{:,.2f}".format(linha_["valor"]).replace(",", "X").replace(".", ",").replace("X", ".")
            linha_["texto"] = "%s · R$ %s" % (linha_["rotulo"], texto)
        return linhas

    def _conferir_extrato(self, emp, df, liq):
        """Soma das linhas de extrato x saldo contábil, por diário."""
        out = []
        for j in self.env["account.journal"].sudo().search([
                ("company_id", "=", emp.id), ("type", "in", ("bank", "cash"))]):
            extrato = sum(self.env["account.bank.statement.line"].sudo().search([
                ("journal_id", "=", j.id), ("date", "<=", df),
                ("state", "=", "posted")]).mapped("amount"))
            contabil = sum(self.env["account.move.line"].sudo().search([
                ("company_id", "=", emp.id), ("parent_state", "=", "posted"),
                ("account_id", "=", j.default_account_id.id),
                ("date", "<=", df)]).mapped("balance"))
            if abs(extrato - contabil) >= 0.005 or extrato or contabil:
                out.append({"diario": j.display_name,
                            "extrato": round(extrato, 2),
                            "contabil": round(contabil, 2),
                            "diferenca": round(contabil - extrato, 2)})
        return out

    def _sem_efeito_caixa(self, emp, di, df, ctx):
        """Movimentos de sócio/tributo/mútuo que não passaram pelo banco.

        Exemplo real: ISS pago pelo sócio na lotérica, registrado como
        aporte. Não entra na ponte — mas precisa ser visto.
        """
        siglas = {"SOC", "TRIB", "MUT", "FINAN", "INV"}
        out = []
        for mov in self.env["account.move"].sudo().search([
                ("company_id", "=", emp.id), ("state", "=", "posted"),
                ("move_type", "=", "entry"),
                ("date", ">=", di), ("date", "<=", df)]):
            contas = mov.line_ids.mapped("account_id")
            if contas & ctx["liq"] or contas & ctx["resultado"]:
                continue
            if any(a.code == self._param("gz_fin.conta_abertura")
                   for a in contas.with_company(emp)):
                continue
            if not any((l.account_id.gz_sigla_gerencial in siglas)
                       for l in mov.line_ids):
                continue
            # A2 (09/10/2026): mútuo, retirada e guia lançados em Diversos
            # e CASADOS com o extrato passaram pelo banco — estão na ponte.
            # Antes, por não terem a conta do banco no próprio lançamento,
            # apareciam também aqui (FOR 47 itens, quase todos PIX).
            if self._chega_ao_caixa(mov, ctx):
                continue
            out.append({"documento": mov.name, "data": str(mov.date),
                        "valor": round(sum(
                            l.debit for l in mov.line_ids), 2),
                        "ref": mov.ref or "", "move_id": mov.id})
        return out

    def _montar_caminho(self, por_empresa, empresa_ids, di, df):
        grupo = defaultdict(float)
        grupo_sub = defaultdict(lambda: defaultdict(float))
        grupo_ids = defaultdict(list)
        ini = fim_calc = fim_real = 0.0
        for d in por_empresa.values():
            ini += d["saldo_inicial"]
            fim_calc += d["saldo_final_calculado"]
            fim_real += d["saldo_final_real"]
            for k, v in d["degraus"].items():
                grupo[k] += v
            for k, subs in d["sub"].items():
                for s, v in subs.items():
                    grupo_sub[k][s] += v
            for k, v in d["ids"].items():
                grupo_ids[k] += v

        def linha(chave, rotulo, valores_emp, valor_grupo, ids_=None,
                  subtotal=False):
            item = {"chave": chave, "rotulo": rotulo, "subtotal": subtotal,
                    "por_empresa": {eid: round(v, 2)
                                    for eid, v in valores_emp.items()},
                    "grupo": round(valor_grupo, 2), "ids": ids_ or []}
            if chave in grupo_sub:
                item["detalhe"] = [{"rotulo": s, "grupo": round(v, 2)}
                                   for s, v in grupo_sub[chave].items()]
            if not subtotal:
                itens = []
                for eid, d in por_empresa.items():
                    pref = ("%s: " % d["empresa"]) if len(por_empresa) > 1 else ""
                    for it in d.get("referencias", {}).get(chave, []):
                        itens.append(dict(it, documento=pref + it["documento"]))
                if itens:
                    item["referencias"] = self._gz_montar_referencias(itens, valor_grupo)
            return item

        emp_val = lambda k: {eid: d["degraus"].get(k, 0.0)  # noqa: E731
                             for eid, d in por_empresa.items()}
        linhas = [linha("INI", _("Saldo inicial em banco e caixa"),
                        {eid: d["saldo_inicial"]
                         for eid, d in por_empresa.items()}, ini,
                        subtotal=True)]
        # A3: implantação de saldo logo abaixo do saldo inicial.
        if grupo.get("IMPL") or any(emp_val("IMPL").values()):
            linhas.append(linha("IMPL", ROTULO["IMPL"], emp_val("IMPL"),
                                grupo["IMPL"], grupo_ids.get("IMPL")))
        for k in OPERACAO:
            if grupo.get(k) or any(emp_val(k).values()):
                linhas.append(linha(k, ROTULO[k], emp_val(k), grupo[k],
                                    grupo_ids.get(k)))
        op = {eid: sum(d["degraus"].get(k, 0.0) for k in OPERACAO)
              for eid, d in por_empresa.items()}
        linhas.append(linha("=OP", _("= Caixa gerado pela operação"), op,
                            sum(op.values()), subtotal=True))
        for k in NAO_OPERACAO:
            # Com lançamentos, o degrau aparece mesmo somando zero: o par
            # pagamento × estorno (A5) soma zero e precisa ser visto.
            if grupo.get(k) or any(emp_val(k).values()) or grupo_ids.get(k):
                linhas.append(linha(k, ROTULO[k], emp_val(k), grupo[k],
                                    grupo_ids.get(k)))
        linhas.append(linha("FIM", _("= Saldo final em banco e caixa"),
                            {eid: d["saldo_final_calculado"]
                             for eid, d in por_empresa.items()}, fim_calc,
                            subtotal=True))

        dre = self.gz_dre(empresa_ids, di, df)
        resultado = next(l["grupo"] for l in dre["linhas"]
                         if l["chave"] == "=RP")
        # A12: registrado e ainda não no extrato — aviso, não degrau: não
        # mexeu no banco, mas ainda vai mexer.
        registrado = {d["empresa"]: d["registrado_sem_extrato"]
                      for d in por_empresa.values()
                      if d["registrado_sem_extrato"]["quantidade"]
                      or d["registrado_sem_extrato"]["pares"]}
        avisos = []
        for emp, r in registrado.items():
            if abs(r["valor"]) >= 0.005:
                avisos.append(_(
                    "%(e)s: R$ %(v).2f registrados e ainda não conciliados "
                    "com o extrato (saldo das contas pendentes).") % {
                        "e": emp, "v": r["valor"]})
            if r["pares"]:
                avisos.append(_(
                    "%(e)s: %(n)s contrapartida(s) do extrato, R$ %(v).2f, "
                    "aguardando conciliação com o pagamento registrado — "
                    "conciliar leva o valor para a natureza da nota.") % {
                        "e": emp, "n": r["pares"], "v": r["pares_valor"]})
        if grupo.get("CONC"):
            avisos.append(_("R$ %.2f passaram pelo banco e esperam conciliação "
                            "com o registro (ver 'No extrato, aguardando "
                            "conciliação').") % grupo["CONC"])
        caixa_op = sum(op.values())
        variacao = fim_calc - ini
        return {
            "relatorio": "caminho_do_dinheiro",
            "resultado_dre": round(resultado, 2),
            "receita_dre": next(l["grupo"] for l in dre["linhas"]
                                if l["chave"] == "REC"),
            "periodo": {"inicio": str(di), "fim": str(df)},
            "empresas": {eid: d["empresa"] for eid, d in por_empresa.items()},
            "linhas": linhas,
            "conferencias": {
                "saldo_final_calculado": round(fim_calc, 2),
                "saldo_final_real": round(fim_real, 2),
                "diferenca": round(fim_calc - fim_real, 2),
                "fecha": abs(fim_calc - fim_real) < 0.005,
                "extrato_x_contabil": {
                    d["empresa"]: d["extrato_x_contabil"]
                    for d in por_empresa.values()},
            },
            "sem_extrato": [dict(x, empresa=d["empresa"])
                            for d in por_empresa.values()
                            for x in d["sem_extrato"]],
            "sem_efeito_caixa": [dict(x, empresa=d["empresa"])
                                 for d in por_empresa.values()
                                 for x in d["sem_efeito_caixa"]],
            "registrado_sem_extrato": registrado,
            "avisos": avisos,
            "do_resultado_ao_caixa": [
                {"rotulo": _("Resultado do período (DRE gerencial)"),
                 "valor": round(resultado, 2)},
                {"rotulo": _("Competência x caixa na operação (receita e "
                             "despesa não recebidas ou não pagas, "
                             "retenções)"),
                 "valor": round(caixa_op - resultado, 2)},
            ] + ([{"rotulo": _("   dos quais: pagamentos e recebimentos sem "
                               "documento conciliado"),
                   "valor": round(grupo["ABERTO"], 2)}]
                 if grupo.get("ABERTO") else []) + [{"rotulo": ROTULO[k], "valor": round(grupo[k], 2)}
                 for k in ("IMPL",) + NAO_OPERACAO if grupo.get(k)] + [
                {"rotulo": _("= Variação do caixa no período"),
                 "valor": round(variacao, 2)}],
        }


class AccountAccount(models.Model):
    _inherit = "account.account"

    gz_sigla_gerencial = fields.Char(
        string="Categoria gerencial (sigla)",
        help="Sigla do catálogo gerencial ([REC], [OCUP], [MUT]...) usada "
             "quando a linha não tem produto. Preenchida por carga de "
             "dados a partir do código da conta; pode ser ajustada à mão.")

    @api.model
    def gz_carregar_mapa_gerencial(self, mapa):
        """Carga do mapa código → sigla, em TODAS as empresas.

        O código é dependente de empresa: busca em laço, com
        `with_company`. Prefixo mais longo primeiro, e só preenche o que
        está vazio — o ajuste manual de alguém nunca é sobrescrito.
        """
        for emp in self.env["res.company"].sudo().search([]):
            Conta = self.sudo().with_company(emp).with_context(
                active_test=False)
            for prefixo, sigla in sorted(mapa, key=lambda x: -len(x[0])):
                for c in Conta.search([("code", "=like", prefixo + "%"),
                                       ("gz_sigla_gerencial", "=", False)]):
                    c.gz_sigla_gerencial = sigla
        return True


class ResCompany(models.Model):
    _inherit = "res.company"

    gz_regime_tributario = fields.Selection(
        [("simples", "Simples Nacional"),
         ("lucro_presumido", "Lucro Presumido"),
         ("lucro_real", "Lucro Real")],
        string="Regime tributário",
        help="Usado pelos avisos da DRE gerencial: Lucro Real sem IRPJ/CSLL "
             "e Simples sem DAS avisam que o resultado está antes do "
             "imposto.")

    @api.model
    def gz_carregar_regimes(self, por_cnpj):
        for emp in self.sudo().search([]):
            raiz = re.sub(r"\D", "", emp.vat or "")[:8]
            if raiz in por_cnpj and not emp.gz_regime_tributario:
                emp.gz_regime_tributario = por_cnpj[raiz]
        return True


class ProductTemplateCatalogo(models.Model):
    _inherit = "product.template"

    @api.model
    def gz_completar_contas_catalogo(self):
        """Replica as contas dos produtos do catálogo para todas as empresas.

        As contas de receita e despesa do produto são DEPENDENTES DE
        EMPRESA no Odoo 19: criado numa empresa, o produto só tem conta
        nela. Gravar à mão nas outras quatro custou dez chamadas para
        dois produtos (21/09/2026).

        Como as contas do plano são compartilhadas entre as cinco
        empresas (mesmo registro), basta copiar a conta de onde ela está
        preenchida para onde está vazia — e só se a conta valer para a
        empresa de destino. Nunca sobrescreve: conta já preenchida numa
        empresa é decisão de alguém.
        """
        raiz = self.env["product.category"].sudo().search(
            [("name", "=", "CONVSUL — Catálogo Gerencial")], limit=1)
        if not raiz:
            return 0
        produtos = self.sudo().with_context(active_test=False).search(
            [("categ_id", "child_of", raiz.id)])
        empresas = self.env["res.company"].sudo().search([])
        preenchidas = 0
        for campo in ("property_account_income_id",
                      "property_account_expense_id"):
            for prod in produtos:
                valor = next((prod.with_company(e)[campo] for e in empresas
                              if prod.with_company(e)[campo]), None)
                if not valor:
                    continue
                for emp in empresas:
                    p = prod.with_company(emp)
                    if p[campo]:
                        continue
                    validas = valor.company_ids
                    if validas and emp not in validas:
                        continue
                    p[campo] = valor
                    preenchidas += 1
        return preenchidas
