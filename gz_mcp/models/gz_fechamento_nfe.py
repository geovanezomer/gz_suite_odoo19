# -*- coding: utf-8 -*-
"""Verificações de NF-e no fechamento de competência.

Extensão de ``gz.fechamento.mes._gz_verificacoes``. Vive aqui, e não no
``gz_financeiro_br``, porque é este módulo que é dono de
``gz.nfe.recebida`` — consultar o modelo de lá obrigaria a camada de
apresentação a depender da stack de IA, que é exatamente a inversão que a
Fase 1 desfez.

Consequência desejada: numa base sem a caixa de entrada de NF-e, estas
verificações simplesmente não aparecem. Ninguém é cobrado por pendência
de um recurso que não usa.

As três verificações
--------------------
**Manifestação com prazo vencido** é a única bloqueante do conjunto, e é
a mais grave do sistema inteiro. O prazo de 90 dias para manifestar é
legal e não se recupera: perdido, a empresa fica exposta a glosa de
crédito e a autuação, sem nada a fazer. Fechar o mês por cima disso é
registrar formalmente que ninguém olhou.

**Manifestação urgente** (menos de 15 dias) avisa antes de virar
irreversível. Informativa de propósito — ainda dá tempo.

**Notas a lançar** é trabalho pendente, não dano. Nota não lançada na
competência certa distorce a apuração, mas se resolve lançando.
"""
from odoo import _, models


class GzFechamentoMesNfe(models.Model):
    _inherit = "gz.fechamento.mes"

    def _gz_verificacoes(self):
        """Acrescenta as verificações fiscais ao checklist.

        A contribuição vai isolada por _gz_contribuir: se a consulta às
        NF-e falhar — campo removido, dado corrompido, timeout —, o
        checklist perde ESTES itens e mantém todos os anteriores.

        Sem o isolamento, a exceção subiria pela cadeia de super() e o
        fechamento inteiro abriria vazio, com o gz_fechamento parecendo
        o culpado.
        """
        verificacoes = super()._gz_verificacoes()
        self.ensure_one()
        return self._gz_contribuir(
            verificacoes, self._gz_verificacoes_fiscais,
            descricao="verificações fiscais de NF-e (gz_mcp)")

    def _gz_verificacoes_fiscais(self):
        self.ensure_one()
        verificacoes = []

        Recebida = self.env["gz.nfe.recebida"]
        inicio, fim = self._gz_periodo()
        base = [("company_id", "=", self.company_id.id)]

        # ---- 1. Prazo de manifestação vencido -------------------------
        vencidas = Recebida.search(base + [
            ("prazo_situacao", "=", "vencido"),
            ("manifestacao", "=", "pendente"),
        ])
        verificacoes.append({
            "codigo": "manifestacao_vencida",
            "titulo": _("Manifestações com prazo vencido"),
            "quantidade": len(vencidas),
            "bloqueante": True,
            "detalhe": _(
                "O prazo de 90 dias para manifestar o destinatário é legal "
                "e não se recupera. Sem manifestação, a empresa fica "
                "exposta a glosa do crédito e a autuação. Não há como "
                "corrigir depois — só registrar que aconteceu."),
            "action": self._gz_action(
                "gz.nfe.recebida", vencidas.ids,
                _("Manifestações vencidas")),
        })

        # ---- 2. Prazo urgente -----------------------------------------
        urgentes = Recebida.search(base + [
            ("prazo_situacao", "=", "urgente"),
            ("manifestacao", "=", "pendente"),
        ])
        verificacoes.append({
            "codigo": "manifestacao_urgente",
            "titulo": _("Manifestações com prazo urgente"),
            "quantidade": len(urgentes),
            "bloqueante": False,
            "detalhe": _(
                "Menos de 15 dias para o fim do prazo. Registrar a ciência "
                "é declaração inócua — apenas informa que a empresa tomou "
                "conhecimento — e é o que evita o item bloqueante acima."),
            "action": self._gz_action(
                "gz.nfe.recebida", urgentes.ids,
                _("Manifestações urgentes")),
        })

        # ---- 3. Canceladas depois de lançadas -------------------------
        #
        # Bloqueante, e é a pendência mais cara deste checklist: a fatura
        # existe no Odoo com vencimento programado, e o documento fiscal
        # não existe mais na Receita. Fechar a competência assim significa
        # apurar crédito de nota inexistente — glosável — e possivelmente
        # pagar contra documento que não existe.
        #
        # Ninguém percebe sozinho: o cancelamento acontece do lado do
        # fornecedor e a sincronização atualiza a situação em silêncio.
        canceladas_lancadas = Recebida.search(base + [
            ("cancelada_apos_lancamento", "=", True),
        ])
        verificacoes.append({
            "codigo": "cancelada_apos_lancamento",
            "titulo": _("Notas canceladas depois de lançadas"),
            "quantidade": len(canceladas_lancadas),
            "bloqueante": True,
            "detalhe": _(
                "A fatura continua no sistema e o documento fiscal foi "
                "cancelado na Receita. Cancele ou estorne a fatura antes de "
                "fechar — crédito de nota inexistente é glosável, e o "
                "pagamento pode já estar programado."),
            "action": self._gz_action(
                "gz.nfe.recebida", canceladas_lancadas.ids,
                _("Canceladas após lançamento")),
        })

        # ---- 4. Notas da competência ainda não lançadas ---------------
        a_lancar = Recebida.search(base + [
            ("estado_lancamento", "=", "pendente"),
            ("aproveitavel", "=", True),
            ("data_emissao", ">=", inicio),
            ("data_emissao", "<=", fim),
        ])
        verificacoes.append({
            "codigo": "nfe_a_lancar",
            "titulo": _("NF-e recebidas não lançadas"),
            "quantidade": len(a_lancar),
            "bloqueante": False,
            "detalhe": _(
                "Notas emitidas contra o CNPJ nesta competência que ainda "
                "não viraram fatura. Lançar em competência posterior "
                "distorce a apuração dos dois meses — mas se resolve "
                "lançando. Use a triagem para separar rotina de exceção."),
            "action": self._gz_action(
                "gz.nfe.recebida", a_lancar.ids, _("Notas a lançar")),
        })

        return verificacoes
