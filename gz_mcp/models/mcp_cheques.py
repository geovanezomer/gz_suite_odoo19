# -*- coding: utf-8 -*-
"""Cheque pré-datado — configuração e registro.

**Tudo sobre recurso nativo.** O `account_check_printing` (Odoo) traz
`check_number`; o `base_accounting_kit` o estende com o método de
pagamento `pdc` (post-dated cheque), `cheque_reference` e
`effective_date`. E a mecânica que mais importa já está lá: quando o
método é `pdc` e há `effective_date`, o kit usa essa data como data
contábil do lançamento e como `date_maturity` da linha
(`account_payment.py:176-212`).

Ou seja: o cheque entra no fluxo na data em que vai compensar, não na
data em que foi recebido. É exatamente o que o pré-datado exige, e é o
pedaço que ninguém acerta quando implementa por conta.

O que faltava não era código de cheque — era **configuração** e uma
porta pelo assistente.

## Por que a configuração não vem em XML

Nenhum módulo do portfólio cria conta contábil por arquivo de dados, e
com razão:

* são cinco empresas, e um ``<record>`` com ``code`` fixo nasce numa só;
* o plano vem do ``l10n_br``, gerado por template — códigos variam entre
  bases, e fixar ``1.01.02.03`` funciona aqui e colide em outra;
* conta criada por XML fica presa ao ``xmlid``: desinstalar tenta apagá-la
  e falha no meio se já houver movimento.

Daí uma ação idempotente, no mesmo padrão do ``gz_liberar``: procura o
que existe, cria só o que falta, e **deriva o código do plano da
empresa** em vez de inventar.
"""
import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolCheques(models.Model):
    _inherit = "ai.tool"

    #: Marcador nas contas criadas por aqui. Procurar por ele em vez de
    #: por código torna a ação idempotente mesmo que alguém renomeie a
    #: conta depois.
    _GZ_TAG_CHEQUE_RECEBIDO = "gz_cheque_recebido"
    _GZ_TAG_CHEQUE_EMITIDO = "gz_cheque_emitido"

    # ── Configuração ─────────────────────────────────────────────────

    @gz_mcp_tool("cheques_configurar")
    def _gz_cheques_configurar(self, params):
        """Prepara o diário e as contas de cheque pré-datado."""
        token = params.get("token")
        if token:
            return self._gz_cheques_aplicar(token)
        return self._gz_cheques_planejar(params)

    def _gz_cheques_planejar(self, params):
        """Mostra o que seria criado, sem criar.

        Criar conta no plano de uma base em produção não é coisa de um
        clique cego — mesmo motivo do `gravar_lote`. A primeira chamada
        mostra código, nome e tipo de cada conta, e devolve token.
        """
        empresa = self._gz_company()
        reutilizar = bool(params.get("reutilizar_transitorias"))

        plano_contas = []
        if not reutilizar:
            for tag, nome, tipo in (
                (self._GZ_TAG_CHEQUE_RECEBIDO,
                 _("Cheques recebidos a compensar"), "asset_current"),
                (self._GZ_TAG_CHEQUE_EMITIDO,
                 _("Cheques emitidos a compensar"), "liability_current"),
            ):
                existente = self._gz_conta_marcada(empresa, tag)
                if existente:
                    plano_contas.append({
                        "situacao": "existe",
                        "codigo": existente.code,
                        "nome": existente.name,
                        "tipo": tipo,
                    })
                    continue
                codigo = params.get(
                    "codigo_recebido"
                    if tag == self._GZ_TAG_CHEQUE_RECEBIDO
                    else "codigo_emitido"
                ) or self._gz_proximo_codigo(empresa, tipo)
                plano_contas.append({
                    "situacao": "criar",
                    "codigo": codigo,
                    "nome": nome,
                    "tipo": tipo,
                    "tag": tag,
                })

        diario = self._gz_diario_cheques(empresa, criar=False)
        plano = self.env["gz.mcp.plano"].gz_criar(
            operacao="cheques_configurar",
            modelo="account.journal",
            res_ids=[empresa.id],
            valores={"contas": plano_contas, "reutilizar": reutilizar},
            resumo=_("configurar cheques em %s") % empresa.name,
        )

        return {
            "plano": True,
            "empresa": empresa.name,
            "contas": plano_contas,
            "diario": ({"situacao": "existe", "nome": diario.name}
                       if diario else
                       {"situacao": "criar", "nome": _("Cheques")}),
            "reutilizar_transitorias": reutilizar,
            "token": plano.token,
            "expira_em": plano.expira_em,
            "nada_foi_gravado": True,
            "observacao": _(
                "As duas contas têm natureza OPOSTA de propósito: cheque "
                "recebido é um direito (ativo), cheque emitido é uma "
                "obrigação (passivo). Juntá-las numa conta só "
                "compensaria os dois e esconderia ambos.\\n\\n"
                "Com reutilizar_transitorias=true, nenhuma conta é "
                "criada e o cheque usa as contas de pagamentos em "
                "trânsito que o Odoo já mantém — mais simples, mas o "
                "saldo fica misturado com outros pagamentos pendentes."),
        }

    def _gz_cheques_aplicar(self, token):
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="cheques_configurar")
        empresa = self.env["res.company"].browse(plano.gz_ids[0])
        valores = plano.gz_valores
        criados, preservados = [], []

        conta_recebido = conta_emitido = None
        if not valores.get("reutilizar"):
            for item in valores.get("contas", []):
                if item["situacao"] == "existe":
                    preservados.append(item["codigo"])
                    conta = self._gz_conta_marcada(empresa, item.get("tag"))
                else:
                    conta = self._gz_criar_conta(empresa, item)
                    criados.append(item["codigo"])
                if item.get("tag") == self._GZ_TAG_CHEQUE_RECEBIDO or \
                        item.get("tipo") == "asset_current":
                    conta_recebido = conta
                else:
                    conta_emitido = conta

        diario = self._gz_diario_cheques(empresa, criar=True)
        metodos = self._gz_habilitar_pdc(diario, conta_recebido, conta_emitido)

        resultado = {
            "aplicado": True,
            "empresa": empresa.name,
            "contas_criadas": criados,
            "contas_preservadas": preservados,
            "diario": diario.name,
            "metodos_pdc": metodos,
            "aviso": _(
                "Configurado. Ao registrar um cheque, informe SEMPRE o "
                "effective_date (data do 'bom para') — é ela que coloca "
                "o cheque no fluxo de caixa na data certa. Em branco, o "
                "valor entra na data de hoje, silenciosamente."),
        }
        plano.gz_marcar_aplicado(resultado)
        return resultado

    def _gz_conta_marcada(self, empresa, tag):
        """Conta criada por esta ferramenta, achada pelo marcador.

        Procurar pelo marcador e não pelo código torna a ação
        idempotente mesmo que alguém renomeie ou renumere a conta.
        """
        if not tag:
            return None
        Conta = self.env["account.account"].sudo()
        dominio = [("code", "!=", False)]
        campo_empresa = ("company_ids" if "company_ids" in Conta._fields
                         else "company_id")
        dominio.append((campo_empresa, "in", empresa.ids)
                       if campo_empresa == "company_ids"
                       else (campo_empresa, "=", empresa.id))
        return Conta.search(
            dominio + [("gz_marcador", "=", tag)], limit=1) \
            if "gz_marcador" in Conta._fields else Conta.search(
                dominio + [("name", "ilike", tag)], limit=1)

    def _gz_proximo_codigo(self, empresa, tipo):
        """Deriva o código do plano da empresa, sem inventar.

        Pega a última conta do mesmo tipo e soma um. Se não houver
        nenhuma — plano incompleto — a ferramenta pede o código em vez
        de chutar: código errado no plano é mais caro de desfazer que
        uma pergunta a mais.
        """
        # COM a empresa (26/09/2026): no Odoo 19 o código da conta é POR
        # EMPRESA — sem o contexto, `code` vinha vazio e a ferramenta dizia
        # que o plano não tinha conta do tipo, com o plano completo.
        Conta = self._gz_env("account.account", "read").with_company(empresa)
        irmas = Conta.search(
            [("account_type", "=", tipo),
             ("company_ids", "in", empresa.ids)], order="code desc", limit=1)
        if not irmas or not irmas.code:
            raise UserError(_(
                "Não há conta do tipo '%(tipo)s' no plano para derivar o "
                "código.\\n\\nInforme codigo_recebido e codigo_emitido "
                "explicitamente — inventar código no plano de contas é "
                "mais caro de desfazer que uma pergunta a mais."
            ) % {"tipo": tipo})
        base = irmas.code
        digitos = "".join(c for c in base if c.isdigit())
        if not digitos:
            raise UserError(_(
                "Não foi possível derivar o próximo código a partir de "
                "'%s'. Informe o código explicitamente.") % base)
        proximo = str(int(digitos) + 1).zfill(len(digitos))
        # Preserva a pontuação do plano (1.01.02.03 vira 1.01.02.04).
        saida, i = [], 0
        for ch in base:
            if ch.isdigit():
                saida.append(proximo[i])
                i += 1
            else:
                saida.append(ch)
        return "".join(saida)

    def _gz_criar_conta(self, empresa, item):
        """Cria a conta, ou vincula a que já existe.

        Dois cuidados que o Odoo 19 exige e a versão anterior não tinha:

        **O `code` virou campo computado por empresa.** Ele é apoiado em
        `code_mapping_ids`/`code_store`, e numa base multiempresa cada
        empresa pode ter um código próprio para a mesma conta. Passar
        `code` no `create` não persiste: a escrita precisa acontecer com
        a empresa resolvida no contexto. O resultado era conta criada
        com código VAZIO — que não ordena no balancete, não classifica
        no grupo e sai sem referência na exportação para o contador.

        **Plano de contas compartilhado.** Com `company_ids`, a mesma
        conta serve as cinco empresas. Criar de novo para a segunda
        empresa esbarra na unicidade do código e aborta a configuração
        inteira. Aqui a conta existente é ACRESCENTADA à empresa, que é
        o que o compartilhamento pede.
        """
        Conta = self._gz_env("account.account", "create")
        multi = "company_ids" in Conta._fields

        # Já existe no plano? Então vincula, não duplica.
        existente = Conta.sudo().with_context(active_test=False).search(
            [("code", "=", item["codigo"])], limit=1)
        if existente:
            if multi and empresa.id not in existente.company_ids.ids:
                existente.sudo().company_ids = [(4, empresa.id)]
                _logger.info(
                    "GZ cheques: conta %s ja existia; empresa %s vinculada.",
                    item["codigo"], empresa.name)
            return existente

        vals = {
            "name": item["nome"],
            "account_type": item["tipo"],
            "reconcile": True,  # transitória PRECISA ser conciliável
        }
        if multi:
            vals["company_ids"] = [(6, 0, empresa.ids)]
        else:
            vals["company_id"] = empresa.id

        conta = Conta.with_company(empresa).create(vals)
        # O código vai num write SEPARADO, com a empresa no contexto.
        # No create ele se perde: o compute ainda não tem empresa para
        # resolver o mapeamento.
        conta.with_company(empresa).sudo().code = item["codigo"]

        if not conta.with_company(empresa).code:
            raise UserError(_(
                "A conta '%(nome)s' foi criada sem código.\n\n"
                "No Odoo 19 o código é por empresa e depende do contexto "
                "na gravação. Conta sem código não ordena no balancete "
                "nem sai na exportação — corrija antes de usar."
            ) % {"nome": item["nome"]})

        _logger.info("GZ cheques: conta %s criada em %s.",
                     item["codigo"], empresa.name)
        return conta

    def _gz_diario_cheques(self, empresa, criar=False):
        """Diário dedicado. Um só para os dois sentidos.

        Dois diários separados seriam mais puros e menos legíveis: com um,
        "quanto tenho em cheque" é uma consulta; com dois, é uma soma.
        As contas transitórias é que separam entrada de saída.
        """
        Diario = self.env["account.journal"].sudo()
        diario = Diario.search([
            ("company_id", "=", empresa.id),
            ("code", "=", "CHQ"),
        ], limit=1)
        if diario or not criar:
            return diario
        diario = Diario.with_company(empresa).create({
            "name": _("Cheques"),
            "code": "CHQ",
            "type": "bank",
            "company_id": empresa.id,
        })
        # O Odoo cria sozinho a conta padrão do diário — e, no 19, ela
        # nasce SEM CÓDIGO pelo mesmo motivo das outras: o `code` é
        # computado por empresa e não se resolve durante o create em
        # cascata. Sem isto ficava uma conta "Cheques" solta no plano,
        # fora de qualquer grupo, invisível no balancete ordenado.
        conta_padrao = diario.default_account_id
        if conta_padrao and not conta_padrao.with_company(empresa).code:
            try:
                conta_padrao.with_company(empresa).sudo().code = \
                    self._gz_proximo_codigo(empresa, conta_padrao.account_type)
            except UserError:
                _logger.warning(
                    "GZ cheques: conta padrão do diário CHQ de %s ficou sem "
                    "código; informe manualmente.", empresa.name)
        return diario

    def _gz_habilitar_pdc(self, diario, conta_recebido, conta_emitido):
        """Liga o método `pdc` na entrada e na saída do diário.

        Sem isso o campo `effective_date` não aparece na tela, e o
        cheque vira pagamento comum — perdendo justamente a data do bom
        para, que é o motivo de existir o método.
        """
        Metodo = self.env["account.payment.method"].sudo()
        Linha = self.env["account.payment.method.line"].sudo()
        habilitados = []

        for tipo, conta in (("inbound", conta_recebido),
                            ("outbound", conta_emitido)):
            metodo = Metodo.search(
                [("code", "=", "pdc"), ("payment_type", "=", tipo)], limit=1)
            if not metodo:
                _logger.info(
                    "GZ cheques: método pdc %s indisponível — o "
                    "base_accounting_kit pode não estar instalado.", tipo)
                continue
            existente = Linha.search([
                ("journal_id", "=", diario.id),
                ("payment_method_id", "=", metodo.id)], limit=1)
            vals = {"payment_method_id": metodo.id,
                    "journal_id": diario.id}
            if conta and "payment_account_id" in Linha._fields:
                vals["payment_account_id"] = conta.id
            if existente:
                existente.write(vals)
            else:
                Linha.create(vals)
            habilitados.append(tipo)
        return habilitados

    # ── Registro do cheque ───────────────────────────────────────────

    @gz_mcp_tool("cheque_registrar")
    def _gz_cheque_registrar(self, params):
        """Registra cheque recebido ou emitido, com data do bom para."""
        empresa = self._gz_company()
        Payment = self._gz_env("account.payment", "create")

        sentido = (params.get("sentido") or "").strip().lower()
        if sentido not in ("recebido", "emitido"):
            raise UserError(_(
                "Informe sentido: 'recebido' (cheque de cliente) ou "
                "'emitido' (cheque que você passou)."))

        bom_para = params.get("bom_para")
        if not bom_para:
            raise UserError(_(
                "Informe bom_para — a data em que o cheque compensa.\\n\\n"
                "Sem ela o valor entra no caixa na data de HOJE, e a "
                "projeção passa a mostrar dinheiro que ainda não existe. "
                "É o erro que o cheque pré-datado provoca quando é "
                "tratado como pagamento comum."))
        if isinstance(bom_para, str):
            bom_para = fields.Date.to_date(bom_para)

        valor = abs(float(params.get("valor") or 0.0))
        if not valor:
            raise UserError(_("Informe o valor do cheque."))
        if not params.get("partner_id"):
            raise UserError(_("Informe partner_id."))

        diario = self._gz_diario_cheques(empresa, criar=False)
        if not diario:
            raise UserError(_(
                "Não há diário de cheques configurado nesta empresa.\\n\\n"
                "Use cheques_configurar primeiro."))

        metodo = self._gz_linha_pdc(diario, sentido)
        self._gz_verificar_alcada(
            valor,
            _("Cheque %(s)s nº %(n)s") % {
                "s": sentido, "n": params.get("numero") or "?"},
            detalhes={_("Bom para"): str(bom_para),
                      _("Valor"): "%.2f" % valor},
        )

        vals = {
            "payment_type": "inbound" if sentido == "recebido" else "outbound",
            "partner_type": ("customer" if sentido == "recebido"
                             else "supplier"),
            "partner_id": int(params["partner_id"]),
            "amount": valor,
            "date": params.get("data") or fields.Date.context_today(self),
            "journal_id": diario.id,
            "memo": params.get("descricao") or _("Cheque"),
            "company_id": empresa.id,
        }
        if metodo:
            vals["payment_method_line_id"] = metodo.id
        pagamento = Payment.create(vals)

        # Os campos do kit são gravados DEPOIS do create: `effective_date`
        # entra no cálculo da data contábil, e o kit sincroniza o
        # lançamento ao gravá-lo (ver `_get_trigger_fields_to_synchronize`).
        extras = {}
        if "effective_date" in pagamento._fields:
            extras["effective_date"] = bom_para
        if params.get("numero") and "check_number" in pagamento._fields:
            extras["check_number"] = str(params["numero"])
        if params.get("referencia") and "cheque_reference" in pagamento._fields:
            extras["cheque_reference"] = params["referencia"]
        if extras:
            pagamento.write(extras)
        elif "effective_date" not in pagamento._fields:
            raise UserError(_(
                "Este banco de dados não tem o campo 'effective_date' em "
                "account.payment — o suporte a cheque pré-datado vem do "
                "base_accounting_kit, que não parece instalado."))

        if params.get("auto_post", True):
            pagamento.action_post()

        return {
            "sucesso": True,
            "payment_id": pagamento.id,
            "nome": pagamento.name,
            "sentido": sentido,
            "numero": params.get("numero") or "",
            "bom_para": str(bom_para),
            "valor": round(valor, 2),
            "estado": pagamento.state,
            "diario": diario.name,
            **self._gz_bloco_empresas(),
            "aviso": _(
                "Cheque registrado com data contábil em %(data)s. Ele fica "
                "na conta transitória até compensar no extrato — a "
                "conciliação é a mesma de qualquer pagamento. Se voltar, "
                "use pagamento_cancelar: o título retorna à carteira."
            ) % {"data": bom_para},
        }

    def _gz_linha_pdc(self, diario, sentido):
        tipo = "inbound" if sentido == "recebido" else "outbound"
        return self.env["account.payment.method.line"].sudo().search([
            ("journal_id", "=", diario.id),
            ("payment_method_id.code", "=", "pdc"),
            ("payment_type", "=", tipo),
        ], limit=1)
