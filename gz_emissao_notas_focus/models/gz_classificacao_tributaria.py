# -*- coding: utf-8 -*-
"""Classificação tributária do IBS e da CBS.

**Por que um modelo próprio e não o `l10n_br_fiscal`.**

O motor fiscal da OCA já traz este dado — e traz muito mais. Instalá-lo
significaria trazer o `l10n_br_account`, que faz
``_inherits = "l10n_br_fiscal.document"`` em `account.move`: toda fatura
vira documento fiscal, com centenas de campos e máquina de estados
própria. Sobre 74 mil linhas que já estendem `account.move`, isso não é
ligar um módulo — é trocar a fundação.

O que se copiou foi o **dado**, não o código: a tabela de classificação
é fato público (código oficial, dispositivo da LC 214/2025, alíquota
legal). Copiar dado não cria acoplamento; copiar `models/tax.py` traria
vinte anos de decisões sobre um modelo que não usamos.

Origem: OCA/l10n-brazil, `l10n_br_fiscal.tax.classification`, AGPL-3.

**O que a classificação decide.** Cada código corresponde a um
dispositivo específico da LC 214/2025, e a redução de alíquota vem
dele. Para uma clínica, a diferença é grande:

===========  ========  =========  =========
Código       Redução   IBS efet.  CBS efet.
===========  ========  =========  =========
``000001``   0%        0,1000%    0,9000%
``200029``   **60%**   0,0400%    0,3600%
``410004``   100%      0          0
===========  ========  =========  =========

``200029`` é "Fornecimento dos serviços de saúde humana (Anexo III)" —
o caso da clínica. Usar ``000001`` por engano informa imposto 2,5 vezes
maior do que o devido, e o erro não produz rejeição: a nota é
autorizada com número errado.

**Sobre o Simples Nacional.** A obrigatoriedade só chega em 1º de
janeiro de 2027 (Ato Conjunto RFB/CGIBS nº 4/2026, Art. 1º § 1º). Mas a
própria Focus recomenda o envio facultativo antes disso, porque é o que
permite ao cliente PJ visualizar e, futuramente, se creditar do imposto
da etapa anterior. Quem não informa perde espaço no B2B.

Por isso o cálculo funciona igual no Simples — o que muda é só que
ninguém recolhe em 2026.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .reforma_calculo import arredondar, dec

_logger = logging.getLogger(__name__)

class GzAliquotaIbsCbs(models.Model):
    """Alíquotas de IBS e CBS vigentes por período.

    **Por que tabela e não constante.** A primeira versão tinha
    ``ALIQUOTA_IBS_2026 = 0.1`` no topo do arquivo. Errado por dois
    motivos, e o segundo é o pior:

    1. A reforma brasileira muda a cada rodada de regulamentação. Toda
       mudança viraria alteração de código, deploy e risco — para um
       número que o contador sabe e o programador não.

    2. **A alíquota é do período, não do momento.** Uma nota de
       competência de dezembro emitida em janeiro precisa da alíquota de
       dezembro. Constante no código usa sempre a atual, e o erro só
       aparece quando alguém confere uma nota antiga.

    O que já se conhece do cronograma:

    ==========  ========  ========  ========
    Período     IBS UF    IBS Mun   CBS
    ==========  ========  ========  ========
    2026        0,1%      0%        0,9%
    2027-2028   0,05%     0,05%     a definir
    2029-2032   progressivo — ICMS/ISS caem enquanto o IBS sobe
    2033        integral
    ==========  ========  ========  ========

    Só 2026 vem com valor de verdade. 2027 vem com o que a lei já fixou
    e a CBS em zero, **desativado**, para que ninguém emita com número
    inventado — quando o valor sair, é preencher e ativar.
    """

    _name = "gz.aliquota.ibscbs"
    _description = "Alíquotas de IBS e CBS por vigência"
    _order = "data_inicio desc"
    _rec_name = "nome"

    nome = fields.Char("Vigência", required=True)
    data_inicio = fields.Date("Início", required=True, index=True)
    data_fim = fields.Date(
        "Fim", index=True,
        help="Em branco = vigente por prazo indeterminado.")
    ibs_uf = fields.Float(
        "IBS estadual (%)", digits=(6, 4), default=0.0,
        help="Alíquota antes da redução da classificação tributária.")
    ibs_mun = fields.Float("IBS municipal (%)", digits=(6, 4), default=0.0)
    cbs = fields.Float("CBS (%)", digits=(6, 4), default=0.0)
    active = fields.Boolean(
        default=True,
        help="Desative vigências futuras cujas alíquotas ainda não foram "
             "fixadas em lei. Melhor não enviar nada que enviar um "
             "número inventado.")
    observacao = fields.Text("Observação")

    company_id = fields.Many2one(
        "res.company", string="Empresa",
        help="Em branco, vale para todas. Use apenas se alguma empresa "
             "tiver regime específico.")

    @api.constrains("data_inicio", "data_fim")
    def _check_periodo(self):
        for registro in self:
            if registro.data_fim and registro.data_fim < registro.data_inicio:
                raise UserError(_(
                    "A data final da vigência '%s' é anterior à inicial."
                ) % registro.nome)

    @api.model
    def gz_vigente(self, data=None, company=None):
        """Vigência aplicável a uma data.

        Devolve o registro ou recordset vazio. Não inventa fallback: sem
        vigência configurada, quem chama decide o que fazer — e a
        decisão certa é não enviar o bloco, não chutar alíquota.
        """
        data = data or fields.Date.context_today(self)
        if isinstance(data, str):
            data = fields.Date.to_date(data)
        company = company or self.env.company
        return self.search([
            ("data_inicio", "<=", data),
            "|", ("data_fim", "=", False), ("data_fim", ">=", data),
            "|", ("company_id", "=", False), ("company_id", "=", company.id),
        # `nulls last` (RT27 E8, BUG-14): em `desc` o PostgreSQL põe NULL primeiro, e a vigência
        # geral (sem empresa) vencia a específica da empresa.
        ], order="company_id desc nulls last, data_inicio desc", limit=1)

    # ── RT27 fase 1 (item C): 2027 e 2028 separadas ──────────────────
    #: A vigência 2027 nasceu "2027-2028" (fim 2028-12-31): uma CBS de 2028 diferente sairia
    #: com a de 2027 sem aviso. Fica 2027 até 2027-12-31 e 2028 separada, DESATIVADA (CBS a
    #: confirmar): nota de competência 2028 para na validação 6 ("sem vigência ativa").
    _GZ_RT_NOME_2027_ANTIGO = "2027-2028 — CBS a definir"

    @api.model
    def _gz_rt_separar_2028(self):
        """Dono do ajuste (idempotente). Chamado pela migração post 19.0.18.25.0 e, na
        instalação, pelo dado do módulo. Só mexe na linha 2027 do módulo se ela AINDA terminar em
        2028-12-31 (uma edição manual vence) e só cria a 2028 se não houver linha geral que já
        cubra 2028. Devolve o que fez, para o log."""
        Vigencia = self.sudo().with_context(active_test=False)
        feito = []
        v2027 = self.env.ref("gz_emissao_notas_focus.aliquota_ibscbs_2027",
                             raise_if_not_found=False)
        v2027 = v2027.sudo() if v2027 else Vigencia
        if v2027 and v2027.data_fim == fields.Date.to_date("2028-12-31"):
            vals = {"data_fim": fields.Date.to_date("2027-12-31")}
            if v2027.nome == self._GZ_RT_NOME_2027_ANTIGO:
                vals["nome"] = "2027 — CBS a definir"
            v2027.write(vals)
            feito.append("2027 termina em 31/12/2027")
        cobre_2028 = Vigencia.search([
            ("id", "not in", v2027.ids), ("company_id", "=", False),
            ("data_inicio", "<=", fields.Date.to_date("2028-12-31")),
            "|", ("data_fim", "=", False), ("data_fim", ">=", fields.Date.to_date("2028-01-01")),
        ], limit=1)
        if not cobre_2028:
            ref = v2027 or Vigencia.browse()
            nova = Vigencia.create({
                "nome": "2028 — CBS a confirmar",
                "data_inicio": fields.Date.to_date("2028-01-01"),
                "data_fim": fields.Date.to_date("2028-12-31"),
                "ibs_uf": ref.ibs_uf if ref else 0.05,
                "ibs_mun": ref.ibs_mun if ref else 0.05,
                "cbs": ref.cbs if ref else 0.0,
                "active": False,
                "observacao": "DESATIVADA de propósito (RT27 fase 1). Mesmas alíquotas de "
                              "referência de 2027; a CBS de 2028 ainda precisa ser confirmada. "
                              "Enquanto desativada, nota de competência 2028 não é emitida "
                              "(sem vigência ativa). Confirme a CBS e marque como ativa.",
            })
            self.env["ir.model.data"].sudo().create({
                "module": "gz_emissao_notas_focus", "name": "aliquota_ibscbs_2028",
                "model": self._name, "res_id": nova.id, "noupdate": True})
            feito.append("2028 criada desativada (id %s)" % nova.id)
        _logger.info("RT27: vigências 2027/2028: %s", "; ".join(feito) or "nada a fazer")
        return feito


class GzClassificacaoTributaria(models.Model):
    """Código de classificação tributária do IBS e da CBS (cClassTrib).

    A tabela oficial é mantida pelo Governo Federal e está em
    https://dfe-portal.svrs.rs.gov.br/DFE/TabelaClassificacaoTributaria
    """

    _name = "gz.classificacao.tributaria"
    _description = "Classificação tributária IBS/CBS (cClassTrib)"
    _order = "codigo"
    _rec_name = "display_name"

    codigo = fields.Char(
        "Código", required=True, index=True, size=6,
        help="cClassTrib — seis dígitos. Cada código corresponde a um "
             "dispositivo específico da LC 214/2025.")
    nome = fields.Char("Descrição", required=True)
    cst = fields.Char(
        "CST", default="000", size=3,
        help="Código de Situação Tributária do IBS/CBS. O mesmo para os "
             "dois tributos.")
    reducao = fields.Float(
        "Redução (%)", digits=(5, 2), default=0.0,
        help="Percentual de redução da alíquota, vindo do dispositivo "
             "legal. Serviços de saúde humana têm 60%.")
    ativo_para_servico = fields.Boolean(
        "Aplicável a serviço", default=False,
        help="Marca as classificações que fazem sentido em NFS-e, para "
             "encurtar a lista na hora de escolher.")
    active = fields.Boolean(default=True)

    display_name = fields.Char(compute="_compute_display_name", store=False)

    _codigo_unico = models.Constraint(
        "unique(codigo)", "Já existe uma classificação com este código.")

    @api.depends("codigo", "nome")
    def _compute_display_name(self):
        for registro in self:
            registro.display_name = "%s — %s" % (
                registro.codigo or "", (registro.nome or "")[:60])

    # ── Cálculo ──────────────────────────────────────────────────────

    def gz_aliquotas(self, data=None, company=None):
        """Alíquotas efetivas na data, já com a redução aplicada.

        Duas coisas se combinam: a **alíquota do período**, que vem da
        vigência, e a **redução da classificação**, que vem do
        dispositivo legal. Nenhuma das duas está no código.

        Devolve ``(ibs_uf, ibs_mun, cbs)`` em pontos percentuais, ou
        ``None`` quando não há vigência — e aí quem chama decide, em vez
        de receber zero e achar que o imposto é zero.
        """
        self.ensure_one()
        vigencia = self.env["gz.aliquota.ibscbs"].gz_vigente(data, company)
        if not vigencia:
            return None
        fator = 1.0 - (self.reducao or 0.0) / 100.0
        return (round(vigencia.ibs_uf * fator, 4),
                round(vigencia.ibs_mun * fator, 4),
                round(vigencia.cbs * fator, 4))

    def _gz_cst(self):
        """O CST é, pela tabela oficial, os TRÊS PRIMEIROS dígitos da
        classificação (200029 → 200). Auditoria de 28/09/2026: o campo tinha
        "000" como padrão, e as classificações cadastradas sem CST — a de
        saúde humana inclusive — iam com CST 000 (tributação integral) ao
        lado de um cClassTrib 200: combinação incompatível na nota."""
        self.ensure_one()
        prefixo = (self.codigo or "")[:3]
        if prefixo.isdigit() and self.cst != prefixo:
            return prefixo
        return self.cst or prefixo or "000"

    def gz_calcular(self, base, data=None, company=None):
        """Valores de IBS e CBS para uma base, na data da competência.

        Devolve o dicionário no formato que a **API da Focus** espera —
        nomes conferidos na documentação de campos deles, não supostos.
        Ou ``{}`` quando não há vigência para a data.

        O IBS se divide entre estadual e municipal. Em 2026 a alíquota
        de teste é integralmente estadual; a partir de 2027 ela se
        reparte, e por isso os dois vêm da vigência em vez de um só.
        """
        self.ensure_one()
        # `arredondar` (reforma_calculo) é o único arredondamento fiscal: meio para cima em
        # Decimal. O `round()` de float dava 4,00 para 20.025,00 × 0,02% (RT27 E1, ENG-03).
        base = arredondar(abs(dec(base or 0.0)))
        aliquotas = self.gz_aliquotas(data, company)
        if aliquotas is None:
            _logger.info(
                "GZ fiscal: sem vigência de alíquotas IBS/CBS para %s — "
                "bloco não calculado.", data or "hoje")
            return {}
        ibs_uf_pct, ibs_mun_pct, cbs_pct = aliquotas

        ibs_uf = arredondar(base * dec(ibs_uf_pct) / 100)
        ibs_mun = arredondar(base * dec(ibs_mun_pct) / 100)
        cbs = arredondar(base * dec(cbs_pct) / 100)

        return {
            "ibs_cbs_situacao_tributaria": self._gz_cst(),
            "ibs_cbs_classificacao_tributaria": self.codigo,
            "ibs_cbs_base_calculo": float(base),
            "cbs_aliquota": "%.4f" % cbs_pct,
            "cbs_valor": "%.2f" % cbs,
            "ibs_uf_aliquota": "%.4f" % ibs_uf_pct,
            "ibs_uf_valor": "%.2f" % ibs_uf,
            "ibs_mun_aliquota": "%.4f" % ibs_mun_pct,
            "ibs_mun_valor": "%.2f" % ibs_mun,
            "ibs_valor_total": "%.2f" % (ibs_uf + ibs_mun),
        }

    @api.model
    def gz_padrao(self, company=None):
        """Classificação padrão da empresa, para quem não informou.

        Sem padrão configurado, recusa em vez de escolher: informar
        ``000001`` numa clínica produz imposto 2,5 vezes maior que o
        devido, e a nota é autorizada assim mesmo.
        """
        company = company or self.env.company
        padrao = getattr(company, "gz_classificacao_tributaria_id", False)
        if padrao:
            return padrao
        raise UserError(_(
            "A empresa %s não tem classificação tributária padrão "
            "configurada.\n\nSem ela não há como calcular IBS e CBS — e "
            "escolher por conta seria pior: cada código corresponde a um "
            "dispositivo da LC 214/2025, com redução de alíquota "
            "própria.\n\nConfigure em Contabilidade → Configuração → "
            "Empresa. Para serviços de saúde humana, o código é 200029 "
            "(redução de 60%%)."
        ) % company.name)


class ResCompanyClassificacao(models.Model):
    _inherit = "res.company"

    gz_classificacao_tributaria_id = fields.Many2one(
        "gz.classificacao.tributaria",
        string="Classificação tributária padrão (IBS/CBS)",
        help="Usada nas notas que não informarem uma própria. Para "
             "clínica e serviços de saúde humana: 200029.")
    gz_enviar_ibs_cbs = fields.Boolean(
        "Enviar IBS/CBS nas notas", default=True,
        help="No Simples Nacional a obrigatoriedade só chega em "
             "01/01/2027. Antes disso o envio é facultativo — mas é o "
             "que permite ao cliente PJ se creditar do imposto da etapa "
             "anterior. Desligue apenas se a prefeitura estiver "
             "rejeitando as notas com os campos novos.")


class FiscalServiceProfileClassificacao(models.Model):
    """Classificação por tipo de serviço.

    A clínica pode ter consulta (saúde humana, 60% de redução) e algum
    serviço administrativo (tributação integral) no mesmo cadastro. A
    classificação acompanha o perfil de serviço, não a empresa, quando
    houver essa distinção.
    """

    _inherit = "l10n_br.fiscal.service.profile"

    gz_classificacao_tributaria_id = fields.Many2one(
        "gz.classificacao.tributaria",
        string="Classificação tributária (IBS/CBS)",
        help="Em branco, usa a padrão da empresa.")
    # Reforma (28/09/2026): cClassTrib, NBS e indicador da operação precisam
    # ser COMPATÍVEIS entre si (Anexo VIII da NFS-e Nacional). O NBS vale
    # para todos, inclusive o Simples, já em 2026.
    gz_codigo_nbs = fields.Char(
        "Código NBS", size=12,
        help="Nomenclatura Brasileira de Serviços, só dígitos (ex.: 123012100 = "
             "1.2301.21.00, serviços de clínica médica). Enviado em TODA nota.")
    gz_cst_pis_cofins = fields.Selection(
        [("01", "01 — Tributável, alíquota básica"), ("02", "02 — Tributável, alíquota diferenciada"),
         ("06", "06 — Alíquota zero"), ("07", "07 — Isenta"), ("08", "08 — Sem incidência"),
         ("09", "09 — Suspensão"), ("49", "49 — Outras operações de saída"), ("99", "99 — Outras")],
        "CST PIS/COFINS na NFS-e",
        help="Em branco: 01 quando há PIS/COFINS próprio ou retido; 00 (Nenhum) quando não há.")
    gz_tipo_operacao = fields.Selection(
        [("1", "1 — Fornecimento com pagamento posterior"),
         ("2", "2 — Recebimento do pagamento com fornecimento já realizado"),
         ("3", "3 — Fornecimento com pagamento já realizado"),
         ("4", "4 — Recebimento do pagamento com fornecimento posterior"),
         ("5", "5 — Fornecimento e recebimento do pagamento concomitantes")],
        "Tipo da operação (tpOper)",
        help="Obrigatório na NFS-e Nacional para compra governamental e para os serviços "
             "25.05, 15.09, 17.12 e 10.05 da LC 116 (a GPR, com 17.12, foi recusada sem ele "
             "em 02/10/2026).")
    gz_indicador_operacao = fields.Char(
        "Indicador da operação (cIndOp)", size=6,
        help="Tabela do Anexo VII (ex.: 030101 = serviço prestado presencialmente "
             "sobre a pessoa). Enviado com o bloco de IBS/CBS.")
