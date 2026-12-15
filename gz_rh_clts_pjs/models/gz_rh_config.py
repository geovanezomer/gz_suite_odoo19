# -*- coding: utf-8 -*-
"""Parâmetros de RH num lugar só, com padrão e tolerância a lixo.

POR QUE ESTE ARQUIVO EXISTE (07/09/2026)
========================================
Oito valores estavam fixos no código — validade de ASO, antecedência
dos alertas, janela da nota PJ, heurística do turno noturno. Cada um
deles é decisão da OPERAÇÃO, não da lei, e mudar exigia editar código
e reinstalar.

Sem um leitor central, cada ponto repetiria o mesmo `get_param` com o
mesmo fallback, e o dia em que um deles escrevesse o padrão errado
ninguém notaria — o valor divergiria em silêncio. Aqui o padrão mora
uma vez.

**Configuração quebrada não pode derrubar a apuração.** Se alguém
digitar texto num campo numérico, o leitor devolve o padrão em vez de
levantar exceção no meio de um cron. Perder a personalização é
recuperável; perder a folha do mês não é.

O QUE NÃO ESTÁ AQUI, DE PROPÓSITO
---------------------------------
Valores que a LEI fixa não viram configuração — expor um campo dá a
impressão de que há escolha onde não há:

* hora noturna reduzida de 52min30s (art. 73 §1º da CLT);
* aquisitivo de 12 meses e concessivo de 12 (arts. 130 e 134);
* janela noturna 22h–05h — é o urbano do art. 73. O rural é outro
  (lavoura 21h–05h, pecuária 20h–04h), e o dia em que houver
  atividade rural aqui isso entra com o aviso legal junto, não antes.

O limite de 2h/dia é exceção deliberada: virou configurável a pedido
da operação, e o texto na tela diz que subir o número silencia o
aviso, não muda a lei.
"""
from odoo import api, models

#: chave -> (padrão, conversor)
PADROES = {
    # ── Ponto ──────────────────────────────────────────────────────
    "gz_rh.impares_para_atividade": (3, int),
    "gz_rh.noturno_pareia_saida_apos": (20.0, float),
    "gz_rh.noturno_pareia_entrada_antes": (8.0, float),
    # ── Hora extra ─────────────────────────────────────────────────
    "gz_rh.limite_extra_dia": (2.0, float),
    "gz_rh.limite_extra_mes": (0.0, float),
    "gz_rh.extra_acima_do_limite": ("alerta", str),
    # ── Saúde ocupacional e férias ─────────────────────────────────
    "gz_rh.aso_validade_dias": (365, int),
    "gz_rh.aso_alerta_dias": (30, int),
    "gz_rh.ferias_alerta_dias": (60, int),
    # ── Fechamento PJ ──────────────────────────────────────────────
    "gz_rh.pj_tolerancia": (0.05, float),
    "gz_rh.holerite_tolerancia": (0.01, float),
    # FGTS: 8% pela Lei 8.036/90 art. 15. Configurável porque
    # aprendiz recolhe 2% e contrato verde-amarelo teve alíquota
    # própria — e porque fixar em código obrigaria deploy para
    # mudar número que a lei muda.
    "gz_rh.fgts_aliquota": (8.0, float),
    "gz_rh.pj_nota_janela_dias": (45, int),
    "gz_rh.pj_contrato_alerta_dias": (30, int),
    # ── Banco de horas ─────────────────────────────────────────────
    "gz_rh.banco_alerta_meses": (3, int),
}


class GzRhConfig(models.AbstractModel):
    _name = "gz.rh.config"
    _description = "Leitura dos parâmetros de RH"

    @api.model
    def _gz_chave_do_rh(self, chave):
        """FIX-3 (0811p): só parâmetro do RH — os de `PADROES` ou com o
        prefixo `gz_rh.`. O leitor roda em `sudo`; sem o filtro devolvia
        `database.secret` (assina tokens e links) a quem pedisse."""
        return isinstance(chave, str) and (
            chave in PADROES or chave.startswith("gz_rh."))

    @api.private  # FIX-3 (0811p): era RPC público para todo interno
    @api.model
    def gz_get(self, chave):
        """Valor da chave, ou o padrão se ausente ou inválido.

        Chave fora do RH devolve `None` (nada é lido)."""
        if not self._gz_chave_do_rh(chave):
            return None
        padrao, conversor = PADROES.get(chave, (None, str))
        bruto = self.env["ir.config_parameter"].sudo().get_param(chave)
        if bruto in (None, False, ""):
            return padrao
        try:
            return conversor(bruto)
        except (TypeError, ValueError):
            return padrao

    @api.private  # FIX-3 (0811p): era RPC público para todo interno
    @api.model
    def gz_ligado(self, chave):
        """Booleano guardado como parâmetro (só chave do RH)."""
        if not self._gz_chave_do_rh(chave):
            return False
        bruto = self.env["ir.config_parameter"].sudo().get_param(chave)
        return str(bruto).lower() in ("true", "1")
