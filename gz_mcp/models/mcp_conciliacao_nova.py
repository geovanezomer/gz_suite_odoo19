# -*- coding: utf-8 -*-
"""Ferramentas MCP para o motor de conciliação novo.

POR QUE ESTE ARQUIVO
====================
Construímos telas: fila de duas colunas, cash coding, criar regra,
extratos importados, auto-match rate. E nenhuma delas era alcançável
daqui — o assistente ficou de fora de tudo o que foi feito.

Um sistema que só funciona pela tela obriga a pessoa a estar na frente
dele. Um que funciona pelo MCP responde "quantas linhas faltam?" no
meio de outra conversa, e resolve as fáceis sem abrir nada.

O QUE ESTAS FERRAMENTAS FAZEM E O QUE NÃO FAZEM
===============================================
Fazem: consultar estado, calcular sugestões, aceitar o que está verde,
classificar em lote, criar regra, desfazer importação.

Não fazem: postar nota fiscal, confirmar fatura de fornecedor, executar
transferência. Essas continuam exigindo a tela — não por limitação
técnica, mas porque envolvem conferir imposto, vencimento e rateio, e
conferir é olhar.

ANTES DE USAR: LIBERAR OS MODELOS
=================================
As ferramentas passam pela allow-list do gateway
(`_check_model_access`). Os modelos novos precisam ser liberados em
**MCP Gateway → Configuração → Tool Access Rules**:

  account.bank.statement.line   leitura + escrita
  gz.extrato.importado          leitura + exclusão
  gz.nfe.parcela                leitura
  account.reconcile.model       leitura + criação
  account.analytic.account      leitura

Sem isso, a ferramenta responde "AI tools are not allowed to..." — que
é a trava funcionando, não um defeito.
"""
import logging

from odoo import _, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolConciliacaoNova(models.Model):
    _inherit = "ai.tool"

    # ==================================================================
    # Estado da fila
    # ==================================================================
    @gz_mcp_tool("fila_conciliacao")
    def _gz_fila_conciliacao(self, params):
        """Como está a fila de conciliação, por faixa de confiança.

        Responde "quanto falta e o que dá para aceitar sem olhar" —
        a primeira pergunta de qualquer sexta-feira.

        params:
          journal_id  (opcional) só um diário
          faixa       (opcional) verde | amarelo | cinza
          limite      (opcional) quantas linhas detalhar, padrão 20
        """
        Linha = self._gz_env("account.bank.statement.line")
        dominio = [("is_reconciled", "=", False)]
        if params.get("journal_id"):
            dominio.append(("journal_id", "=", int(params["journal_id"])))
        if params.get("faixa"):
            dominio.append(("gz_sugestao_faixa", "=", params["faixa"]))

        linhas = Linha.search(dominio, order="date, id")
        por_faixa = {"verde": 0, "amarelo": 0, "cinza": 0}
        por_acao = {}
        for l in linhas:
            por_faixa[l.gz_sugestao_faixa or "cinza"] = por_faixa.get(
                l.gz_sugestao_faixa or "cinza", 0) + 1
            acao = l.gz_sugestao_acao or "nenhuma"
            por_acao[acao] = por_acao.get(acao, 0) + 1

        limite = int(params.get("limite") or 20)
        return {
            "pendentes": len(linhas),
            "por_faixa": por_faixa,
            "por_acao": por_acao,
            "prontas_para_aceitar": por_faixa.get("verde", 0),
            "linhas": [{
                "id": l.id,
                "data": str(l.date),
                "diario": l.journal_id.name,
                "empresa": l.company_id.name,
                "contraparte": l.gz_contraparte or "",
                "descricao": (l.payment_ref or "")[:70],
                "valor": float(l.amount),
                "faixa": l.gz_sugestao_faixa,
                "confianca": l.gz_sugestao_confianca,
                "acao": l.gz_sugestao_acao,
                "sugestao": (l.gz_sugestao_razao or "")[:160],
            } for l in linhas[:limite]],
            "truncado": len(linhas) > limite,
            **self._gz_bloco_empresas(),
        }

    # ==================================================================
    # Recalcular e aceitar
    # ==================================================================
    @gz_mcp_tool("sugestoes_recalcular")
    def _gz_sugestoes_recalcular(self, params):
        """Roda o arbitrador de novo nas linhas pendentes.

        Útil depois de criar regra, cadastrar fornecedor ou lançar nota
        — o que mudou o cenário não recalcula sozinho.

        params: journal_id (opcional), limite (padrão 200)
        """
        Linha = self._gz_env("account.bank.statement.line", "update")
        # Cinto de segurança: o arbitrador e os campos gz_sugestao_*
        # vivem no gz_financeiro_br, que é dependência declarada deste
        # módulo. Se por algum motivo (base meio migrada, módulo
        # desinstalado à força) o método não estiver lá, a ferramenta
        # avisa em vez de estourar AttributeError no meio da conciliação.
        if not hasattr(Linha, "gz_calcular_sugestao"):
            raise UserError(_(
                "A fila de conciliação depende do módulo gz_financeiro_br, "
                "que não está ativo nesta base. Instale-o para usar o "
                "recálculo de sugestões."))
        dominio = [("is_reconciled", "=", False)]
        if params.get("journal_id"):
            dominio.append(("journal_id", "=", int(params["journal_id"])))
        linhas = Linha.search(dominio, limit=int(params.get("limite") or 200))
        antes = {l.id: l.gz_sugestao_faixa for l in linhas}
        linhas.gz_calcular_sugestao()
        mudaram = [l for l in linhas if l.gz_sugestao_faixa != antes.get(l.id)]
        return {
            "sucesso": True,
            "recalculadas": len(linhas),
            "mudaram_de_faixa": len(mudaram),
            "agora_verdes": len(linhas.filtered(
                lambda l: l.gz_sugestao_faixa == "verde")),
            **self._gz_bloco_empresas(),
        }

    @gz_mcp_tool("aceitar_verdes")
    def _gz_aceitar_verdes(self, params):
        """Aceita as sugestões de confiança alta, em lote.

        Só título e conta — as que não abrem tela. Nota fiscal e
        transferência ficam de fora DE PROPÓSITO: envolvem conferir
        imposto, vencimento e rateio, e conferir é olhar.

        params: journal_id (opcional), token (para confirmar)
        """
        Linha = self._gz_env("account.bank.statement.line", "update")
        if not hasattr(Linha, "action_gz_aceitar_todas_verdes"):
            raise UserError(_(
                "Aceitar sugestões em lote depende do módulo "
                "gz_financeiro_br, que não está ativo nesta base."))
        dominio = [
            ("is_reconciled", "=", False),
            ("gz_sugestao_faixa", "=", "verde"),
            ("gz_sugestao_acao", "in", ["titulo", "conta"]),
        ]
        if params.get("journal_id"):
            dominio.append(("journal_id", "=", int(params["journal_id"])))
        linhas = Linha.search(dominio)
        if not linhas:
            return {"sucesso": True, "conciliadas": 0,
                    "aviso": _("Nenhuma linha verde para aceitar.")}

        token = params.get("token")
        if not token:
            # Plano antes de aplicar, como as outras ferramentas de
            # escrita em lote. Conciliar é irreversível na prática —
            # reverter existe, mas dá trabalho para trinta linhas.
            # `gz.mcp.plano.gz_criar` é a API real — a mesma que o
            # gravar_lote e o excluir_lote usam. Conferi antes de
            # escrever, em vez de supor um `_gz_plano` que não existe.
            plano = self.env["gz.mcp.plano"].gz_criar(
                operacao="conciliar",
                modelo="account.bank.statement.line",
                res_ids=linhas.ids,
                valores={"acao": "aceitar sugestão de confiança alta"},
                resumo=_("Aceitar %s linha(s) com confiança alta") % len(linhas),
            )
            return {
                "plano": True,
                "afetados": len(linhas),
                "token": plano.token,
                "nada_foi_gravado": True,
                "amostra": [{
                    "id": l.id,
                    "descricao": (l.payment_ref or "")[:50],
                    "valor": float(l.amount),
                    "confianca": l.gz_sugestao_confianca,
                    "sugestao": (l.gz_sugestao_razao or "")[:90],
                } for l in linhas[:10]],
                **self._gz_bloco_empresas(),
            }

        # B19 (09/10/2026): com token, aplica AO QUE FOI PLANEJADO. Antes,
        # buscava de novo e aceitava o que estivesse verde AGORA — inclusive
        # linhas que ninguém viu no plano —, e nem conferia o token.
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="conciliar",
            modelo="account.bank.statement.line")
        planejadas = Linha.browse(plano.gz_ids).exists()
        linhas = planejadas & linhas
        if not linhas:
            plano.gz_marcar_aplicado({"conciliadas": 0})
            return {"sucesso": True, "conciliadas": 0,
                    "aviso": _("As linhas do plano já não estão verdes "
                               "nem pendentes. Nada foi gravado.")}
        resultado = linhas.action_gz_aceitar_todas_verdes()
        plano.gz_marcar_aplicado({"linhas": linhas.ids})
        return {
            "sucesso": True,
            "conciliadas": len(linhas),
            "fora_do_plano_ignoradas": len(planejadas - linhas),
            "mensagem": (resultado.get("params") or {}).get("message", ""),
            **self._gz_bloco_empresas(),
        }

    # ==================================================================
    # Classificação em massa
    # ==================================================================
    @gz_mcp_tool("classificar_massa")
    def _gz_classificar_massa(self, params):
        """Classifica várias linhas de uma vez, cada uma na sua conta.

        É o Cash Coding pelo MCP: para o que NÃO tem documento —
        tarifa, IOF, pedágio, compra pequena.

        params:
          linhas: [{"statement_line_id": 1, "account_id": 2,
                    "analytic_id": 3 (opcional)}]
          token: para confirmar
        """
        itens = params.get("linhas") or []
        if not itens:
            raise UserError(_(
                "Informe as linhas e a conta de cada uma.\n\n"
                "Use fila_conciliacao para ver os ids e a sugestão de "
                "cada linha."))

        Linha = self._gz_env("account.bank.statement.line", "update")
        registros = Linha.browse([int(i["statement_line_id"]) for i in itens])
        faltam = registros.filtered("is_reconciled")
        if faltam:
            raise UserError(_(
                "%s linha(s) já estão conciliadas.") % len(faltam))

        token = params.get("token")
        if not token:
            plano = self.env["gz.mcp.plano"].gz_criar(
                operacao="classificar",
                modelo="account.bank.statement.line",
                res_ids=registros.ids,
                valores={"linhas": itens},
                resumo=_("Classificar %s linha(s) em conta") % len(itens),
            )
            return {
                "plano": True,
                "afetados": len(registros),
                "token": plano.token,
                "nada_foi_gravado": True,
                "amostra": [{
                    "id": int(i["statement_line_id"]),
                    "conta": self.env["account.account"].browse(
                        int(i["account_id"])).display_name,
                } for i in itens[:10]],
                **self._gz_bloco_empresas(),
            }

        # B19: o token confirma ESTE conjunto — mesmo defeito do
        # aceitar_verdes, que aplicava sem resgatar o plano.
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="classificar",
            modelo="account.bank.statement.line")
        if sorted(plano.gz_ids) != sorted(registros.ids):
            raise UserError(_(
                "As linhas enviadas não são as do plano. Planeje de novo "
                "com a lista que quer gravar."))
        # Preenche os campos de intenção e aplica — mesmo caminho da
        # grade, para não haver dois comportamentos diferentes.
        for i in itens:
            l = Linha.browse(int(i["statement_line_id"]))
            vals = {"gz_cc_account_id": int(i["account_id"])}
            if i.get("analytic_id"):
                vals["gz_cc_analytic_id"] = int(i["analytic_id"])
            if i.get("partner_id"):
                vals["gz_cc_partner_id"] = int(i["partner_id"])
            l.write(vals)
        resultado = registros.action_gz_cc_lancar()
        plano.gz_marcar_aplicado({"linhas": registros.ids})
        return {
            "sucesso": True,
            "mensagem": (resultado.get("params") or {}).get("message", ""),
            **self._gz_bloco_empresas(),
        }

    # ==================================================================
    # Extratos importados
    # ==================================================================
    @gz_mcp_tool("extratos_importados")
    def _gz_extratos_importados(self, params):
        """Os arquivos de extrato já importados, com o que falta em cada.

        params: journal_id (opcional), limite (padrão 20)
        """
        if "gz.extrato.importado" not in self.env:
            return {"aviso": _("Modelo de extratos importados ausente.")}
        Imp = self._gz_env("gz.extrato.importado")
        dominio = []
        if params.get("journal_id"):
            dominio.append(("journal_id", "=", int(params["journal_id"])))
        regs = Imp.search(dominio, limit=int(params.get("limite") or 20))
        return {
            "importacoes": [{
                "id": r.id,
                "arquivo": r.nome_arquivo,
                "diario": r.journal_id.name,
                "empresa": r.company_id.name,
                "periodo": "%s a %s" % (r.data_inicio or "?",
                                        r.data_fim or "?"),
                "saldo_no_extrato": r.saldo_final,
                "linhas": r.linhas_total,
                "conciliadas": r.linhas_conciliadas,
                "pendentes": r.linhas_pendentes,
                "puladas_duplicadas": r.duplicadas_puladas,
                "importado_em": str(r.data_importacao),
                "por": r.user_id.name,
            } for r in regs],
            **self._gz_bloco_empresas(),
        }

    @gz_mcp_tool("importacao_desfazer")
    def _gz_importacao_desfazer(self, params):
        """Apaga as linhas de uma importação — como se não tivesse
        acontecido.

        Recusa se houver linha conciliada: apagar levaria a conciliação
        junto e deixaria lançamento órfão. Reverta primeiro.

        params: importacao_id (planejar) ou token (aplicar)
        """
        Imp = self._gz_env("gz.extrato.importado", "unlink")
        plano = None
        if params.get("token"):
            # B19 (09/10/2026): o token já diz QUAL importação. Antes, a
            # fase de aplicação exigia `importacao_id` de novo — e nem
            # conferia o token: qualquer id com qualquer texto apagava.
            plano = self.env["gz.mcp.plano"].gz_resgatar(
                params["token"], operacao="desfazer_importacao",
                modelo="gz.extrato.importado")
            if params.get("importacao_id") and [int(params["importacao_id"])] \
                    != plano.gz_ids:
                raise UserError(_(
                    "Este token é de outra importação. Planeje de novo."))
            reg = Imp.browse(plano.gz_ids).exists()
        elif not params.get("importacao_id"):
            raise UserError(_("Informe importacao_id."))
        else:
            reg = Imp.browse(int(params["importacao_id"])).exists()
        if not reg:
            raise UserError(_("Importação não encontrada."))
        if reg.linhas_conciliadas:
            raise UserError(_(
                "Esta importação tem %(n)s linha(s) conciliada(s).\n\n"
                "Reverta-as antes — o que virou contabilidade não se "
                "apaga por atalho."
            ) % {"n": reg.linhas_conciliadas})

        if not params.get("token"):
            plano = self.env["gz.mcp.plano"].gz_criar(
                operacao="desfazer_importacao",
                modelo="gz.extrato.importado",
                res_ids=reg.ids,
                valores={"linhas_a_apagar": reg.linhas_pendentes},
                resumo=_("Apagar %s linha(s) da importação %s")
                % (reg.linhas_pendentes, reg.nome_arquivo),
            )
            return {
                "plano": True,
                "afetados": reg.linhas_pendentes,
                "token": plano.token,
                "nada_foi_gravado": True,
                "arquivo": reg.nome_arquivo,
                **self._gz_bloco_empresas(),
            }
        apagadas = reg.linhas_total
        reg.action_desfazer()
        plano.gz_marcar_aplicado({"linhas_apagadas": apagadas})
        return {"sucesso": True, "linhas_apagadas": apagadas,
                **self._gz_bloco_empresas()}

    # ==================================================================
    # O indicador
    # ==================================================================
    @gz_mcp_tool("auto_match_rate")
    def _gz_auto_match_rate(self, params):
        """Quantos por cento foram resolvidos sem toque humano.

        A pergunta que importa ao longo dos meses: **isto está ficando
        melhor?**

        A leitura útil é a TENDÊNCIA, não o número de um mês. Um mês
        ruim pode ser extrato atípico; três meses caindo é o motor
        piorando.

        params: meses (padrão 6), journal_id (opcional)
        """
        from odoo import fields as of

        meses = int(params.get("meses") or 6)
        desde = of.Date.subtract(of.Date.context_today(self),
                                 months=meses)
        Linha = self._gz_env("account.bank.statement.line")
        dominio = [("gz_resolucao", "!=", False),
                   ("gz_resolucao_em", ">=", desde)]
        if params.get("journal_id"):
            dominio.append(("journal_id", "=", int(params["journal_id"])))

        linhas = Linha.search(dominio)
        AUTO = ("aceita", "lote", "regra_lote")
        por_mes = {}
        for l in linhas:
            chave = str(l.gz_resolucao_em)[:7] if l.gz_resolucao_em else "?"
            d = por_mes.setdefault(chave, {"auto": 0, "ajustada": 0,
                                           "manual": 0, "total": 0})
            d["total"] += 1
            if l.gz_resolucao in AUTO:
                d["auto"] += 1
            elif l.gz_resolucao == "ajustada":
                d["ajustada"] += 1
            else:
                d["manual"] += 1

        serie = []
        for mes in sorted(por_mes):
            d = por_mes[mes]
            serie.append({
                "mes": mes,
                "total": d["total"],
                "sem_toque_humano": d["auto"],
                "taxa": round(100.0 * d["auto"] / d["total"], 1)
                if d["total"] else 0.0,
                "sugestao_ajustada": d["ajustada"],
                "resolvida_a_mao": d["manual"],
            })

        total = sum(d["total"] for d in por_mes.values())
        auto = sum(d["auto"] for d in por_mes.values())
        return {
            "periodo_meses": meses,
            "taxa_geral": round(100.0 * auto / total, 1) if total else 0.0,
            "por_mes": serie,
            "leitura": _(
                "Ajustada = a sugestão existe mas erra (corrija a "
                "regra). À mão = não há sugestão (crie uma). A "
                "tendência entre os meses vale mais que o número de "
                "um mês."),
            **self._gz_bloco_empresas(),
        }
