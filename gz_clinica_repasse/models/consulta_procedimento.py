# -*- coding: utf-8 -*-
"""Linha de procedimento da consulta → linhas de repasse (tarefa T9).

O gatilho é a EXECUÇÃO: a consulta vira finalizada, ou uma linha é
acrescentada a uma consulta já finalizada (o "já que está aqui" do
odontológico). A geração é idempotente — a checagem aqui e o índice único
parcial da linha de repasse no banco — e por isso pode ser chamada de novo
sem medo (a conferência faz isso depois de cadastrada uma regra).

Remover a linha do procedimento cancela o repasse que ainda não foi
apurado; o apurado volta por ajuste negativo.

O repasse ACOMPANHA a linha de procedimento (auditoria A-01, 13/10/2026):
alterar, em consulta finalizada, a quantidade, o procedimento, os valores
que formam a base (`valor_particular`, `valor_associado`,
`gz_valor_antes_voucher`) ou o profissional, a data e a empresa da consulta
refaz o repasse (`gz.clinica.repasse.linha._gz_repasse_refazer`): o
pendente é cancelado e gerado de novo; o apurado recebe ajuste pela
diferença. Antes, a linha nascia na finalização e nunca mais mudava — o
médico corrigia a quantidade de 1 para 3 e o repasse continuava o de 1.

Consulta reaberta (assistente de reabertura): o repasse fica como estava
e é conferido de novo quando ela volta a ser finalizada.
"""
from odoo import api, fields, models

from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_marca

from .repasse_linha import FATURA_PAGA

#: Marca de fluxo do `create` da linha de procedimento: o `gz_clinica`
#: congela o preço gravando campo a campo depois de criar, e cada gravação
#: refaria o repasse com metade dos valores. O `create` gera uma vez, no fim.
#: Vale só com a sentinela do servidor (`gz_clinica/models/gz_marcas.py`):
#: até a FH3 (20/10/2026, pacote 2010a — achado H2-M2 da auditoria) era
#: `True`, e o médico, mandando a chave no contexto da RPC, mudava a
#: quantidade da consulta finalizada sem o repasse acompanhar (3 → 1 com a
#: chave: o procedimento dizia 1 e o repasse continuava o de 3).
CTX_CRIANDO = "gz_repasse_item_criando"


class GzClinicaConsultaProcedimentoRepasse(models.Model):
    _inherit = "gz.clinica.consulta.procedimento"

    #: Campos da linha de procedimento que mudam o repasse: o procedimento
    #: (a regra), a quantidade e o que forma a base — tabela
    #: (`valor_particular` × qtd) e cobrado (`gz_base_comissao`, de
    #: `valor_associado`/`gz_valor_antes_voucher` × qtd).
    _GZ_CAMPOS_REPASSE = frozenset({
        "consulta_id", "procedimento_id", "quantidade", "valor_particular",
        "valor_associado", "gz_valor_antes_voucher"})

    gz_repasse_linha_ids = fields.One2many(
        "gz.clinica.repasse.linha", "consulta_procedimento_id",
        string="Repasses",
        help="Linhas de repasse geradas por este procedimento (a normal e "
             "os ajustes).")

    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        registros = super(
            GzClinicaConsultaProcedimentoRepasse,
            self.with_context(**{CTX_CRIANDO: MARCA})).create(vals_list)
        registros = registros.with_env(self.env)
        registros._gz_repasse_gerar()
        return registros

    def write(self, vals):
        resultado = super().write(vals)
        if (self._GZ_CAMPOS_REPASSE.intersection(vals)
                and not gz_marca(self.env, CTX_CRIANDO)):
            self._gz_repasse_sincronizar()
        return resultado

    @api.ondelete(at_uninstall=False)
    def _unlink_gz_repasse(self):
        """Antes de apagar: cancela o pendente, ajusta o apurado.

        Roda só se a exclusão foi aceita (`gz_clinica` recusa a linha que
        está em fatura antes de chegar aqui). Mesmo caminho da alteração
        (`_gz_repasse_refazer`), com o devido zerado.
        """
        self.sudo().gz_repasse_linha_ids.filtered(
            lambda l: l.tipo_linha == "normal" and l.estado != "cancelado"
        )._gz_repasse_refazer(
            self.env._("Procedimento removido do atendimento"),
            encerrar=True)

    # ------------------------------------------------------------------
    def _gz_repasse_sincronizar(self):
        """O repasse acompanha a linha de procedimento (A-01).

        Só em consulta finalizada: a reaberta é conferida quando volta a
        ser finalizada (o `write` da consulta chama de novo). Sem repasse
        ainda, gera (procedimento trocado para um com regra, linha
        acrescentada); com repasse, refaz (`_gz_repasse_refazer`).
        Idempotente.

        :returns: as linhas normais de repasse criadas.
        """
        itens = self.sudo().filtered(
            lambda p: p.consulta_id.estado == "finalizada")
        if not itens:
            return self.env["gz.clinica.repasse.linha"].sudo().browse()
        normais = itens.gz_repasse_linha_ids.filtered(
            lambda l: l.tipo_linha == "normal" and l.estado != "cancelado")
        criadas = normais._gz_repasse_refazer()
        return criadas | itens._gz_repasse_gerar()

    def _gz_repasse_gerar(self):
        """Gera o repasse das linhas executadas que ainda não têm (§3.4).

        Executada = consulta finalizada, com profissional. Sem regra para o
        profissional, o procedimento e a data local da execução, nenhuma
        linha (Q1). Roda com `sudo` depois de fixadas as linhas: quem
        finaliza (o médico) não lê as regras dos colegas nem cria linha de
        repasse — e a geração não depende de quem clicou.

        :returns: as linhas de repasse criadas (idempotente: vazio na
            segunda chamada).
        """
        Linha = self.env["gz.clinica.repasse.linha"].sudo()
        candidatas = self.sudo().filtered(
            lambda p: p.consulta_id.estado == "finalizada"
            and p.consulta_id.profissional_id)
        if not candidatas:
            return Linha.browse()
        com_repasse = set(Linha.search([
            ("consulta_procedimento_id", "in", candidatas.ids),
            ("tipo_linha", "=", "normal"),
            ("estado", "!=", "cancelado"),
        ]).consulta_procedimento_id.ids)
        Regra = self.env["gz.clinica.repasse.regra"].sudo()
        vals_list = []
        for item in candidatas:
            if item.id in com_repasse:
                continue
            vals = item._gz_repasse_vals(Regra)
            if vals:
                vals_list.append(vals)
        return Linha.create(vals_list) if vals_list else Linha.browse()

    def _gz_repasse_vals(self, Regra, anterior=None):
        """Os valores congelados da linha de repasse, ou None sem regra.

        * fixo: R$ por item × quantidade (base zero);
        * percentual sobre o cobrado: `gz_base_comissao`, o valor antes do
          voucher × quantidade — o voucher é liberalidade da casa e não
          reduz o repasse;
        * percentual sobre a tabela: `valor_particular × quantidade`.

        :param anterior: a linha normal que este cálculo vai substituir
            (A-01). Mesma execução — mesmo profissional, empresa,
            procedimento e data — mantém as CONDIÇÕES copiadas nela (D9:
            regra editada ou arquivada depois não muda o combinado daquele
            atendimento) e o momento; só a quantidade e os valores do
            procedimento entram de novo. Procedimento ou data diferentes:
            a regra vigente na data, como numa execução nova.
        """
        self.ensure_one()
        consulta = self.consulta_id
        profissional = consulta.profissional_id
        empresa = consulta.company_id
        data = consulta._gz_data_local()
        if anterior and anterior.modo and (
                anterior.profissional_id == profissional
                and anterior.company_id == empresa
                and anterior.procedimento_id == self.procedimento_id
                and anterior.data_execucao == data):
            regra_id = anterior.regra_id.id
            modo, percentual = anterior.modo, anterior.percentual
            valor_fixo = anterior.valor_fixo
            base_percentual = anterior.base_percentual
        else:
            regra = Regra._gz_regra_para(
                profissional, self.procedimento_id, data)
            if not regra:
                return None
            regra_id, modo = regra.id, regra.modo
            percentual, valor_fixo = regra.percentual, regra.valor_fixo
            base_percentual = regra.base_percentual
        if anterior and anterior.momento \
                and anterior.profissional_id == profissional:
            momento = anterior.momento
        else:
            momento = profissional._gz_repasse_momento_efetivo(empresa)
        moeda = empresa.currency_id
        quantidade = self.quantidade or 0.0
        tabela = moeda.round((self.valor_particular or 0.0) * quantidade)
        cobrado = moeda.round(self.gz_base_comissao or 0.0)
        if modo == "percentual":
            base = tabela if base_percentual == "tabela" else cobrado
            valor = base * (percentual or 0.0) / 100.0
        else:
            base = 0.0
            valor = (valor_fixo or 0.0) * quantidade
        liberado = momento == "executado" or self._gz_repasse_item_quitado()
        return {
            "company_id": empresa.id,
            "profissional_id": profissional.id,
            "consulta_id": consulta.id,
            "consulta_procedimento_id": self.id,
            "procedimento_id": self.procedimento_id.id,
            "paciente_id": consulta.paciente_id.id,
            "data_execucao": data,
            "competencia": data.replace(day=1),
            "quantidade": quantidade,
            "valor_tabela": tabela,
            "valor_cobrado": cobrado,
            "regra_id": regra_id or False,
            "modo": modo,
            "percentual": percentual if modo == "percentual" else 0.0,
            "valor_fixo": valor_fixo if modo == "fixo" else 0.0,
            "base_percentual": base_percentual
            if modo == "percentual" else False,
            "momento": momento,
            "valor_base": base,
            "valor_repasse": moeda.round(valor),
            "tipo_linha": "normal",
            "estado": "liberado" if liberado else "previsto",
            "currency_id": moeda.id,
        }

    def _gz_repasse_vals_para(self, linha):
        """O que este item vale hoje para o dono da linha normal `linha`.

        None quando o atendimento passou a outro profissional (ou empresa):
        para o dono da linha, o devido é zero. Senão, `_gz_repasse_vals`
        com a linha como anterior.
        """
        self.ensure_one()
        consulta = self.consulta_id
        if (consulta.profissional_id != linha.profissional_id
                or consulta.company_id != linha.company_id):
            return None
        return self._gz_repasse_vals(
            self.env["gz.clinica.repasse.regra"].sudo(), anterior=linha)

    def _gz_repasse_devido(self, linha):
        """Quanto a linha normal `linha` (com os ajustes) deve valer hoje.

        O valor do item hoje (`_gz_repasse_vals_para`); zero sem regra ou
        com o atendimento de outro profissional. Linha APURADA no recebido
        com a fatura do item em aberto também vale zero — o que foi pago
        volta por ajuste até a fatura ser paga de novo. Linha pendente não:
        a situação dela (prevista) já segura o pagamento.
        """
        self.ensure_one()
        vals = self._gz_repasse_vals_para(linha)
        if not vals:
            return 0.0
        if (linha.estado == "apurado" and vals["momento"] == "recebido"
                and not self._gz_repasse_item_quitado()):
            return 0.0
        return vals["valor_repasse"]

    def _gz_repasse_item_quitado(self):
        """No recebido: o item pode ser repassado? (Q4)

        Sim quando não há nada a receber (incluído no convênio, ou zerado
        pelo voucher: não vira linha de fatura) ou quando a fatura do item
        está paga (`paid`/`in_payment`). A fatura do item é a da própria
        linha ou a do plano de tratamento pela `plano_linha_id` (a sessão
        de plano faturado fica coberta pela fatura dele). Parcial não
        libera.

        Mesma regra dos domínios da rotina
        (`gz.clinica.repasse.linha._gz_dominios_conferencia`): se mudar
        aqui, muda lá.
        """
        self.ensure_one()
        if (self.total or 0.0) <= 0.0:
            return True
        faturas = self.fatura_id | self.plano_linha_id.plano_id.fatura_id
        return any(f.payment_state in FATURA_PAGA for f in faturas)

    def action_gz_repasse_gerar(self):
        """Botão da conferência ("Executado sem regra"): gera o que faltou.

        Para depois de cadastrada a regra que faltava. Quem pode é quem
        mexe nas linhas de repasse (o gestor, pela ACL de escrita).
        """
        self.env["gz.clinica.repasse.linha"].check_access("write")
        criadas = self._gz_repasse_gerar()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success" if criadas else "warning",
                "message": self.env._(
                    "%(n)s linha(s) de repasse gerada(s).", n=len(criadas))
                if criadas else self.env._(
                    "Nenhuma linha gerada: sem regra vigente para o "
                    "profissional, o procedimento e a data — sem regra, o "
                    "repasse é R$ 0,00."),
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }


class GzClinicaConsultaRepasse(models.Model):
    _inherit = "gz.clinica.consulta"

    #: Campos da consulta que mudam o repasse das linhas dela: quem
    #: executou, quando (a regra e a competência), onde, e o paciente que a
    #: linha copia. `estado` → finalizada é a execução.
    _GZ_CAMPOS_REPASSE = frozenset({
        "estado", "profissional_id", "data_hora", "company_id",
        "paciente_id"})

    def write(self, vals):
        resultado = super().write(vals)
        if self._GZ_CAMPOS_REPASSE.intersection(vals):
            finalizadas = self.sudo().filtered(
                lambda c: c.estado == "finalizada")
            if finalizadas:
                finalizadas.procedimento_ids._gz_repasse_sincronizar()
        return resultado
