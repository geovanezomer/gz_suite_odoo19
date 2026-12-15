# -*- coding: utf-8 -*-
"""Ponte entre a memória analítica e o modelo nativo do Odoo.

O que descobrimos ao ler o account
----------------------------------
O Odoo tem ``account.analytic.distribution.model``, que aplica
distribuição analítica automaticamente por parceiro, produto, categoria
de produto e **prefixo de conta contábil**. Ele roda no
``_compute_analytic_distribution`` do ``account.move.line``, ou seja: em
TODA linha criada, venha de onde vier — fatura digitada à mão, pedido de
venda, importação de XML, lançamento de diário.

Nossa ``gz.analitica.memoria`` faz algo parecido, mas só atua onde
chamamos explicitamente: na importação de NF-e e na marcação em lote.

As duas não competem — cobrem momentos diferentes
-------------------------------------------------
**A memória aprende.** Ela observa o que o operador marcou e sugere na
próxima, com padrão de item e contagem de ocorrências. É retrospectiva e
específica: "combustível deste fornecedor foi para a analítica X nas
últimas 12 vezes".

**O modelo nativo decide.** É uma regra que alguém cadastrou, aplicada
sempre, sem aprendizado. É prospectiva e ampla: "toda despesa com
prefixo 6.1 vai para esta analítica".

O que faltava era a ligação: o que a memória aprendeu nunca virava regra
permanente, e as regras nativas nunca alimentavam a memória.

Esta ponte faz as duas coisas.
"""
import json
import logging

from odoo import _, api, models

_logger = logging.getLogger(__name__)

# Um padrão precisa se repetir para virar regra. Abaixo disso é
# coincidência, e transformar coincidência em automação espalha erro.
MINIMO_OCORRENCIAS = 5


class GzAnaliticaMemoria(models.Model):
    _inherit = "gz.analitica.memoria"

    # ------------------------------------------------------------------
    # Memória → regra nativa
    # ------------------------------------------------------------------
    def action_gz_promover_a_regra(self):
        """Transforma o que a memória aprendeu numa regra do Odoo.

        Vale a pena porque o alcance muda: a memória atua onde a chamamos
        — importação de NF-e e marcação em lote. A regra nativa atua em
        TODA linha contábil criada, inclusive nas telas padrão do Odoo,
        que não conhecem nosso código.

        Só promove o que se repetiu. Um padrão visto duas vezes pode ser
        coincidência; virar automação permanente espalharia o erro por
        todo lançamento futuro.
        """
        Modelo = self.env.get("account.analytic.distribution.model")
        if Modelo is None:
            raise_msg = _(
                "O modelo de distribuição analítica do Odoo não está "
                "disponível nesta base."
            )
            return self._gz_aviso(raise_msg, sucesso=False)

        # promovidas acumula os registros CRIADOS, que são
        # account.analytic.distribution.model — não gz.analitica.ponte.
        # Iniciar com self.env[self._name] fazia o |= levantar
        # "inconsistent models" na primeira promoção; o teste
        # test_promove_quando_o_padrao_se_repetiu nunca chegava ao
        # assert.
        promovidas = self.env["account.analytic.distribution.model"]
        ignoradas = []

        for memoria in self:
            if memoria.sem_analitica or not memoria.distribuicao:
                ignoradas.append(_("%s: sem distribuição para promover.")
                                 % memoria.display_name)
                continue
            if memoria.ocorrencias < MINIMO_OCORRENCIAS:
                ignoradas.append(_(
                    "%(nome)s: só %(vezes)s ocorrência(s). São necessárias "
                    "%(minimo)s para virar regra."
                ) % {"nome": memoria.display_name,
                     "vezes": memoria.ocorrencias,
                     "minimo": MINIMO_OCORRENCIAS})
                continue
            if not memoria.partner_id:
                ignoradas.append(_(
                    "%s: sem parceiro. A regra nativa precisa de um "
                    "critério — parceiro, produto ou prefixo de conta."
                ) % memoria.display_name)
                continue

            valores = memoria._gz_vals_regra_nativa()
            existente = Modelo.sudo().search([
                ("partner_id", "=", memoria.partner_id.id),
                ("company_id", "=", memoria.company_id.id),
            ], limit=1)

            if existente:
                # Não sobrescreve regra que alguém cadastrou à mão: ela
                # pode refletir uma decisão que a memória não conhece.
                ignoradas.append(_(
                    "%s: já existe regra para este parceiro."
                ) % memoria.display_name)
                continue

            promovidas |= Modelo.sudo().create(valores)
            memoria.message_post(body=_(
                "Promovida a regra permanente do Odoo após %s ocorrências. "
                "A partir de agora a distribuição é aplicada em toda linha "
                "contábil deste parceiro, não só nas importações."
            ) % memoria.ocorrencias) if hasattr(
                memoria, "message_post") else None

        mensagem = _("%s regra(s) criada(s).") % len(promovidas)
        if ignoradas:
            mensagem += "\n\n" + "\n".join(
                "• %s" % i for i in ignoradas[:6])
        return self._gz_aviso(mensagem, sucesso=bool(promovidas))

    def _gz_vals_regra_nativa(self):
        """Converte a memória no formato do modelo nativo.

        O ``analytic_distribution`` do Odoo é um dicionário
        {id_da_conta: percentual}, e a memória guarda a mesma coisa em
        texto JSON — o formato foi escolhido justamente para casar.
        """
        self.ensure_one()
        try:
            distribuicao = json.loads(self.distribuicao or "{}")
        except (TypeError, ValueError):
            distribuicao = {}

        return {
            "partner_id": self.partner_id.id,
            "analytic_distribution": distribuicao,
            "company_id": self.company_id.id,
        }

    # ------------------------------------------------------------------
    # Regra nativa → memória
    # ------------------------------------------------------------------
    @api.model
    def gz_importar_regras_nativas(self, company=None):
        """Traz as regras já cadastradas no Odoo para a memória.

        Sem isso a memória "aprende" do zero um padrão que já estava
        cadastrado, e passa a sugerir o que a regra nativa já aplica —
        duas fontes dizendo a mesma coisa, e nenhuma sabendo da outra.

        As importadas nascem com ocorrências altas de propósito: regra
        cadastrada à mão é decisão explícita, e vale mais que padrão
        observado.
        """
        company = company or self.env.company
        Modelo = self.env.get("account.analytic.distribution.model")
        if Modelo is None:
            return {"importadas": 0, "indisponivel": True}

        regras = Modelo.sudo().search([
            ("company_id", "in", (company.id, False)),
            ("partner_id", "!=", False),
        ])

        importadas = 0
        for regra in regras:
            if not regra.analytic_distribution:
                continue
            existente = self.sudo().search([
                ("partner_id", "=", regra.partner_id.id),
                ("company_id", "=", company.id),
                ("padrao_item", "=", False),
            ], limit=1)
            if existente:
                continue

            self.sudo().create({
                "partner_id": regra.partner_id.id,
                "company_id": company.id,
                "distribuicao": json.dumps(regra.analytic_distribution),
                "exemplo": _("Regra cadastrada no Odoo"),
                # Alto de propósito: decisão explícita pesa mais que
                # padrão observado.
                "ocorrencias": MINIMO_OCORRENCIAS * 2,
            })
            importadas += 1

        _logger.info(
            "GZ analítica: %s regra(s) nativa(s) importada(s) para a "
            "memória (empresa %s).", importadas, company.name)
        return {"importadas": importadas}

    # ------------------------------------------------------------------
    # Utilidade
    # ------------------------------------------------------------------
    def _gz_aviso(self, mensagem, sucesso=True):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Distribuição analítica"),
                "message": mensagem,
                "type": "success" if sucesso else "warning",
                "sticky": not sucesso,
            },
        }
