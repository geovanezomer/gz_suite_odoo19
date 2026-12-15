# -*- coding: utf-8 -*-
"""Sinais de anomalia apresentados antes da confirmação humana.

Por que aqui, e não num relatório
---------------------------------
``requires_user_consent`` já para a execução e pergunta ao humano. O
problema é *o que* ele sabe naquele instante: hoje, apenas o que o
assistente resumiu. "Confirma o lançamento da nota da Alfa Materiais,
R$ 47.000?" — e nada indica que a média dessa empresa nos últimos seis
meses é R$ 3.200, ou que uma nota quase idêntica entrou anteontem.

Um alerta num relatório é lido depois. Um alerta no momento do
consentimento é lido **antes** — e transforma "confirma?" em "confirma,
sabendo disto?", que é o que consentimento deveria significar.

Os quatro sinais, e por que estes
---------------------------------
Não são heurísticas de IA: são as quatro fraudes e erros que aparecem em
qualquer manual de controles internos, e as quatro que dados históricos
do próprio Odoo já respondem sem nenhum modelo.

1. **Duplicidade aproximada** — mesmo fornecedor, valor próximo, poucos
   dias de diferença. A duplicidade *exata* (mesma chave) já é bloqueada
   em ``gz_aplicar_nfe``; esta pega o caso do fornecedor que reemite a
   nota com número novo.
2. **Desvio do padrão** — valor muito acima da média histórica daquele
   fornecedor. O clássico do dígito a mais.
3. **Fornecedor novo** — primeira nota de um CNPJ. Não é suspeito por si,
   mas é o vetor de fraude de fornecedor fantasma, e merece o olhar.
4. **Fim de semana / feriado** — lançamento com data em dia não útil.
   Sozinho é fraco; combinado com os outros, é sinal.

Cada sinal diz **por que** disparou, com os números. "40% acima da média"
é acionável; "anomalia detectada" não é.

Ausência de sinal não é atestado
--------------------------------
Estes checks olham valor, data e recorrência. Não olham mérito, contrato
nem entrega. Uma nota sem nenhum alerta pode ser tão indevida quanto uma
alertada — o silêncio aqui significa "nada de anormal nos números", e o
texto apresentado ao usuário evita qualquer palavra que sugira aprovação.
"""
import logging
from datetime import timedelta

from odoo import _, fields, models

_logger = logging.getLogger(__name__)

try:
    from odoo.addons.gz_addons.models.gz_dias_uteis import (
        dia_util as _dia_util, motivo_nao_util as _motivo_nao_util,
    )
except ImportError:  # pragma: no cover
    def _dia_util(data, bancario=True):
        return bool(data) and data.weekday() < 5

    def _motivo_nao_util(data, bancario=True):
        if not data or data.weekday() < 5:
            return ""
        return "sábado" if data.weekday() == 5 else "domingo"

# Acima disto, o valor destoa do histórico do fornecedor. 2.5x cobre a
# sazonalidade normal de compra sem deixar passar o dígito a mais.
FATOR_DESVIO = 2.5

# Mínimo de notas anteriores para que a média signifique alguma coisa.
# Com duas, qualquer terceira nota "destoa".
MINIMO_HISTORICO = 4

# Janela e tolerância da duplicidade aproximada.
DIAS_DUPLICIDADE = 10
TOLERANCIA_DUPLICIDADE = 0.02  # 2%


class AiToolAnomalia(models.Model):
    _inherit = "ai.tool"

    # Sinais avaliados, na ordem em que aparecem para o usuário. Lista
    # em vez de laço fixo: acrescentar um sinal passa a ser uma linha
    # aqui mais um método, em vez de editar um bloco de 156 linhas onde
    # os cinco existentes se misturavam.
    #
    # O prefixo `_gz_anomalia_` não é decorativo. A primeira versão usava
    # `_gz_sinal_*`, e `_gz_sinal_historico` COLIDIU com um método de
    # mesmo nome no `mcp_banco` — sinal de conciliação, assinatura
    # `(aml, linha)` contra `(ctx)`. Ambos os arquivos declaram
    # `_inherit = 'ai.tool'`, então o Odoo funde tudo num modelo só e o
    # último carregado vence. Resultado: seis testes de conciliação
    # quebrando com `takes 2 positional arguments but 3 were given`.
    #
    # Extrair método em modelo compartilhado por doze arquivos exige
    # nome que diga de qual arquivo ele é.
    _GZ_SINAIS = (
        "_gz_anomalia_duplicidade",
        "_gz_anomalia_historico",
        "_gz_anomalia_cnpj",
        "_gz_anomalia_dia_util",
    )

    def _gz_sinais_de_anomalia(self, partner, valor, data=None,
                               move_type="in_invoice", ignorar_move=None):
        """Devolve a lista de alertas para esta operação.

        Lista vazia significa "nada de anormal nos números" — não
        significa que a operação esteja correta.

        Cada sinal recebe o mesmo contexto e devolve zero ou mais
        alertas, sem conhecer os demais. O contexto é montado uma vez:
        a busca base e a moeda eram recalculadas dentro de cada bloco na
        versão anterior.
        """
        if not partner:
            return []
        ctx = self._gz_contexto_anomalia(
            partner, valor, data, move_type, ignorar_move)
        alertas = []
        for nome in self._GZ_SINAIS:
            alertas.extend(getattr(self, nome)(ctx) or [])
        return alertas

    def _gz_contexto_anomalia(self, partner, valor, data, move_type,
                              ignorar_move):
        """Dados compartilhados por todos os sinais."""
        valor = abs(float(valor or 0.0))
        data = data or fields.Date.context_today(self)
        if isinstance(data, str):
            data = fields.Date.to_date(data)

        base = [
            ("partner_id", "=", partner.id),
            ("move_type", "=", move_type),
            ("state", "!=", "cancel"),
            ("company_id", "=", self.env.company.id),
        ]
        if ignorar_move:
            base.append(("id", "!=", ignorar_move.id))

        return {
            "partner": partner,
            "valor": valor,
            "data": data,
            "base": base,
            "Move": self.env["account.move"].sudo(),
            "moeda": self.env.company.currency_id,
        }

    # ── Sinais ───────────────────────────────────────────────────────

    def _gz_anomalia_duplicidade(self, ctx):
        """Nota do mesmo fornecedor com valor próximo na mesma janela."""
        valor, data = ctx["valor"], ctx["data"]
        if not valor:
            return []
        janela = ctx["Move"].search(ctx["base"] + [
            ("invoice_date", ">=", data - timedelta(days=DIAS_DUPLICIDADE)),
            ("invoice_date", "<=", data + timedelta(days=DIAS_DUPLICIDADE)),
        ])
        proximas = janela.filtered(
            lambda m: abs(abs(m.amount_total) - valor)
            <= valor * TOLERANCIA_DUPLICIDADE)
        if not proximas:
            return []
        return [{
            "tipo": "duplicidade",
            "grave": True,
            "mensagem": _(
                "POSSÍVEL DUPLICIDADE: %(n)s nota(s) do mesmo "
                "fornecedor com valor próximo nos últimos %(dias)s "
                "dias — %(refs)s."
            ) % {
                "n": len(proximas),
                "dias": DIAS_DUPLICIDADE,
                "refs": ", ".join(
                    "%s (%s, %s)" % (
                        m.name or "rascunho",
                        m.invoice_date or "sem data",
                        _valor(ctx["moeda"], abs(m.amount_total)))
                    for m in proximas[:3]),
            },
        }]

    def _gz_anomalia_historico(self, ctx):
        """Desvio do padrão, ou a ausência de padrão.

        Os dois casos moram no mesmo método porque são alternativas do
        mesmo dado: ou há histórico e o valor destoa dele, ou não há
        histórico e isso já é o alerta. Separá-los exigiria consultar o
        histórico duas vezes ou passar o resultado de um sinal para o
        outro — acoplamento que a divisão existe para eliminar.
        """
        valor = ctx["valor"]
        historico = ctx["Move"].search(
            ctx["base"] + [("state", "=", "posted")],
            order="invoice_date desc", limit=24)

        if not historico:
            return [{
                "tipo": "fornecedor_novo",
                "grave": False,
                "mensagem": _(
                    "FORNECEDOR NOVO: primeira nota de %(nome)s "
                    "(%(doc)s) nesta empresa. Confira o cadastro e a "
                    "titularidade dos dados bancários antes de pagar."
                ) % {
                    "nome": ctx["partner"].display_name,
                    "doc": ctx["partner"].vat or _("sem CNPJ cadastrado"),
                },
            }]

        if len(historico) < MINIMO_HISTORICO or not valor:
            return []
        valores = [abs(m.amount_total) for m in historico if m.amount_total]
        if not valores:
            return []
        media = sum(valores) / len(valores)
        if not media or valor <= media * FATOR_DESVIO:
            return []
        return [{
            "tipo": "desvio",
            "grave": True,
            "mensagem": _(
                "VALOR FORA DO PADRÃO: %(valor)s contra média de "
                "%(media)s nas últimas %(n)s notas deste "
                "fornecedor (%(fator).1fx acima). Confira se não "
                "há dígito a mais."
            ) % {
                "valor": _valor(ctx["moeda"], valor),
                "media": _valor(ctx["moeda"], media),
                "n": len(valores),
                "fator": valor / media,
            },
        }]

    def _gz_anomalia_cnpj(self, ctx):
        """Situação cadastral do fornecedor na Receita.

        Vale mais que os outros: endereço errado gera rejeição, que é
        chata e reversível. Crédito de fornecedor com inscrição suspensa
        ou baixada pode ser glosado, e aí o dinheiro já saiu.

        O campo depende do gz_addons (consulta ao CNPJ). Sem ele o
        atributo não existe e o sinal simplesmente não aparece — mesmo
        padrão das verificações plugáveis do fechamento.
        """
        partner = ctx["partner"]
        situacao = getattr(partner, "gz_cnpj_situacao", None)

        if situacao in ("suspensa", "inapta", "baixada", "nula"):
            rotulo = dict(
                partner._fields["gz_cnpj_situacao"].selection
            ).get(situacao, situacao)
            motivo = getattr(partner, "gz_cnpj_situacao_motivo", "") or ""
            return [{
                "tipo": "cnpj_irregular",
                "grave": True,
                "mensagem": _(
                    "CNPJ COM SITUAÇÃO %(situacao)s na Receita Federal"
                    "%(motivo)s. Crédito fiscal de fornecedor sem inscrição "
                    "ativa pode ser glosado, e a nota pode ser recusada. "
                    "Confira antes de pagar."
                ) % {
                    "situacao": rotulo.upper(),
                    "motivo": (_(" (%s)") % motivo) if motivo else "",
                },
            }]

        nunca_consultado = situacao in (False, None, "desconhecida")
        e_cnpj = partner.vat and len(
            "".join(c for c in partner.vat if c.isdigit())) == 14
        if nunca_consultado and e_cnpj:
            return [{
                "tipo": "cnpj_nao_consultado",
                "grave": False,
                "mensagem": _(
                    "A situação cadastral deste CNPJ nunca foi consultada. "
                    "O botão 'Buscar na Receita' na ficha do parceiro "
                    "responde em segundos."),
            }]
        return []

    def _gz_anomalia_dia_util(self, ctx):
        """Data do documento em dia sem expediente bancário.

        Calendário BANCÁRIO: nota emitida no Carnaval ou na Sexta-Feira
        Santa é tão suspeita quanto em fim de semana, e antes passava
        despercebida — a verificação olhava só ``weekday()``.
        """
        data = ctx["data"]
        if not data or _dia_util(data, bancario=True):
            return []
        motivo = _motivo_nao_util(data, bancario=True) or _("dia não útil")
        return [{
            "tipo": "dia_nao_util",
            "grave": False,
            "mensagem": _(
                "DATA EM DIA NÃO ÚTIL: %(data)s cai em %(dia)s. "
                "Verifique se a data do documento está correta."
            ) % {
                "data": data.strftime("%d/%m/%Y"),
                "dia": motivo,
            },
        }]

    def _gz_bloco_de_alertas(self, alertas):
        """Formata os sinais para o retorno da ferramenta.

        Devolve dicionário com ``tem_alerta_grave`` no topo. É deliberado:
        o assistente lê o primeiro nível do retorno, e um sinal enterrado
        em lista aninhada é um sinal que não chega ao usuário — foi
        exatamente esse o defeito corrigido em ``gz_aplicar_nfe``.
        """
        if not alertas:
            return {
                "tem_alerta": False,
                "tem_alerta_grave": False,
                "alertas": [],
                "observacao": _(
                    "Nada de anormal nos números (valor, data, recorrência). "
                    "Isto não atesta o mérito da operação."),
            }
        return {
            "tem_alerta": True,
            "tem_alerta_grave": any(a["grave"] for a in alertas),
            "alertas": [a["mensagem"] for a in alertas],
            "tipos": [a["tipo"] for a in alertas],
            "observacao": _(
                "Apresente estes pontos ao usuário ANTES de pedir a "
                "confirmação. Ele decide com eles à vista."),
        }


def _valor(moeda, valor):
    return "%s %s" % (moeda.symbol or "", "{:,.2f}".format(
        float(valor)).replace(",", "X").replace(".", ",").replace("X", "."))
