# -*- coding: utf-8 -*-
"""Conciliação LINHA CONTRA LINHA — o buraco entre extrato e razão.

O QUE FALTAVA
=============
`conciliar_aplicar` casa linha de extrato contra título de contas a
pagar/receber. Fora disso, nada. Dois casos reais ficavam só na tela:

1. **Lançamento desposto e repostado.** `move_rascunho` destrói a
   conciliação e a repostagem NÃO a restabelece. A conta fica com
   saldo certo e as linhas marcadas como pendentes — divergência que
   só aparece no aging, semanas depois.

2. **Conta transitória, conta corrente de sócio, mútuo.** Débito
   contra crédito dentro da mesma conta, sem extrato envolvido.

Evidência que originou isto (FOR, conta 1087 "Conta transitória do
banco", conferida na base em 20/09/2026): pares exatos 10654/12290
(50.000,00), 11934/12292 (20.750,00) e 11988/12294 (4.374,40), todos
`posted`, `full_reconcile_id = False`.

POR QUE ``reconcile()`` E NÃO ``account.partial.reconcile``
===========================================================
Criar a parcial direto devolve **Internal server error**: os campos de
moeda são computados e a restrição do modelo rejeita a gravação crua.
Não é contornável ajustando o payload — é o caminho errado.

``account.move.line.reconcile()`` chama ``_reconcile_plan``, que cria
as parciais com os valores computados, fecha em
``account.full.reconcile`` quando zera, dispara o hook que marca
fatura como paga e trata diferença de câmbio. Montar à mão pularia
tudo isso.

DUAS FASES, COMO O RESTO DA SUÍTE
=================================
Sem `token`, planeja e não grava. Com `token`, aplica. O motivo está no
docstring do `gz.mcp.plano` e vale igual aqui: um booleano o assistente
inverte na chamada seguinte sem olhar o que foi planejado; o token
pertence a *aquele* conjunto.

A revalidação acontece DE NOVO na aplicação. O plano é um retrato, e
entre as duas fases alguém pode ter conciliado as linhas pela tela.

O QUE O NATIVO JÁ BLOQUEIA
==========================
``_check_amls_exigibility_for_reconciliation`` recusa linha já
conciliada, lançamento cancelado, contas diferentes, empresas de
raízes diferentes e conta não conciliável. A validação daqui roda
antes só para devolver mensagem que diz O QUE FAZER — o erro nativo
diz o que está errado, não o próximo passo.

MULTIEMPRESA
============
O nativo compara ``company_id.root_id``. FOR, MFU, IMB, IÇA e GPR são
``res.company`` irmãs sem ``parent_id``: raízes diferentes,
conciliação recusada. Mútuo ENTRE empresas continua exigindo
contrapartida de cada lado.
"""
import logging

from odoo import _, api, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)

_MODELO = "account.move.line"

# Centavos que ainda contam como "par exato" na SUGESTÃO. Não é
# tolerância de gravação: a gravação usa o valor cheio e o que sobrar
# vira residual. Serve para a lista não esconder o par óbvio por causa
# de um arredondamento.
_TOLERANCIA_PAR = 0.02


class AiToolConciliacaoLinhas(models.Model):
    _inherit = "ai.tool"

    # ==================================================================
    # Comuns
    # ==================================================================
    def _gz_conta_reconciliavel(self, params, company):
        """Resolve a conta por id ou por código e confere que ela concilia.

        Aceita código porque é assim que o contador fala — "concilie a
        1.01.01.02.00" — e ninguém decora id.

        ``with_company`` é obrigatório: em Odoo 19 ``account.account.code``
        é computado por empresa a partir de ``code_mapping_ids``. Um
        ``search([('code','=',...)])`` sem empresa fixada devolve vazio
        sem erro nenhum, e o chamador conclui que a conta não existe.
        """
        Conta = self._gz_env("account.account", "read").with_company(company)

        conta_id = params.get("account_id")
        if conta_id:
            conta = Conta.browse(conta_id).exists()
            if not conta:
                raise UserError(
                    _("Conta contábil %s não encontrada.") % conta_id)
        else:
            codigo = (params.get("codigo_conta") or "").strip()
            if not codigo:
                raise UserError(_(
                    "Informe account_id ou codigo_conta. Para descobrir o "
                    "código, use relatorio_contabil com o balancete."))
            conta = Conta.search([("code", "=", codigo)], limit=1)
            if not conta:
                conta = Conta.search([("code", "=like", codigo + "%")], limit=1)
            if not conta:
                raise UserError(_(
                    "Nenhuma conta com código %(cod)s na empresa %(emp)s.",
                    cod=codigo, emp=company.display_name))
        self._gz_exigir_conciliavel(conta)
        return conta

    def _gz_exigir_conciliavel(self, conta):
        """asset_cash e liability_credit_card são a exceção do nativo.

        `_check_amls_exigibility_for_reconciliation` deixa esses dois
        tipos passarem mesmo com `reconcile = False`. Repetir a exceção
        aqui evita recusar o que o Odoo aceitaria.
        """
        if not conta.reconcile and conta.account_type not in (
                "asset_cash", "liability_credit_card"):
            raise UserError(_(
                "A conta %(conta)s não está marcada como reconciliável. "
                "Marque 'Permitir Conciliação' no cadastro dela antes — e "
                "saiba que marcar depois NÃO concilia o que já passou.",
                conta=conta.display_name))

    def _gz_linha_resumo(self, linha):
        """A linha como o humano precisa vê-la para decidir."""
        return {
            "id": linha.id,
            "move_name": linha.move_id.name,
            "data": str(linha.date) if linha.date else None,
            "diario": linha.journal_id.code,
            "conta": linha.account_id.display_name,
            "descricao": linha.name or linha.move_id.ref or "",
            "parceiro": linha.partner_id.display_name or None,
            "partner_id": linha.partner_id.id or False,
            "debito": round(linha.debit, 2),
            "credito": round(linha.credit, 2),
            "amount_residual": round(linha.amount_residual, 2),
            "reconciled": linha.reconciled,
            "full_reconcile_id": linha.full_reconcile_id.id or False,
        }

    # ==================================================================
    # conta_linhas_abertas — LÊ, fase única
    # ==================================================================
    @gz_mcp_tool("conta_linhas_abertas")
    def _gz_conta_linhas_abertas(self, params):
        """O que está em aberto numa conta, com os pares que zeram."""
        company = self._gz_company()
        conta = self._gz_conta_reconciliavel(params, company)
        AML = self._gz_env(_MODELO, "read")

        dominio = [
            ("account_id", "=", conta.id),
            ("company_id", "=", company.id),
            ("parent_state", "=", "posted"),
            ("reconciled", "=", False),
        ]
        if params.get("partner_id"):
            dominio.append(("partner_id", "=", params["partner_id"]))
        if params.get("data_de"):
            dominio.append(("date", ">=", params["data_de"]))
        if params.get("data_ate"):
            dominio.append(("date", "<=", params["data_ate"]))

        limite = int(params.get("limite") or 100)
        linhas = AML.search(dominio, order="date asc, id asc", limit=limite)
        total = AML.search_count(dominio)
        saldo = round(sum(linhas.mapped("amount_residual")), 2)

        resultado = self._gz_bloco_empresas()
        resultado.update({
            "conta": conta.display_name,
            "account_id": conta.id,
            "linhas_em_aberto": total,
            "linhas_retornadas": len(linhas),
            "saldo_residual": saldo,
            "linhas": [self._gz_linha_resumo(l) for l in linhas],
            "pares_sugeridos": self._gz_pares_que_zeram(linhas),
            "observacao": _(
                "Nada foi gravado. Para conciliar, chame conciliar_linhas "
                "com os ids escolhidos — ela planeja primeiro e devolve um "
                "token."),
        })
        return resultado

    def _gz_pares_que_zeram(self, linhas):
        """Pares débito/crédito de mesmo valor.

        Deliberadamente SÓ pares, não combinações. Buscar todo
        subconjunto que soma zero é problema da mochila: numa
        transitória com 200 linhas o custo explode e o resultado vem
        cheio de coincidência sem significado contábil.

        Par de mesmo valor é o caso que aparece de verdade —
        transitória, adiantamento, cheque. O resto o humano escolhe
        olhando a lista.
        """
        devedoras = [l for l in linhas if l.amount_residual > 0]
        credoras = [l for l in linhas if l.amount_residual < 0]
        usadas = set()
        pares = []
        for d in devedoras:
            for c in credoras:
                if c.id in usadas:
                    continue
                if abs(d.amount_residual + c.amount_residual) > _TOLERANCIA_PAR:
                    continue
                usadas.add(c.id)
                pares.append({
                    "move_line_ids": [d.id, c.id],
                    "valor": round(d.amount_residual, 2),
                    "mesmo_parceiro": d.partner_id.id == c.partner_id.id,
                    "dias_entre": abs((d.date - c.date).days)
                    if d.date and c.date else None,
                    "debito": self._gz_linha_resumo(d),
                    "credito": self._gz_linha_resumo(c),
                })
                break
        pares.sort(key=lambda p: (not p["mesmo_parceiro"],
                                  p["dias_entre"] or 999))
        return pares[:20]

    # ==================================================================
    # conciliar_linhas — duas fases
    # ==================================================================
    def _gz_validar_linhas(self, ids, company):
        """Confere tudo e não grava nada. Toda saída é erro instrutivo.

        Roda nas DUAS fases. Na segunda porque o plano é um retrato: em
        quinze minutos alguém pode ter conciliado as linhas pela tela, e
        aplicar em cima disso produziria erro nativo sem contexto.
        """
        if len(ids) < 2:
            raise UserError(_(
                "Informe ao menos dois ids em move_line_ids. Conciliação é "
                "entre linhas; uma linha sozinha não tem contra quê."))

        AML = self._gz_env(_MODELO, "update")
        linhas = AML.browse(ids).exists()
        faltando = sorted(set(ids) - set(linhas.ids))
        if faltando:
            raise UserError(_(
                "Linhas não encontradas: %s") % ", ".join(map(str, faltando)))

        rascunhos = linhas.filtered(lambda l: l.parent_state != "posted")
        if rascunhos:
            raise UserError(_(
                "Estes lançamentos não estão postados: %(nomes)s.\n\n"
                "Poste com move_lancar antes — linha de rascunho não tem "
                "efeito contábil para casar.",
                nomes=", ".join(sorted(set(rascunhos.mapped("move_id.name"))))))

        ja = linhas.filtered(lambda l: l.full_reconcile_id or l.reconciled)
        if ja:
            raise UserError(_(
                "Estas linhas já estão totalmente conciliadas: %(nomes)s.\n\n"
                "Use desconciliar_linhas antes, se a intenção é refazer.",
                nomes=", ".join(sorted(set(ja.mapped("move_id.name"))))))

        contas = linhas.mapped("account_id")
        if len(contas) > 1:
            raise UserError(_(
                "As linhas estão em contas diferentes (%(contas)s).\n\n"
                "Conciliação exige uma conta só. Se a intenção era "
                "transferir entre contas, o caminho é um lançamento de "
                "reclassificação, não conciliação.",
                contas=", ".join(contas.mapped("display_name"))))
        self._gz_exigir_conciliavel(contas)

        empresas = linhas.mapped("company_id")
        if len(empresas) > 1 or (company and empresas != company):
            raise UserError(_(
                "As linhas são da(s) empresa(s) %(linhas)s e a operação foi "
                "declarada em %(decl)s.\n\nConciliação acontece dentro de "
                "uma empresa. Se são empresas diferentes de verdade, o Odoo "
                "recusa: mútuo entre elas se resolve com contrapartida de "
                "cada lado.",
                linhas=", ".join(empresas.mapped("display_name")),
                decl=company.display_name if company else "-"))

        # Ao menos um débito e um crédito. Sem isto o `reconcile()` não
        # tem o que casar e devolve silêncio: nenhuma parcial criada,
        # nenhum erro, e o chamador acha que conciliou.
        tem_debito = any(l.amount_residual > 0 for l in linhas)
        tem_credito = any(l.amount_residual < 0 for l in linhas)
        if not (tem_debito and tem_credito):
            raise UserError(_(
                "O conjunto tem só %(lado)s. Conciliação casa débito contra "
                "crédito — com um lado só não há o que compensar, e o "
                "reconcile() nativo não faria nada nem avisaria.",
                lado=_("débitos") if tem_debito else _("créditos")))

        return linhas, contas

    @gz_mcp_tool("conciliar_linhas")
    def _gz_conciliar_linhas(self, params):
        """Concilia duas ou mais linhas de razão da mesma conta."""
        if params.get("token"):
            return self._gz_conciliar_linhas_aplicar(params)
        return self._gz_conciliar_linhas_planejar(params)

    def _gz_conciliar_linhas_planejar(self, params):
        """Primeira fase: mostra o que aconteceria. NADA é gravado."""
        company = self._gz_company()
        ids = [int(i) for i in (params.get("move_line_ids") or [])]
        linhas, conta = self._gz_validar_linhas(ids, company)

        residual = round(sum(linhas.mapped("amount_residual")), 2)
        parcial = abs(residual) >= 0.01
        confirmado = bool(params.get("confirmar_parcial"))

        plano = self.env["gz.mcp.plano"].gz_criar(
            operacao="conciliar_linhas",
            modelo=_MODELO,
            res_ids=linhas.ids,
            valores={
                "account_id": conta.id,
                "company_id": company.id,
                "residual_previsto": residual,
                "confirmar_parcial": confirmado,
            },
            resumo=_("conciliar %(n)s linha(s) na conta %(c)s") % {
                "n": len(linhas), "c": conta.code},
        )

        resultado = self._gz_bloco_empresas()
        resultado.update({
            "plano": True,
            "gravado": False,
            "token": plano.token,
            "conta": conta.display_name,
            "account_id": conta.id,
            "linhas": [self._gz_linha_resumo(l) for l in linhas],
            "soma_debitos": round(
                sum(l.amount_residual for l in linhas
                    if l.amount_residual > 0), 2),
            "soma_creditos": round(
                sum(l.amount_residual for l in linhas
                    if l.amount_residual < 0), 2),
            "residual_previsto": residual,
            "conciliacao_total_prevista": not parcial,
        })
        if parcial and not confirmado:
            resultado["exige_confirmar_parcial"] = True
            resultado["orientacao"] = _(
                "As linhas NÃO se anulam: sobrariam %(r)s em aberto. "
                "Conciliação parcial é legítima — pagamento em parcelas, por "
                "exemplo — mas não pode ser silenciosa. Para aplicar, envie "
                "o token junto com confirmar_parcial=true. Se o resíduo não "
                "era esperado, revise a seleção com conta_linhas_abertas.",
                r=residual)
        else:
            resultado["orientacao"] = _(
                "Confira as linhas acima e chame conciliar_linhas de novo "
                "com token=%(t)s para aplicar. O token vale %(m)s minutos e "
                "uma vez só — e a empresa vem do plano, não precisa repetir "
                "company_id.",
                t=plano.token,
                m=self.env["gz.mcp.plano"]._MINUTOS_VALIDADE)
        return resultado

    def _gz_conciliar_linhas_aplicar(self, params):
        """Segunda fase: grava.

        A empresa vem do PLANO — ver `_gz_resolver_empresas` no
        `ai_tool_core`, que resolve pelo token quando o chamador não
        repete `company_id`. O `plano.company_id` abaixo é o cinto
        sobre o suspensório: se um dia alguém mexer na resolução
        central, esta ferramenta continua validando contra a empresa
        certa.
        """
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            params["token"], operacao="conciliar_linhas", modelo=_MODELO)
        valores = plano.gz_valores
        company = plano.company_id or self._gz_company()

        try:
            linhas, conta = self._gz_validar_linhas(plano.gz_ids, company)

            residual = round(sum(linhas.mapped("amount_residual")), 2)
            if abs(residual) >= 0.01 and not (
                    valores.get("confirmar_parcial")
                    or params.get("confirmar_parcial")):
                raise UserError(_(
                    "Sobrariam %(r)s em aberto e a conciliação parcial não "
                    "foi confirmada.\n\nRepita a chamada com "
                    "confirmar_parcial=true, ou revise a seleção.",
                    r=residual))

            antes = {l.id: round(l.amount_residual, 2) for l in linhas}
            linhas.reconcile()
            # `reconcile()` devolve None: ele delega a `_reconcile_plan`,
            # que não retorna nada. Quem responde pelo resultado é o
            # estado das linhas depois. Reler é a única forma de afirmar
            # o que aconteceu sem supor.
            linhas.invalidate_recordset([
                "reconciled", "amount_residual", "full_reconcile_id",
                "matching_number"])
        except UserError as exc:
            plano.gz_marcar_falha(exc)
            raise
        except Exception as exc:  # noqa: BLE001
            plano.gz_marcar_falha(exc)
            _logger.exception("GZ MCP: conciliar_linhas falhou")
            raise

        totais = linhas.filtered("reconciled")
        full = linhas.mapped("full_reconcile_id")
        resultado = self._gz_bloco_empresas()
        resultado.update({
            "gravado": True,
            "conta": conta.display_name,
            "full_reconcile_id": full[:1].id or False,
            "marcacao": next(
                (l.matching_number for l in linhas if l.matching_number), None),
            "conciliacao_total": len(totais) == len(linhas),
            "linhas_totalmente_conciliadas": len(totais),
            "linhas_informadas": len(linhas),
            "residual_final": round(sum(linhas.mapped("amount_residual")), 2),
            "linhas": [
                dict(self._gz_linha_resumo(l), residual_antes=antes[l.id])
                for l in linhas
            ],
        })
        plano.gz_marcar_aplicado(resultado)
        _logger.info(
            "GZ MCP: conciliar_linhas — empresa %s, conta %s, linhas %s, "
            "full_reconcile %s",
            company.name, conta.code, linhas.ids, full[:1].id)
        return resultado

    # ==================================================================
    # desconciliar_linhas — duas fases
    # ==================================================================
    @gz_mcp_tool("desconciliar_linhas")
    def _gz_desconciliar_linhas(self, params):
        """Desfaz a conciliação das linhas informadas.

        Usa ``_all_reconciled_lines()`` antes de
        ``remove_move_reconcile()`` de propósito: desfazer só as
        informadas deixaria as contrapartes com parcial órfã. É o que o
        botão da tela faz em `action_unreconcile_match_entries`.

        Consequência declarada no plano: o conjunto desfeito pode ser
        MAIOR que o informado, porque conciliação é grupo.
        """
        if params.get("token"):
            return self._gz_desconciliar_aplicar(params)
        return self._gz_desconciliar_planejar(params)

    def _gz_desconciliar_planejar(self, params):
        ids = [int(i) for i in (params.get("move_line_ids") or [])]
        if not ids:
            raise UserError(_("Informe move_line_ids."))

        AML = self._gz_env(_MODELO, "update")
        linhas = AML.browse(ids).exists()
        if not linhas:
            raise UserError(_("Nenhuma das linhas informadas existe."))

        grupo = linhas._all_reconciled_lines()
        alem = grupo - linhas

        plano = self.env["gz.mcp.plano"].gz_criar(
            operacao="desconciliar_linhas",
            modelo=_MODELO,
            res_ids=grupo.ids,
            valores={"informadas": linhas.ids},
            resumo=_("desfazer conciliação de %s linha(s)") % len(grupo),
        )

        resultado = self._gz_bloco_empresas()
        resultado.update({
            "plano": True,
            "gravado": False,
            "token": plano.token,
            "informadas": len(linhas),
            "seriam_afetadas": len(grupo),
            "linhas_extras": [self._gz_linha_resumo(l) for l in alem],
            "linhas": [self._gz_linha_resumo(l) for l in grupo],
            "orientacao": _(
                "Desfazer estas linhas desfaz o grupo inteiro — %(n)s "
                "linha(s) além das informadas, porque a conciliação as "
                "amarra. Fatura que estava paga volta a aparecer na "
                "carteira. Chame de novo com token=%(t)s para aplicar.",
                n=len(alem), t=plano.token),
        })
        return resultado

    def _gz_desconciliar_aplicar(self, params):
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            params["token"], operacao="desconciliar_linhas", modelo=_MODELO)
        AML = self._gz_env(_MODELO, "update")
        grupo = AML.browse(plano.gz_ids).exists()
        if not grupo:
            plano.gz_marcar_falha(_("As linhas do plano não existem mais."))
            raise UserError(_(
                "As linhas do plano não existem mais. Planeje de novo."))

        afetadas = [self._gz_linha_resumo(l) for l in grupo]
        try:
            grupo.remove_move_reconcile()
        except Exception as exc:  # noqa: BLE001
            plano.gz_marcar_falha(exc)
            raise

        resultado = self._gz_bloco_empresas()
        resultado.update({
            "gravado": True,
            "linhas_desconciliadas": len(grupo),
            "linhas": afetadas,
            "observacao": _("As linhas voltaram a ficar em aberto."),
        })
        plano.gz_marcar_aplicado(resultado)
        _logger.info("GZ MCP: desconciliar_linhas — linhas %s", grupo.ids)
        return resultado


# ======================================================================
# Allow-list — liberação de fábrica
# ======================================================================
class AiToolAccessConciliacaoLinhas(models.Model):
    """Abre o gateway para os modelos que estas ferramentas tocam.

    POR QUE EXISTE
    ==============
    O `_seed_default_rules` do `ai.tool.access` semeia apenas LEITURA, e
    apenas uma vez, na primeira instalação do gateway. Um módulo que
    chega depois com ferramenta de escrita nasce bloqueado: o handler
    roda, o `_gz_env` chama `_check_model_access`, e a resposta é "AI
    tools are not allowed to 'write'". Parece defeito de código e não é.

    Decisão do Geovane (19/09/2026): estas ferramentas vêm liberadas de
    fábrica, nas cinco operações.

    POR QUE UMA VEZ SÓ, E NÃO A CADA `-u`
    =====================================
    Mesmo princípio do seed original, com parâmetro de sistema próprio.
    Liberar de fábrica é sobre o ESTADO INICIAL. Se um administrador
    fechar `delete` amanhã, o próximo `-u` não pode reabrir pelas costas
    — permissão que volta sozinha é pior que permissão que nunca
    existiu, porque ninguém desconfia dela.

    Para refazer de propósito, apague o parâmetro
    `gz_mcp.conciliacao_linhas_liberada` em Definições → Técnico →
    Parâmetros do Sistema e atualize o módulo.

    O QUE `delete` SIGNIFICA AQUI — leia antes de usar
    ==================================================
    Conferido no `unlink()` de `account.move.line` do Odoo 19. Ele
    protege as datas de bloqueio fiscal e o balanço do lançamento — o
    `super().unlink()` roda dentro de `_check_balanced`.

    O que ele NÃO faz: não recusa por o lançamento estar postado, e
    chama `self.remove_move_reconcile()` na PRIMEIRA linha do método,
    antes de qualquer verificação. Apagar uma linha desfaz a
    conciliação dela em silêncio, sem passar pelo `desconciliar_linhas`,
    que é justamente quem avisa do tamanho do grupo.
    """
    _inherit = "ai.tool.access"

    # Só os modelos que as ferramentas realmente abrem com `_gz_env`.
    # `account.partial.reconcile` e `account.full.reconcile` NÃO entram:
    # o `reconcile()` e o `remove_move_reconcile()` mexem neles pelo ORM
    # em nome do usuário, e quem manda ali é o ACL do Odoo, não a
    # allow-list do gateway.
    _GZ_MODELOS_CONCILIACAO = ("account.move.line", "account.account")

    @api.model
    def _gz_liberar_conciliacao_linhas(self):
        """Libera as cinco operações nos modelos da conciliação de linhas."""
        params = self.env["ir.config_parameter"].sudo()
        if params.get_param("gz_mcp.conciliacao_linhas_liberada"):
            return

        permissoes = {
            "active": True,
            "allow_read": True,
            "allow_create": True,
            "allow_update": True,
            "allow_delete": True,
            "allow_unlink": True,
        }
        IrModel = self.env["ir.model"].sudo()
        for nome in self._GZ_MODELOS_CONCILIACAO:
            if nome not in self.env:
                _logger.warning(
                    "GZ MCP: modelo %s ausente, liberação ignorada", nome)
                continue
            modelo = IrModel.search([("model", "=", nome)], limit=1)
            if not modelo:
                continue
            # `unique(model_id)` no modelo: é upsert, não create.
            regra = self.sudo().with_context(active_test=False).search(
                [("model_id", "=", modelo.id)], limit=1)
            if regra:
                regra.write(permissoes)
            else:
                self.sudo().create(dict(permissoes, model_id=modelo.id))
            _logger.info(
                "GZ MCP: %s liberado para leitura, criação, alteração, "
                "exclusão e desvínculo", nome)

        params.set_param("gz_mcp.conciliacao_linhas_liberada", "1")
