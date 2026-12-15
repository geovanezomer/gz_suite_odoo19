# -*- coding: utf-8 -*-
"""Cadastro e enriquecimento automático dos fornecedores das notas.

O QUE FAZ, NA ORDEM QUE VOCÊ DEFINIU
====================================
1. Nota com emitente **já cadastrado** → completa o que está vazio pela
   consulta ao CNPJ.
2. Nota com emitente **não cadastrado** → cria o parceiro com o que o
   XML traz, depois completa pela consulta.

Em nenhum dos dois o dado existente é sobrescrito. O
`gz_consultar_cnpj(sobrescrever=False)` preenche vazio e REGISTRA
divergência — que é o comportamento certo: quem digitou à mão pode ter
tido motivo (nome fantasia que o cliente usa, endereço de entrega
diferente do fiscal). A divergência fica no chatter para alguém decidir.

POR QUE ISTO ANTES DO LANÇAMENTO AUTOMÁTICO
===========================================
Fatura precisa de parceiro. Sem cadastro, o lançamento cria um parceiro
pobre — só nome e CNPJ do XML — e ninguém volta para completar.

E melhora TODAS as sugestões seguintes: com o parceiro cadastrado, o
arbitrador identifica a linha do extrato pelo CNPJ (a fonte que não
erra), a memória por fornecedor passa a existir, e o histórico "quanto
paguei a este fornecedor" responde.

CUIDADO COM A API
=================
A consulta ao CNPJ é chamada externa, com limite de requisições. Por
isso: um lote por execução, diário e não horário, e um campo que marca
quando foi consultado — para não repetir o mesmo CNPJ toda noite.
"""
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class GzNfeRecebidaFornecedor(models.Model):
    _inherit = "gz.nfe.recebida"

    @api.model
    def _cron_cadastrar_fornecedores(self, limite=None):
        """Cadastra e enriquece os emitentes das notas recebidas."""
        Param = self.env["ir.config_parameter"].sudo()
        limite = int(limite or Param.get_param(
            "gz_mcp.fornecedor_limite_por_execucao", 40))
        dias_recontultar = int(Param.get_param(
            "gz_mcp.fornecedor_reconsultar_dias", 180))

        # CNPJs das PRÓPRIAS empresas do grupo.
        #
        # Nas transferências entre estabelecimentos, Içara emite nota
        # contra Morro da Fumaça. Sem este filtro, o CNPJ de Içara
        # viraria um "fornecedor" — parceiro duplicado do que já existe
        # como empresa, com memória de classificação própria e um
        # histórico de compras que na verdade é movimento interno.
        empresas_grupo = self.env["res.company"].sudo().search([])
        # Mapa CNPJ→empresa montado uma vez; usado no laço sem re-busca.
        mapa_proprios = {}
        for e in empresas_grupo:
            cnpj = "".join(c for c in (e.vat or "") if c.isdigit())
            if cnpj:
                mapa_proprios[cnpj] = e
        proprios = set(mapa_proprios.keys())

        # Notas sem parceiro vinculado, com CNPJ do emitente.
        notas = self.sudo().search([
            ("partner_id", "=", False),
            ("emitente_cnpj", "!=", False),
        ], order="data_emissao desc", limit=limite)

        Partner = self.env["res.partner"].sudo()
        criados = vinculados = enriquecidos = falhas = 0

        for nota in notas:
            doc = "".join(c for c in (nota.emitente_cnpj or "")
                          if c.isdigit())
            if len(doc) not in (11, 14):
                continue
            if doc in proprios:
                # Empresa do grupo: vincula ao parceiro que já existe
                # (toda res.company tem um), sem criar cadastro novo.
                # O mapa CNPJ→empresa é montado UMA vez antes do laço
                # (mapa_proprios), não a cada nota.
                empresa_irma = mapa_proprios.get(doc)
                if empresa_irma and empresa_irma.partner_id:
                    nota.partner_id = empresa_irma.partner_id.id
                    vinculados += 1
                continue
            try:
                with self.env.cr.savepoint():
                    parceiro = self._gz_achar_parceiro(Partner, doc)
                    if not parceiro:
                        parceiro = self._gz_criar_do_xml(Partner, nota, doc)
                        criados += 1
                    nota.partner_id = parceiro.id
                    vinculados += 1
                    if self._gz_precisa_consultar(parceiro, dias_recontultar):
                        if self._gz_enriquecer(parceiro):
                            enriquecidos += 1
                self.env.cr.commit()
            except Exception as exc:  # noqa: BLE001
                falhas += 1
                _logger.info("Fornecedor da nota %s não cadastrado: %s",
                             nota.id, str(exc)[:120])

        _logger.info(
            "GZ fornecedores: %s criado(s), %s vinculado(s), "
            "%s enriquecido(s), %s falha(s) de %s nota(s).",
            criados, vinculados, enriquecidos, falhas, len(notas))
        return True

    # ------------------------------------------------------------------
    @api.model
    def _gz_achar_parceiro(self, Partner, doc):
        """Pelo documento normalizado, que é indexado."""
        campo = ("gz_doc_norm" if "gz_doc_norm" in Partner._fields
                 else "vat")
        return Partner.with_context(active_test=False).search(
            [(campo, "=", doc)], limit=1)

    @api.model
    def _gz_criar_do_xml(self, Partner, nota, doc):
        """Cria o parceiro com o que a nota traz.

        Só o essencial: nome, documento e a marca de fornecedor. O
        resto vem da consulta ao CNPJ em seguida — a Receita tem o
        cadastro ATUAL, e o XML tem o do momento da emissão.
        """
        # `company_id = False`: o fornecedor é COMPARTILHADO pelas cinco.
        #
        # A mesma DENTAL BRASIL vende para Içara e para Forquilhinha.
        # Criar um parceiro por empresa produziria cinco cadastros do
        # mesmo CNPJ, cinco memórias de classificação separadas, e a
        # pergunta "quanto o grupo paga a este fornecedor" sem resposta.
        #
        # `with_company` na criação: sem isso, as contas a pagar e a
        # receber padrão viriam da empresa do CRON (a primeira), não da
        # empresa da nota.
        vals = {
            "name": (nota.emitente_nome or doc)[:120],
            "vat": doc,
            "is_company": len(doc) == 14,
            "supplier_rank": 1,
            "company_id": False,
        }
        return Partner.with_company(nota.company_id).create(vals)

    @api.model
    def _gz_precisa_consultar(self, parceiro, dias):
        """Evita reconsultar o mesmo CNPJ toda noite.

        A consulta é chamada externa com limite de requisições. Um
        cadastro completo não muda de mês para mês; seis meses é folga
        suficiente para pegar mudança de endereço ou baixa na Receita.
        """
        campo = "gz_cnpj_consultado_em"
        if campo not in parceiro._fields:
            return True
        ultima = parceiro[campo]
        if not ultima:
            return True
        # `gz_cnpj_consultado_em` é DATETIME, não Date. Subtrair
        # `Date.context_today` (date) de um datetime levanta TypeError
        # e a exceção seria engolida pelo `except` do laço — o cadastro
        # não seria enriquecido e ninguém saberia por quê.
        return (fields.Datetime.now() - ultima).days >= dias

    @api.model
    def _gz_enriquecer(self, parceiro):
        """Completa o vazio pela Receita. NÃO sobrescreve.

        `sobrescrever=False` é deliberado: quem digitou à mão pode ter
        tido motivo. A divergência é registrada no chatter, e alguém
        decide — o sistema não decide por conta própria qual fonte
        está certa.
        """
        if not hasattr(parceiro, "gz_consultar_cnpj"):
            return False
        r = parceiro.gz_consultar_cnpj(sobrescrever=False)
        if r and r.get("divergencias"):
            _logger.info(
                "Fornecedor %s: %s divergência(s) entre cadastro e "
                "Receita, registradas no chatter.",
                parceiro.display_name, len(r["divergencias"]))
        return bool(r and r.get("preenchidos"))

    # ==================================================================
    # Fatura em rascunho — a partir da data configurada
    # ==================================================================
    @api.model
    def _cron_lancar_rascunho(self, limite=None):
        """Cria fatura em RASCUNHO para as notas a partir da data.

        A data vem de `res.company.gz_nfe_lancar_auto_desde`, e o
        interruptor de `gz_nfe_lancar_auto`. Por empresa: cada uma pode
        ter data diferente, porque quem assume o financeiro de uma não
        assume o das outras no mesmo dia.

        RASCUNHO, não postada. Nota de fornecedor traz imposto,
        vencimento e rateio que merecem conferência. Postar em lote
        seria errar em lote — e estorno de nota lançada custa mais que
        a conferência.

        O ganho para a conciliação é imediato: com a fatura existindo,
        o arbitrador acha o TÍTULO (peso 100) em vez da parcela (90), e
        o wizard mostra "conferir e confirmar" no lugar de "lançar a
        nota".
        """
        limite = int(limite or self.env["ir.config_parameter"].sudo()
                     .get_param("gz_mcp.rascunho_limite_por_execucao", 50))

        empresas = self.env["res.company"].sudo().search([
            ("gz_nfe_lancar_auto", "=", True),
            ("gz_nfe_lancar_auto_desde", "!=", False),
        ]) if "gz_nfe_lancar_auto" in self.env["res.company"]._fields else None
        if not empresas:
            return True

        if "ai.tool" not in self.env:
            return True
        Ferramenta = self.env["ai.tool"].sudo()
        total_ok = total_erro = 0
        # Teto TOTAL, não por empresa.
        #
        # Com `limit=limite` dentro do laço e cinco empresas, o cron
        # lançaria 250 notas por noite em vez de 50 — cinco vezes mais
        # documentos contábeis do que o operador esperava conferir. O
        # restante fica para a próxima execução.
        restante = limite

        for empresa in empresas:
            if restante <= 0:
                break
            notas = self.sudo().search([
                ("company_id", "=", empresa.id),
                ("estado_lancamento", "=", "pendente"),
                ("situacao_tipo", "=", "autorizada"),
                ("move_id", "=", False),
                ("xml_id", "!=", False),
                ("partner_id", "!=", False),
                ("data_emissao", ">=", empresa.gz_nfe_lancar_auto_desde),
            ], order="data_emissao", limit=restante)

            for nota in notas:
                try:
                    with self.env.cr.savepoint():
                        Ferramenta._gz_nfe_recebida_lancar({
                            "id": nota.id,
                            "company_id": empresa.id,
                        })
                        total_ok += 1
                        restante -= 1
                    self.env.cr.commit()
                except Exception as exc:  # noqa: BLE001
                    total_erro += 1
                    _logger.info(
                        "Nota %s não virou rascunho: %s",
                        nota.numero or nota.id, str(exc)[:150])

        if total_erro:
            # Falha aqui é silenciosa por natureza — roda de madrugada.
            # WARNING e não INFO para aparecer em qualquer filtro de
            # log, e com a contagem para dar a dimensão.
            _logger.warning(
                "GZ lançamento automático: %s nota(s) NÃO viraram "
                "fatura. Veja as linhas acima com o motivo de cada uma.",
                total_erro)
        _logger.info(
            "GZ lançamento automático: %s fatura(s) em rascunho, "
            "%s falha(s), em %s empresa(s). Teto de %s por execução.",
            total_ok, total_erro, len(empresas), limite)
        return True
