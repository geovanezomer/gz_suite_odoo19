# -*- coding: utf-8 -*-
"""Fluxo de conciliação: as ações que faltavam.

Escrito depois de olhar como Xero e QuickBooks organizam esta tela. Os
dois convergem para o mesmo conjunto de ações, e nós tínhamos duas de
quatro:

===============  ==========================  ====================
Xero             O que resolve               Nosso equivalente
===============  ==========================  ====================
Match            fatura já registrada        ``conciliar_aplicar``
Create           transação que não existe    ``extrato_lancar``
**Transfer**     dinheiro entre contas       ``extrato_transferir``
**Discuss**      "não sei o que é isto"      ``extrato_adiar``
===============  ==========================  ====================

## Por que a transferência é a mais séria das que faltavam

Dizer ao sistema que a linha é transferência **impede que ela seja
contada como receita ou despesa**. Sem isso, mover R$ 20.000 da conta
corrente para a poupança classificaria a saída como despesa e a entrada
como receita — inflando os dois lados do resultado em R$ 20.000, num
lançamento que não mudou o patrimônio em nada.

O `extrato_lancar` sozinho permitiria exatamente esse erro, e ele não
produz mensagem nenhuma: os números ficam plausíveis.

## Por que adiar não é o mesmo que deixar pendente

No Xero, a nota do Discuss é para o caso de você não saber o que a linha
é — e **nada é conciliado até resolver**.

Hoje uma linha ou é classificada ou fica pendente sem explicação, e o
bloco de pendências não distingue "esquecida" de "aguardando resposta do
sócio". Marcar com motivo e prazo transforma a segunda em item
acompanhado em vez de item ignorado.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolExtratoFluxo(models.Model):
    _inherit = "ai.tool"

    _GZ_LOTE_EXTRATO_MAX = 100

    # ── Transferência entre contas próprias ──────────────────────────

    @gz_mcp_tool("extrato_transferir")
    def _gz_extrato_transferir(self, params):
        """Classifica a linha como transferência entre contas próprias."""
        token = params.get("token")
        if token:
            return self._gz_transferir_aplicar(token)

        linha = self._gz_linha_do_extrato(params)
        suspensa = self._gz_linha_suspensa(linha)
        if not suspensa:
            raise UserError(_(
                "A linha não tem valor pendente — pode já estar "
                "conciliada."))

        destino = self._gz_diario_destino(params, linha)
        conta = self._gz_conta_de_transito(destino, linha)

        plano = self.env["gz.mcp.plano"].gz_criar(
            operacao="extrato_transferir",
            modelo="account.bank.statement.line",
            res_ids=[linha.id],
            valores={"journal_destino_id": destino.id,
                     "account_id": conta.id,
                     "descricao": params.get("descricao") or ""},
            resumo=_("transferência de %(o)s para %(d)s") % {
                "o": linha.journal_id.name, "d": destino.name},
        )
        return {
            "plano": True,
            "statement_line_id": linha.id,
            "valor": round(abs(float(linha.amount)), 2),
            "origem": linha.journal_id.name,
            "destino": destino.name,
            "conta_de_transito": "%s %s" % (conta.code, conta.name),
            "token": plano.token,
            "expira_em": plano.expira_em,
            "nada_foi_gravado": True,
            "por_que_importa": _(
                "Classificar transferência como despesa ou receita infla "
                "os dois lados do resultado por um valor que não mudou o "
                "patrimônio. E o erro não produz mensagem: os números "
                "ficam plausíveis."),
            "lembrete": _(
                "A linha correspondente no extrato de %s também precisa "
                "ser conciliada contra a mesma conta de trânsito. As duas "
                "se anulam quando ambas chegarem.") % destino.name,
        }

    def _gz_transferir_aplicar(self, token):
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="extrato_transferir")
        # Contexto de empresa DO PLANO, nao da sessao — ver
        # `_gz_modelo_do_plano` em mcp_lote.py. Linha de extrato e
        # sempre de uma empresa; sem isto o aplicar falha por acesso
        # quando o token foi emitido para uma filial.
        StLine = self._gz_env("account.bank.statement.line", "update")
        if plano.company_id:
            StLine = StLine.with_context(
                allowed_company_ids=[plano.company_id.id],
            ).with_company(plano.company_id)
        linha = StLine.browse(plano.gz_ids[0]).exists()
        if not linha:
            plano.gz_marcar_falha("linha sumiu")
            raise UserError(_("A linha de extrato já não existe."))
        suspensa = self._gz_linha_suspensa(linha)
        if not suspensa:
            plano.gz_marcar_falha("já conciliada")
            raise UserError(_("A linha já foi conciliada. Nada mudou."))

        valores = plano.gz_valores
        destino = self.env["account.journal"].browse(
            valores["journal_destino_id"])
        rateio = [{
            "account_id": valores["account_id"],
            "conta": "",
            "valor": abs(float(linha.amount)),
            "descricao": valores.get("descricao")
            or _("Transferência %(o)s → %(d)s") % {
                "o": linha.journal_id.name, "d": destino.name},
        }]
        try:
            self._gz_reclassificar(linha, suspensa, rateio, None)
            par = self._gz_casar_outra_perna(
                linha, self.env["account.account"].browse(
                    valores["account_id"]))
        except Exception as exc:  # noqa: BLE001
            plano.gz_marcar_falha(exc)
            raise UserError(_(
                "Falha ao registrar a transferência: %s\n\nRevertido "
                "inteiro.") % str(exc)[:400]) from exc

        resultado = {
            "aplicado": True,
            "statement_line_id": linha.id,
            "origem": linha.journal_id.name,
            "destino": destino.name,
            "valor": round(abs(float(linha.amount)), 2),
            "metodo": "transferencia",
            "casada_com": par or False,
            **self._gz_bloco_empresas(),
            "proximas_pendentes": self._gz_proximas_pendentes(linha),
            "aviso": _(
                "Transferência registrada na conta de trânsito. Quando a "
                "linha correspondente aparecer no extrato de %s, concilie "
                "contra a MESMA conta — as duas se anulam e o saldo da "
                "conta de trânsito volta a zero. Saldo residual ali "
                "significa transferência com uma perna só."
            ) % destino.name,
        }
        plano.gz_marcar_aplicado(resultado)
        return resultado

    def _gz_diario_destino(self, params, linha):
        Diario = self._gz_env("account.journal", "read")
        if params.get("journal_destino_id"):
            destino = Diario.browse(
                int(params["journal_destino_id"])).exists()
        elif params.get("journal_destino_code"):
            destino = Diario.search([
                ("code", "=", params["journal_destino_code"]),
                ("company_id", "=", linha.company_id.id)], limit=1)
        else:
            disponiveis = Diario.search([
                ("type", "in", ("bank", "cash")),
                ("company_id", "=", linha.company_id.id),
                ("id", "!=", linha.journal_id.id)])
            raise UserError(_(
                "Informe o diário de destino.\n\nDisponíveis: %s"
            ) % ", ".join("%s (%s)" % (d.name, d.code)
                          for d in disponiveis) or _("nenhum"))
        if not destino:
            raise UserError(_("Diário de destino não encontrado."))
        if destino == linha.journal_id:
            raise UserError(_(
                "Origem e destino são o mesmo diário. Uma transferência "
                "para si mesma não move dinheiro nenhum."))
        return destino

    def _gz_conta_de_transito(self, destino, linha):
        """Conta que segura o valor até a outra perna chegar.

        B20 (09/10/2026): é a conta de TRÂNSITO da empresa
        (`res.company.transfer_account_id`, 1.01.01.12.00 na Convsul).
        Antes era a conta do banco de destino — e a linha do extrato do
        destino debita o mesmo banco quando chega: o dinheiro era contado
        duas vezes, e o saldo do destino subia antes de o dinheiro chegar.

        Sem conta de trânsito configurada, recusa dizendo onde configurar:
        cair na transitória da origem esconderia a falta."""
        conta = linha.company_id.transfer_account_id
        if conta:
            return conta
        raise UserError(_(
            "A empresa %s não tem conta de transferência entre bancos "
            "configurada.\n\nConfigure em Contabilidade → Configurações → "
            "Lançamentos padrão → Transferência interna (a conta "
            "1.01.01.12.00 Transferência de liquidez, na Convsul) e "
            "planeje de novo.") % linha.company_id.name)

    def _gz_casar_outra_perna(self, linha, conta):
        """Casa a perna desta linha na conta de trânsito com a perna
        oposta já lançada no destino, se houver (B20). Sem ela, a perna
        fica aberta e casa quando a outra chegar."""
        minha = linha.move_id.line_ids.filtered(
            lambda l: l.account_id == conta and not l.reconciled)
        if not minha or not conta.reconcile:
            return False
        minha = minha[:1]
        outra = self.env["account.move.line"].sudo().search([
            ("company_id", "=", linha.company_id.id),
            ("account_id", "=", conta.id),
            ("parent_state", "=", "posted"),
            ("reconciled", "=", False),
            ("move_id", "!=", linha.move_id.id),
            ("balance", "=", -minha.balance),
        ], order="date desc", limit=1)
        if not outra:
            return False
        (minha | outra).reconcile()
        return outra.move_id.name

    # ── Adiar com motivo ─────────────────────────────────────────────

    @gz_mcp_tool("extrato_adiar")
    def _gz_extrato_adiar(self, params):
        """Marca a linha como 'não sei o que é', com motivo e prazo.

        Não concilia nada — é o ponto. A linha continua pendente, mas
        deixa de ser indistinguível de uma esquecida.

        Grava no chatter do lançamento do extrato e cria atividade para
        quem vai investigar. O chatter é a trilha; a atividade é o
        lembrete.
        """
        linha = self._gz_linha_do_extrato(params)
        motivo = (params.get("motivo") or "").strip()
        if not motivo:
            raise UserError(_(
                "Informe o motivo.\n\nAdiar sem dizer por quê produz "
                "exatamente a pendência sem explicação que esta "
                "ferramenta existe para evitar."))

        prazo = params.get("prazo")
        if isinstance(prazo, str) and prazo:
            prazo = fields.Date.to_date(prazo)
        elif not prazo:
            prazo = fields.Date.add(fields.Date.context_today(self), days=7)

        documento = linha.move_id or linha
        corpo = _(
            "<b>Linha adiada na conciliação.</b><br/>"
            "Valor: %(v).2f<br/>Descrição no extrato: %(d)s<br/>"
            "Motivo: %(m)s"
        ) % {"v": float(linha.amount),
             "d": linha.payment_ref or "", "m": motivo}
        try:
            from markupsafe import Markup
            documento.message_post(body=Markup(corpo))
            documento.activity_schedule(
                "mail.mail_activity_data_todo",
                date_deadline=prazo,
                summary=_("Conciliação: identificar lançamento"),
                note=corpo,
                user_id=(int(params["responsavel_id"])
                         if params.get("responsavel_id") else self.env.uid),
            )
        except Exception as exc:  # noqa: BLE001
            _logger.exception("GZ extrato: falha ao adiar a linha %s",
                              linha.id)
            raise UserError(_(
                "Não foi possível registrar o adiamento: %s"
            ) % str(exc)[:300]) from exc

        return {
            "sucesso": True,
            "statement_line_id": linha.id,
            "valor": round(float(linha.amount), 2),
            "motivo": motivo,
            "prazo": str(prazo),
            "conciliado": False,
            **self._gz_bloco_empresas(),
            "proximas_pendentes": self._gz_proximas_pendentes(linha),
            "aviso": _(
                "NADA foi conciliado — é o ponto. A linha continua "
                "pendente, agora com motivo e prazo, e a atividade "
                "lembra de voltar. Siga com as próximas."),
        }

    # ── Lote: mesma conta para várias linhas ─────────────────────────

    @gz_mcp_tool("extrato_lancar_lote")
    def _gz_extrato_lancar_lote(self, params):
        """Mesma classificação para várias linhas de uma vez.

        O *cash coding* do Xero. Trinta tarifas de R$ 2,90 no mês viram
        uma operação em vez de trinta.

        Duas fases, como todo lote: a primeira mostra o que seria
        classificado e devolve token.
        """
        token = params.get("token")
        if token:
            return self._gz_lote_extrato_aplicar(token)

        linhas = self._gz_linhas_do_lote(params)
        if not linhas:
            return {"plano": True, "afetadas": 0,
                    "aviso": _("Nenhuma linha corresponde ao critério.")}

        conta = self._gz_conta_do_rateio(
            {"conta": params.get("conta"),
             "account_id": params.get("account_id")}, 1)

        total = sum(abs(float(l.amount)) for l in linhas)
        self._gz_verificar_alcada(
            total,
            _("Classificação em lote de %s linha(s) de extrato")
            % len(linhas),
            detalhes={_("Conta"): conta.code,
                      _("Valor total"): "%.2f" % total},
        )
        self._gz_alcada_por_contagem(
            len(linhas), "account.bank.statement.line", "classificar")

        plano = self.env["gz.mcp.plano"].gz_criar(
            operacao="extrato_lote",
            modelo="account.bank.statement.line",
            res_ids=linhas.ids,
            valores={"account_id": conta.id,
                     "partner_id": params.get("partner_id"),
                     "descricao": params.get("descricao") or ""},
            resumo=_("classificar %(n)s linha(s) em %(c)s") % {
                "n": len(linhas), "c": conta.code},
        )
        return {
            "plano": True,
            "afetadas": len(linhas),
            "conta": "%s %s" % (conta.code, conta.name),
            "valor_total": round(total, 2),
            "amostra": [{
                "statement_line_id": l.id,
                "data": str(l.date),
                "descricao": l.payment_ref or "",
                "valor": round(float(l.amount), 2),
            } for l in linhas[:10]],
            "token": plano.token,
            "expira_em": plano.expira_em,
            "nada_foi_gravado": True,
            **self._gz_bloco_empresas(),
            "revisao_obrigatoria": _(
                "São %s linhas indo para a MESMA conta. Confira a amostra "
                "acima com o usuário: classificação em lote errada é "
                "trabalhosa de desfazer, uma linha por vez."
            ) % len(linhas) if len(linhas) > 10 else None,
        }

    def _gz_linhas_do_lote(self, params):
        """Seleciona por ids ou por descrição parecida.

        A seleção por descrição é o que torna a ferramenta útil: "todas
        as linhas com TARIFA no texto" é como o operador pensa, não uma
        lista de ids.
        """
        # Aqui NAO ha plano ainda: e a fase de PLANEJAMENTO, e a
        # empresa vem de `params`. O contexto do plano so importa na
        # aplicacao do token.
        StLine = self._gz_env("account.bank.statement.line", "update")
        if params.get("ids"):
            linhas = StLine.browse(
                [int(i) for i in params["ids"]]).exists()
        else:
            descricao = (params.get("descricao_contem") or "").strip()
            if not descricao:
                raise UserError(_(
                    "Informe 'ids' ou 'descricao_contem'.\n\nSem critério "
                    "não há como saber quais linhas classificar."))
            dominio = [
                ("is_reconciled", "=", False),
                ("payment_ref", "ilike", descricao),
            ]
            if params.get("journal_id"):
                dominio.append(
                    ("journal_id", "=", int(params["journal_id"])))
            if params.get("valor_exato") is not None:
                dominio.append(
                    ("amount", "=", float(params["valor_exato"])))
            linhas = StLine.search(
                dominio, order="date, id", limit=self._GZ_LOTE_EXTRATO_MAX)

        pendentes = linhas.filtered(lambda l: not l.is_reconciled)
        if len(pendentes) > self._GZ_LOTE_EXTRATO_MAX:
            raise UserError(_(
                "São %(n)s linhas, acima do teto de %(t)s por chamada.\n\n"
                "O próprio Xero recomenda menos de 100 por vez — acima "
                "disso o operador deixa de conferir e passa a confiar."
            ) % {"n": len(pendentes), "t": self._GZ_LOTE_EXTRATO_MAX})
        return pendentes

    def _gz_lote_extrato_aplicar(self, token):
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="extrato_lote")
        # Contexto de empresa DO PLANO, nao da sessao — ver
        # `_gz_modelo_do_plano` em mcp_lote.py. Linha de extrato e
        # sempre de uma empresa; sem isto o aplicar falha por acesso
        # quando o token foi emitido para uma filial.
        StLine = self._gz_env("account.bank.statement.line", "update")
        if plano.company_id:
            StLine = StLine.with_context(
                allowed_company_ids=[plano.company_id.id],
            ).with_company(plano.company_id)
        linhas = StLine.browse(plano.gz_ids).exists()
        valores = plano.gz_valores

        aplicadas, impedidas = [], []
        for linha in linhas:
            suspensa = self._gz_linha_suspensa(linha)
            if not suspensa:
                impedidas.append({
                    "statement_line_id": linha.id,
                    "motivo": _("já conciliada"),
                })
                continue
            rateio = [{
                "account_id": valores["account_id"],
                "conta": "",
                "valor": abs(float(linha.amount)),
                "descricao": valores.get("descricao")
                or linha.payment_ref or "",
            }]
            try:
                self._gz_reclassificar(
                    linha, suspensa, rateio, valores.get("partner_id"))
                aplicadas.append(linha.id)
            except Exception as exc:  # noqa: BLE001
                # Uma linha problemática não derruba as outras — mas
                # aparece no retorno. Silenciar aqui seria dizer "50
                # classificadas" quando foram 47.
                _logger.exception(
                    "GZ extrato lote: falha na linha %s", linha.id)
                impedidas.append({
                    "statement_line_id": linha.id,
                    "motivo": str(exc)[:200],
                })

        resultado = {
            "aplicado": True,
            "classificadas": len(aplicadas),
            "impedidas": impedidas,
            **self._gz_bloco_empresas(),
        }
        if impedidas:
            resultado["aviso"] = _(
                "%(ok)s classificada(s), %(nao)s impedida(s). As "
                "impedidas estão listadas com o motivo — NÃO conte o "
                "lote como concluído."
            ) % {"ok": len(aplicadas), "nao": len(impedidas)}
        plano.gz_marcar_aplicado(resultado)
        return resultado

    # ── Virar regra ──────────────────────────────────────────────────

    @gz_mcp_tool("extrato_virar_regra")
    def _gz_extrato_virar_regra(self, params):
        """Cria um account.reconcile.model a partir do padrão da linha.

        É a saída do trabalho manual, e não a sua automação pela metade:
        a partir daqui o Odoo classifica sozinho, sem passar pelo
        assistente.

        Usa o `account.reconcile.model` NATIVO — o mesmo que o
        `_gz_regra_configurada` já consulta na pontuação. Não há
        mecanismo próprio: o que faltava era criar.
        """
        token = params.get("token")
        Modelo = self._gz_env("account.reconcile.model", "create")

        # Com token, TUDO vem do plano — o padrão, a conta e o nome
        # foram decididos na fase 1 e não são reenviados.
        #
        # A primeira versão exigia `padrao` antes de resgatar, e a
        # aplicação morria com "Informe 'padrao'..." mesmo tendo um
        # token válido em mãos. Ordem errada, não regra errada.
        if token:
            return self._gz_regra_aplicar(token, Modelo)

        padrao = (params.get("padrao") or "").strip()
        if not padrao:
            linha_id = params.get("statement_line_id")
            if not linha_id:
                raise UserError(_(
                    "Informe 'padrao' (texto a procurar na descrição) ou "
                    "'statement_line_id' para derivá-lo da linha."))
            linha = self._gz_linha_do_extrato(params)
            padrao = self._gz_padrao_da_descricao(linha.payment_ref or "")

        conta = self._gz_conta_do_rateio(
            {"conta": params.get("conta"),
             "account_id": params.get("account_id")}, 1)
        nome = params.get("nome") or _("Auto: %s") % padrao
        ocorrencias = self._gz_contar_ocorrencias(padrao, params)

        plano = self.env["gz.mcp.plano"].gz_criar(
            operacao="extrato_regra",
            modelo="account.reconcile.model",
            res_ids=[],
            valores={"padrao": padrao, "account_id": conta.id,
                     "nome": nome,
                     "journal_id": params.get("journal_id")},
            resumo=_("regra '%s'") % nome,
        )
        return {
            "plano": True,
            "nome": nome,
            "padrao": padrao,
            "conta": "%s %s" % (conta.code, conta.name),
            "ocorrencias_no_historico": ocorrencias,
            "token": plano.token,
            "expira_em": plano.expira_em,
            "nada_foi_gravado": True,
            "aviso": _(
                "A regra passará a classificar AUTOMATICAMENTE toda "
                "linha futura cuja descrição contenha '%(p)s'. "
                "Padrão largo demais captura o que não devia — "
                "confira as %(n)s ocorrência(s) encontradas no "
                "histórico antes de confirmar."
            ) % {"p": padrao, "n": ocorrencias},
        }

    def _gz_regra_aplicar(self, token, Modelo):
        """Cria a regra a partir do plano resgatado."""
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="extrato_regra")
        valores = plano.gz_valores

        # **Campos conferidos contra o modelo, não supostos.**
        #
        # A primeira versão passava `rule_type="writeoff_suggestion"` e
        # o Odoo 19 respondeu `Invalid field 'rule_type' in
        # 'account.reconcile.model'` — o campo foi removido.
        #
        # E o sinal estava aqui o tempo todo: o `_gz_regra_casa` deste
        # mesmo módulo lê `match_label`, `match_label_param`,
        # `match_journal_ids` e `line_ids`, e NENHUM `rule_type`. Quem
        # escreveu aquele método já sabia; eu supus a API em vez de ler
        # o código ao lado.
        #
        # Montar a partir de `_fields` torna a criação resistente à
        # próxima mudança: campo que não existe é ignorado em vez de
        # derrubar a ferramenta.
        campos = Modelo._fields
        vals = {"name": valores["nome"]}
        opcionais = {
            "match_label": "contains",
            "match_label_param": valores["padrao"],
            "company_id": self.env.company.id,
        }
        for campo, valor in opcionais.items():
            if campo in campos:
                vals[campo] = valor

        linha_vals = {"account_id": valores["account_id"]}
        Linha = self.env["account.reconcile.model.line"]
        for campo, valor in (("amount_type", "percentage"),
                             ("amount_string", "100"),
                             ("label", valores["nome"])):
            if campo in Linha._fields:
                linha_vals[campo] = valor
        vals["line_ids"] = [(0, 0, linha_vals)]

        if valores.get("journal_id") and "match_journal_ids" in campos:
            vals["match_journal_ids"] = [(6, 0, [int(valores["journal_id"])])]
        regra = Modelo.create(vals)

        resultado = {
            "aplicado": True,
            "reconcile_model_id": regra.id,
            "nome": regra.name,
            "padrao": valores["padrao"],
            **self._gz_bloco_empresas(),
            "aviso": _(
                "Regra criada. Confira o comportamento em Contabilidade "
                "→ Configuração → Modelos de conciliação antes de "
                "confiar nela: acompanhe algumas semanas para ver se o "
                "padrão captura só o que devia."),
        }
        plano.gz_marcar_aplicado(resultado)
        return resultado

    @api.model
    def _gz_padrao_da_descricao(self, descricao):
        """Extrai o trecho estável da descrição do extrato.

        Descrição de extrato costuma ser 'TARIFA PACOTE SERVICOS 08/2026'
        — o mês muda todo mês. Ficar com as primeiras palavras e
        descartar o que tem dígito produz um padrão que casa nas
        próximas vezes.

        Não é perfeito, e por isso a fase de plano mostra quantas
        ocorrências o padrão encontrou no histórico: um número absurdo
        denuncia padrão largo demais.
        """
        palavras = []
        for palavra in (descricao or "").split():
            if any(c.isdigit() for c in palavra):
                break
            palavras.append(palavra)
            if len(palavras) >= 3:
                break
        return " ".join(palavras) or (descricao or "")[:20]

    def _gz_contar_ocorrencias(self, padrao, params):
        dominio = [("payment_ref", "ilike", padrao)]
        if params.get("journal_id"):
            dominio.append(("journal_id", "=", int(params["journal_id"])))
        return self.env["account.bank.statement.line"].sudo().search_count(
            dominio)
