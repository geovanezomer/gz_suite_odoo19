# -*- coding: utf-8 -*-
"""Fontes de alerta que só este módulo conhece.

Acrescenta ao ``gz_alertas_financeiros`` o que depende de
``gz.nfe.recebida`` e da camada de governança — pelo mesmo motivo das
verificações do fechamento: quem é dono do modelo é quem sabe verificá-lo,
e consultá-lo de fora obrigaria o módulo de alertas a depender da stack
de IA.

O prazo de manifestação
-----------------------
É o motivo principal deste arquivo existir. Os 90 dias são legais e não se
recuperam: passou, a empresa fica exposta a glosa de crédito e a
autuação, sem nada a fazer além de registrar que aconteceu.

Por isso é **crítico** — ignora horário e fim de semana — e por isso a
janela de silêncio é curta. Um prazo irreversível que depende de alguém
lembrar de abrir a tela não é controle.
"""
import logging

from odoo import _, api, models

_logger = logging.getLogger(__name__)


class GzAlerta(models.Model):
    _inherit = "gz.alerta"

    @api.model
    def _gz_fontes(self, company):
        """Alertas fiscais, contribuídos de forma isolada.

        Falha aqui — NF-e com dado corrompido, campo removido — deixa de
        gerar ESTES alertas e mantém os financeiros. Sem o isolamento, o
        cron de alertas inteiro pararia e ninguém receberia aviso
        nenhum, que é o oposto do que ele existe para fazer.
        """
        alertas = super()._gz_fontes(company)
        return self._gz_contribuir(
            alertas, lambda: self._gz_fontes_fiscais(company),
            descricao="alertas fiscais de NF-e (gz_mcp)")

    def _gz_fontes_fiscais(self, company):
        alertas = []
        Recebida = self.env["gz.nfe.recebida"].sudo()
        base = [("company_id", "=", company.id),
                ("manifestacao", "=", "pendente")]

        # ---- Prazo vencido: já é dano, e é irreversível ---------------
        vencidas = Recebida.search(
            base + [("prazo_situacao", "=", "vencido")])
        if vencidas:
            alertas.append({
                "codigo": "manifestacao_vencida",
                "titulo": _("%s nota(s) com prazo de manifestação VENCIDO")
                % len(vencidas),
                "mensagem": _(
                    "O prazo de 90 dias passou em %(n)s nota(s). Não há "
                    "como manifestar depois: a empresa fica exposta a "
                    "glosa do crédito e a autuação.\n\n"
                    "Emitentes: %(emitentes)s\n\n"
                    "Registre o ocorrido e reveja o processo — este "
                    "alerta existe para que não haja uma próxima vez."
                ) % {
                    "n": len(vencidas),
                    "emitentes": ", ".join(
                        sorted({e for e in vencidas.mapped("emitente_nome")
                                if e})[:5]) or _("não identificados"),
                },
                "assinatura": "manif_vencida|%s" % len(vencidas),
            })

        # ---- Prazo urgente: ainda dá tempo ----------------------------
        urgentes = Recebida.search(
            base + [("prazo_situacao", "=", "urgente")])
        if urgentes:
            dias = min(urgentes.mapped("prazo_dias") or [0])
            alertas.append({
                "codigo": "manifestacao_urgente",
                "titulo": _("%(n)s nota(s) com prazo de manifestação "
                            "vencendo em %(dias)s dia(s)")
                % {"n": len(urgentes), "dias": dias},
                "mensagem": _(
                    "Registrar a ciência é declaração inócua — apenas "
                    "informa que a empresa tomou conhecimento — e é o que "
                    "evita perder o prazo. A ciência pode ser registrada "
                    "em lote pela tela de NF-e Recebidas.\n\n"
                    "A mais antiga vence em %(dias)s dia(s)."
                ) % {"dias": dias},
                "assinatura": "manif_urgente|%s|%s" % (len(urgentes), dias),
            })

        # ---- Notas paradas na caixa de entrada ------------------------
        a_lancar = Recebida.search([
            ("company_id", "=", company.id),
            ("estado_lancamento", "=", "pendente"),
            ("manifestacao", "!=", "pendente"),
        ])
        if len(a_lancar) >= 10:
            total = sum(a_lancar.mapped("valor_total"))
            alertas.append({
                "codigo": "caixa_entrada_acumulada",
                "titulo": _("%s nota(s) de entrada aguardando lançamento")
                % len(a_lancar),
                "mensagem": _(
                    "Notas já manifestadas e ainda não lançadas, somando "
                    "%(total).2f. Enquanto não viram fatura, não aparecem "
                    "no contas a pagar nem no fluxo de caixa.\n\n"
                    "A triagem separa as rotineiras das que precisam de "
                    "conferência."
                ) % {"total": total},
                "assinatura": "caixa_entrada|%s" % (len(a_lancar) // 10),
            })

        return alertas

    @api.model
    def _gz_resumo_extras(self, company):
        """Acrescenta as pendências fiscais ao resumo diário."""
        linhas = super()._gz_resumo_extras(company)
        return self._gz_contribuir(
            linhas, lambda: self._gz_resumo_fiscal(company),
            descricao="resumo fiscal diário (gz_mcp)")

    def _gz_resumo_fiscal(self, company):
        linhas = []
        Recebida = self.env["gz.nfe.recebida"].sudo()
        base = [("company_id", "=", company.id)]

        urgentes = Recebida.search_count(base + [
            ("manifestacao", "=", "pendente"),
            ("prazo_situacao", "in", ("urgente", "vencido")),
        ])
        if urgentes:
            linhas.append(
                _("Manifestações urgentes ou vencidas: %s") % urgentes)

        a_lancar = Recebida.search_count(base + [
            ("estado_lancamento", "=", "pendente"),
            ("aproveitavel", "=", True)])
        if a_lancar:
            linhas.append(_("NF-e a lançar: %s") % a_lancar)

        canceladas = Recebida.search_count(base + [
            ("cancelada_apos_lancamento", "=", True)])
        if canceladas:
            linhas.append(
                _("*Canceladas após lançamento: %s* (verificar)")
                % canceladas)

        return linhas


class AiToolAlerta(models.Model):
    """Emite alerta quando a governança recusa uma operação."""

    _inherit = "ai.tool"

    def _gz_criar_tarefa_aprovacao(self, usuario, valor, limite, descricao,
                                   documento, detalhes):
        """Além da tarefa, avisa o financeiro pelo canal configurado.

        A tarefa chega na caixa do aprovador e espera ele abrir o Odoo.
        Operação travada por alçada costuma ser urgente — o operador está
        parado esperando —, e um aviso imediato encurta o ciclo de
        minutos para segundos.
        """
        atividade = super()._gz_criar_tarefa_aprovacao(
            usuario, valor, limite, descricao, documento, detalhes)
        try:
            self.env["gz.alerta"].gz_emitir(
                "alcada_excedida",
                _("Aprovação necessária: %s") % descricao[:60],
                _(
                    "%(usuario)s tentou uma operação acima da própria "
                    "alçada e ela foi recusada por inteiro — nada foi "
                    "gravado.\n\n"
                    "%(descricao)s\n"
                    "Valor: %(valor).2f (alçada: %(limite).2f)\n\n"
                    "%(encaminhamento)s"
                ) % {
                    "usuario": usuario.name,
                    "descricao": descricao,
                    "valor": valor,
                    "limite": limite,
                    "encaminhamento": (
                        _("Tarefa criada para %s.") % atividade.user_id.name
                        if atividade
                        else _("Não há aprovador configurado.")),
                },
                # Sem agregação: cada tentativa é um evento próprio, e o
                # evento tem janela de silêncio zero.
                assinatura="alcada|%s|%s|%s" % (
                    usuario.id, round(valor, 2), descricao[:40]),
                company=usuario.company_id,
                res_model=documento._name if documento else None,
                res_id=documento.id if documento else None,
            )
        except Exception as exc:  # noqa: BLE001
            # Alerta é acessório: perder a recusa da alçada porque o aviso
            # falhou inverteria a hierarquia entre as duas coisas.
            _logger.warning(
                "GZ alertas: falha ao avisar sobre alçada excedida: %s", exc)
        return atividade
