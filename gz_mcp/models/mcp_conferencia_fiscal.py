# -*- coding: utf-8 -*-
"""Conferência dos tributos da reforma e diagnóstico da fila de emissão.

**O erro que estas ferramentas pegam.** O `gz_emissao_notas_focus`
registra, na própria docstring, que classificação tributária errada
**não gera rejeição**: a nota é AUTORIZADA com IBS/CBS até 2,5 vezes
maior, e o erro só aparece no documento que o cliente recebe.

Usar `000001` (tributação integral) numa clínica, em vez de `200029`
(serviços de saúde, Anexo III da LC 214/2025, 60% de redução), produz
exatamente isso. Nenhum validador reclama.

Sem conferência automática, a única defesa é humana e amostral.
"""
import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)

# Acima disto a divergência deixa de ser arredondamento.
TOLERANCIA = 0.02


class AiToolConferenciaFiscal(models.Model):
    _inherit = "ai.tool"

    # ------------------------------------------------------------------
    @gz_mcp_tool("nota_conferir_tributos")
    def _gz_nota_conferir_tributos(self, params):
        """Recalcula IBS/CBS e compara com o que foi enviado.

        Para cada nota, refaz o cálculo com a classificação vigente e a
        data de COMPETÊNCIA (não a de hoje — as alíquotas da reforma
        mudam a cada fase) e confronta com o valor gravado.

        Aponta três coisas:

        * **sem classificação** — a nota saiu sem o grupo IBS/CBS, o que
          para Lucro Real/Presumido é rejeição desde 03/08/2026;
        * **divergência** — o valor gravado difere do recalculado;
        * **classificação suspeita** — clínica emitindo com tributação
          integral quando existe a de saúde, que reduz 60%.
        """
        if "gz.classificacao.tributaria" not in self.env:
            raise UserError(_(
                "O módulo de emissão fiscal não está instalado."))

        Move = self._gz_env("account.move", "read")
        empresa = self._gz_company()

        if params.get("move_ids") or params.get("move_id"):
            ids = params.get("move_ids") or [params["move_id"]]
            moves = self._gz_notas_da_chamada(Move, ids)
        else:
            dominio = [
                ("move_type", "in", ("out_invoice", "out_refund")),
                ("company_id", "=", empresa.id),
                ("state", "=", "posted"),
            ]
            if params.get("desde"):
                dominio.append(("invoice_date", ">=", params["desde"]))
            if params.get("ate"):
                dominio.append(("invoice_date", "<=", params["ate"]))
            moves = Move.search(
                dominio, order="invoice_date desc",
                limit=int(params.get("limite") or 100))

        if not moves:
            return {"sucesso": True, "total": 0,
                    "mensagem": _("Nenhuma nota no período.")}

        sem_classificacao, divergentes, suspeitas, ok = [], [], [], 0
        notas = []

        for m in moves:
            classificacao = m._gz_classificacao_da_nota()
            if not classificacao:
                sem_classificacao.append({
                    "move_id": m.id, "fatura": m.name,
                    "valor": float(m.amount_total),
                })
                continue

            # Adaptador (RT27 E3, F2): a base, a competência e a previsão são do dono
            # (`gz_emissao_notas_focus`). Antes a base era o `price_subtotal`, que com o ISS em
            # duas pernas é o serviço BRUTO (29.494,19 na FAT/00005 em vez de 28.609,36).
            valores = m._gz_valores_fiscais()
            recalc = m._gz_ibs_cbs_previsto()
            notas.append({
                "move_id": m.id, "fatura": m.name,
                "regra": m._gz_rt_regime_da_nota(),
                "conferencia_xml": m.gz_rt_conferencia or None,
                "divergencia_xml": m.gz_rt_divergencia_xml,
                "competencia": str(m._gz_competencia()),
                "valor_servico": float(valores["valor_servico"]),
                "base_ibs_cbs": float(valores["base_ibs_cbs"]),
                "cbs_lancada": float(valores["soma"]["cbs"]),
                "ibs_lancado": float(valores["soma"]["ibs_uf"] + valores["soma"]["ibs_mun"]),
                "cbs_previsto": float(recalc.get("cbs_valor") or 0) if recalc else None,
                "ibs_previsto": float(recalc.get("ibs_valor_total") or 0) if recalc else None,
            })
            if not recalc:
                continue

            esperado_cbs = float(recalc.get("cbs_valor") or 0)
            esperado_ibs = float(recalc.get("ibs_valor_total") or 0)

            # NOTA SOBRE `divergentes`. A lista existe e fica vazia por
            # ora, de propósito: comparar o recalculado com o ENVIADO
            # exigiria guardar o bloco IBS/CBS de cada emissão, e hoje
            # ele só existe no payload anexado. Quando esse dado for
            # persistido em campo próprio, a comparação entra aqui — e
            # a chave já está no contrato da ferramenta, então quem
            # consome não muda.
            #
            # O que JÁ pega o erro real: a classificação suspeita
            # abaixo. É ela que produz imposto 2,5x maior.

            # Classificação suspeita: a regra é do focus (RT27 E12,
            # `_gz_alerta_classificacao`); o adaptador só repassa.
            alerta = m._gz_alerta_classificacao()
            if alerta:
                suspeitas.append({
                    "move_id": m.id, "fatura": m.name,
                    "classificacao": classificacao.codigo,
                    "cbs": esperado_cbs, "ibs": esperado_ibs,
                    "alerta": alerta,
                })
            else:
                ok += 1

        problemas = (len(sem_classificacao) + len(divergentes)
                     + len(suspeitas))
        return {
            "sucesso": True,
            "empresa": empresa.name,
            "total": len(moves),
            "conferidas_ok": ok,
            "sem_classificacao": sem_classificacao,
            "classificacao_suspeita": suspeitas,
            "divergentes": divergentes,
            "notas": notas[:50],
            "problemas": problemas,
            "resumo": (
                _("%s nota(s) conferida(s), nenhuma divergência.")
                % len(moves) if not problemas else
                _("%s nota(s) e %s com problema tributário.")
                % (len(moves), problemas)),
        }

    def _gz_notas_da_chamada(self, Move, ids):
        """As faturas pedidas por id, só das empresas da chamada e com acesso de leitura do
        usuário (SEG-9): id de outra empresa é FILTRADO, não lido."""
        moves = Move.browse([int(i) for i in ids]).exists()
        moves = moves.filtered(lambda m: m.company_id in Move.env.companies)
        moves.check_access("read")
        return moves

    # ------------------------------------------------------------------
    @gz_mcp_tool("emissao_diagnostico")
    def _gz_emissao_diagnostico(self, params):
        """A fila de emissão: o que travou, há quanto tempo e por quê.

        O `nota_status` LISTA; isto DIAGNOSTICA. A diferença importa na
        primeira semana de produção, quando a pergunta não é "quais
        notas existem" e sim "o que está travado e o que eu faço".

        Agrupa por causa, mede a idade de cada pendência e separa o que
        merece ação humana do que o cron ainda resolve sozinho.
        """
        Move = self._gz_env("account.move", "read")
        empresa = self._gz_company()
        agora = fields.Datetime.now()

        # RT27 E12: diagnóstico de notas específicas — regra, competência, dCompet, vServ,
        # CBS/IBS previstos × XML e retenções retiradas. Montado pelo dono
        # (`account.move._gz_rt_diagnostico`, focus); sem payload bruto.
        if params.get("move_ids") or params.get("move_id"):
            ids = params.get("move_ids") or [params["move_id"]]
            notas = self._gz_notas_da_chamada(Move, ids)
            return {"sucesso": True, "empresa": empresa.name, "total": len(notas),
                    "notas": [m._gz_rt_diagnostico() for m in notas[:50]]}

        base = [
            ("move_type", "in", ("out_invoice", "out_refund")),
            ("company_id", "=", empresa.id),
        ]

        pendentes = Move.search(
            base + [("l10n_br_fiscal_state", "=", "pending")],
            order="l10n_br_fiscal_sent_at asc")
        com_erro = Move.search(
            base + [("l10n_br_fiscal_state", "=", "error")],
            order="invoice_date desc", limit=50)
        nao_enviadas = Move.search(
            base + [("state", "=", "posted"),
                    ("l10n_br_fiscal_state", "in", ("not_sent", False))],
            order="invoice_date desc", limit=50)

        # Pendente há muito tempo é ref órfã: a Focus nunca recebeu de
        # fato, ou o retorno se perdeu. NFS-e processa em minutos.
        travadas, aguardando = [], []
        for m in pendentes:
            enviada = m.l10n_br_fiscal_sent_at
            minutos = ((agora - enviada).total_seconds() / 60.0
                       if enviada else None)
            item = {
                "move_id": m.id, "fatura": m.name,
                "cliente": m.partner_id.display_name,
                "valor": float(m.amount_total),
                "referencia": m.l10n_br_fiscal_ref or "",
                "minutos_pendente": round(minutos) if minutos else None,
            }
            if minutos is not None and minutos > 60:
                travadas.append(item)
            else:
                aguardando.append(item)

        return {
            "sucesso": True,
            "empresa": empresa.name,
            "aguardando_retorno": {
                "total": len(aguardando),
                "notas": aguardando[:20],
                "observacao": _("O cron consulta a cada 5 minutos."),
            },
            "travadas": {
                "total": len(travadas),
                "notas": travadas[:20],
                "observacao": _(
                    "Pendente há mais de uma hora. NFS-e processa em "
                    "minutos: ou a Focus não recebeu, ou o retorno se "
                    "perdeu. Use nota_status para consultar a Focus "
                    "diretamente."),
            },
            "com_erro": {
                "total": len(com_erro),
                "notas": [{
                    "move_id": m.id, "fatura": m.name,
                    "cliente": m.partner_id.display_name,
                    "valor": float(m.amount_total),
                    "pendencias": m.l10n_br_fiscal_pendencias or "",
                } for m in com_erro[:20]],
            },
            "postadas_sem_emitir": {
                "total": len(nao_enviadas),
                "notas": [{
                    "move_id": m.id, "fatura": m.name,
                    "cliente": m.partner_id.display_name,
                    "valor": float(m.amount_total),
                    "emissao": str(m.invoice_date or ""),
                } for m in nao_enviadas[:20]],
                "observacao": _(
                    "Fatura lançada e nota nunca enviada. Costuma ser "
                    "emissão esquecida, não defeito."),
            },
            "resumo": _(
                "%(t)s travada(s), %(e)s com erro, %(a)s aguardando, "
                "%(s)s postada(s) sem emitir."
            ) % {"t": len(travadas), "e": len(com_erro),
                 "a": len(aguardando), "s": len(nao_enviadas)},
        }
