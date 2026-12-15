# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Conciliação da remessa mensal das cooperativas.

O que existia
-------------
Quatro cooperativas enviam, todo mês, a relação de associados com desconto
em fatura. A clínica fatura com base nisso. Nenhum cruzamento era feito
com o cadastro de pacientes.

Consequências, todas silenciosas:

* **titular que cancelou** continua sendo atendido como conveniado — a
  clínica presta o serviço e não recebe;
* **paciente cadastrado que sumiu da remessa** — mesma coisa, e ninguém
  percebe porque ausência não gera evento;
* **dependentes a mais** usando a UC do titular além do autorizado;
* **cobrança duplicada** do associado, que aparece duas vezes na mesma
  competência.

O que os relatórios originais NÃO tinham
----------------------------------------
Analisando os arquivos reais de julho/2026 (Aliança: 1.163 linhas,
R$ 29.440,00; CERGAPA: 213 linhas, R$ 9.044,00), duas lacunas apareceram:

1. **Nenhum traz situação.** Quem cancela some da lista, e detectar isso
   exigiria comparar duas listas de mil linhas todo mês.
2. **A CERGAPA não traz CPF.** Conciliar por nome é frágil: acento,
   abreviação e homônimo quebram o casamento.

Ambas foram resolvidas no template padronizado que a clínica passou a
enviar às quatro — não por parsing mais esperto, que é o caminho que
parece técnico e só empurra o problema.

Uma competência por linha
-------------------------
Os relatórios originais misturavam SETE competências num arquivo de
julho (havia cobrança de 11/2025 sendo paga). Conciliar por data de
pagamento daria número errado; a chave é (cooperativa, competência).

A conferência só aponta (Q51, dono, 05/12/2026)
-----------------------------------------------
Até a obra 0512 a linha "cancelado, mas ativo" tinha o botão "Desativar
convênio", que cancelava o contrato (com multa e cascata) ou tirava o
dependente. Saiu: o que a cooperativa devolve não desativa ninguém. A
divergência continua listada, e a recepção resolve com o titular (a saída
ou o cancelamento pelo termo, no balcão). Os relatórios que a CLÍNICA manda
à cooperativa (inclusão, exclusão, cancelamento) são outra coisa e ficam
no `gz_portal_recepcao`.
"""
import base64
import io
import logging
import re

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .uc import uc_chave

#: correção 1 da obra 0512 (REV-1/Q51): o resumo da tarefa da recepção — com a cooperativa, a
#: competência e a pessoa, é a CHAVE da tarefa (uma por divergência, mesmo com a conciliação
#: rodada de novo ou a planilha reimportada).
RESUMO_DIVERGENCIA = "Remessa %(coop)s %(comp)s: %(nome)s cancelado(a) pela cooperativa"
#: RA-5 (correção 2 da obra 0512): quem marcou "Resolvida" quando a gravação vem do servidor em
#: nome de outro usuário (o balcão); só um `res.users` vale (o cliente não manda registro)
CHAVE_AUTOR_RESOLVIDA = "gz_resolvida_autor"

_logger = logging.getLogger(__name__)

COLUNAS = ["cpf", "uc", "nome", "competencia", "situacao",
           "dependentes", "valor", "data_pagamento"]

#: O que cada coluna significa, para o modelo em branco e para a tela.
#:
#: Existe porque o importador aceitava exatamente estes nomes e NÃO
#: havia como descobri-los: quem preenchia a planilha adivinhava, errava
#: um acento, e a importação recusava sem dizer o que faltava.
#:
#: `obrigatoria` é o que a linha precisa para ser conciliável. `uc` OU
#: `cpf` bastam — a CERGAPA não manda CPF, e exigir os dois inviabilizaria
#: a cooperativa que já é a maior em número de UCs.
DESCRICAO_COLUNAS = [
    ("uc", "Unidade consumidora", True,
     "3.249.091-84",
     "O número da UC como a cooperativa escreve. Pontos e hífen podem "
     "ficar — a comparação é por dígitos."),
    ("cpf", "CPF do titular", False,
     "12345678900",
     "Só números. Quando a cooperativa não manda CPF, deixe vazio e a "
     "conciliação usa a UC."),
    ("nome", "Nome do consumidor", False,
     "ADAO NUNCIO FELICIANO",
     "Como está no cadastro da cooperativa. Serve para conferência "
     "humana — NUNCA para casar registro, porque acento e abreviação "
     "quebram."),
    ("competencia", "Competência", True,
     "07/2026",
     "Mês de referência da cobrança. Uma linha por competência: os "
     "relatórios originais misturavam sete num arquivo só."),
    ("situacao", "Situação", False,
     "ativo",
     "ativo, cancelado ou suspenso. Vazio vale como ativo. Nenhum "
     "relatório original trazia isto — quem cancela some da lista, e "
     "detectar sumiço exige comparar duas listas de mil linhas."),
    ("dependentes", "Dependentes", False,
     "1",
     "Quantos dependentes a cooperativa está cobrando nesta UC. Se "
     "vazio, o sistema deduz pelo valor."),
    ("valor", "Valor cobrado", True,
     "72,00",
     "O total descontado na conta de energia. É ele que revela quantas "
     "pessoas há na UC: R$ 72 com mensalidade de R$ 36 são duas."),
    ("data_pagamento", "Data do pagamento", False,
     "10/08/2026",
     "Quando a cooperativa repassou. Opcional."),
]


class ConvenioRemessa(models.Model):
    _name = "gz.clinica.convenio.remessa"
    _description = "Remessa mensal da cooperativa"
    _inherit = ["mail.thread"]
    _order = "competencia desc, id desc"
    _rec_name = "display_name"

    cooperativa_id = fields.Many2one(
        "res.partner", string="Cooperativa", required=True,
        domain=[("is_convenio", "=", True)], tracking=True, help="Cooperativa que enviou a lista de cobrança do mês.")
    competencia = fields.Char(
        string="Competência", required=True, tracking=True,
        help="AAAA-MM. É a chave da conciliação — não a data de "
             "pagamento, porque uma remessa costuma trazer competências "
             "atrasadas junto com a do mês.")
    arquivo = fields.Binary(string="Planilha", attachment=True, help="Planilha da cooperativa. Use o modelo padrão (botão 'Baixar modelo').")
    arquivo_nome = fields.Char(string="Nome do arquivo", help="Nome do arquivo importado.")
    estado = fields.Selection(
        [("rascunho", "Rascunho"), ("importado", "Importado"),
         ("conciliado", "Conciliado")],
        default="rascunho", tracking=True, help="Rascunho, importado ou conciliado com os cadastros.")

    linha_ids = fields.One2many(
        "gz.clinica.convenio.remessa.linha", "remessa_id", string="Linhas", help="Uma linha por associado cobrado na conta de energia.")

    total_linhas = fields.Integer(compute="_compute_totais", store=True, help="Associados na remessa.")
    total_valor = fields.Monetary(compute="_compute_totais", store=True, help="Soma cobrada pela cooperativa.")
    total_ativos = fields.Integer(compute="_compute_totais", store=True, help="Associados informados como ativos.")
    total_cancelados = fields.Integer(compute="_compute_totais", store=True, help="Associados informados como cancelados.")
    total_divergencias = fields.Integer(compute="_compute_totais", store=True, help="Linhas que não batem com o cadastro — conferir antes de fechar o mês.")
    currency_id = fields.Many2one(
        "res.currency", default=lambda s: s.env.company.currency_id)

    @api.depends("linha_ids", "linha_ids.valor", "linha_ids.situacao",
                 "linha_ids.divergencia")
    def _compute_totais(self):
        for rec in self:
            linhas = rec.linha_ids
            rec.total_linhas = len(linhas)
            rec.total_valor = sum(linhas.mapped("valor"))
            rec.total_ativos = len(linhas.filtered(
                lambda l: l.situacao == "ativo"))
            rec.total_cancelados = len(linhas.filtered(
                lambda l: l.situacao == "cancelado"))
            rec.total_divergencias = len(linhas.filtered("divergencia"))

    @api.depends("cooperativa_id", "competencia")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s — %s" % (
                rec.cooperativa_id.name or "?", rec.competencia or "?")

    _unique_remessa = models.Constraint(
        "UNIQUE(cooperativa_id, competencia)",
        "Já existe remessa desta cooperativa para esta competência.")

    # ------------------------------------------------------------------
    # Importação
    # ------------------------------------------------------------------
    def action_gz_importar(self):
        """Lê a planilha e cria as linhas.

        Apaga as linhas anteriores: reimportar é o caminho normal quando
        a cooperativa manda arquivo corrigido, e acumular as duas versões
        dobraria os valores sem aviso.
        """
        self.ensure_one()
        if not self.arquivo:
            raise UserError(_("Anexe a planilha antes de importar."))

        try:
            import openpyxl
        except ImportError:
            raise UserError(_(
                "A biblioteca openpyxl não está instalada no servidor."))

        dados = base64.b64decode(self.arquivo)
        try:
            wb = openpyxl.load_workbook(io.BytesIO(dados), data_only=True)
        except Exception as exc:  # noqa: BLE001
            raise UserError(_("Não foi possível ler a planilha: %s") % exc)

        aba = wb["Convenio"] if "Convenio" in wb.sheetnames else wb.active
        cabecalho, primeira = self._gz_localizar_cabecalho(aba)
        if not cabecalho:
            raise UserError(_(
                "Não encontrei a linha de cabeçalho técnico na planilha.\n\n"
                "Ela deve conter as colunas: %s\n\n"
                "Use o modelo enviado às cooperativas.") % ", ".join(COLUNAS))

        # Q64 (correção 2 da obra 0512, RA-4): o "Resolvida" sobrevive à reimportação — guardado
        # pela chave (cooperativa, competência, pessoa) antes de apagar as linhas, reaplicado na
        # conciliação das novas (a tarefa da recepção não volta)
        resolvidas = self.linha_ids._gz_chaves_resolvidas()
        self.linha_ids.unlink()
        criadas, ignoradas = [], 0
        for linha in aba.iter_rows(min_row=primeira + 1, values_only=True):
            vals = self._gz_ler_linha(linha, cabecalho)
            if not vals:
                ignoradas += 1
                continue
            vals["remessa_id"] = self.id
            criadas.append(vals)

        if not criadas:
            raise UserError(_("Nenhuma linha válida encontrada."))

        self.env["gz.clinica.convenio.remessa.linha"].create(criadas)
        self.estado = "importado"
        self.message_post(body=_(
            "📥 Importadas %(ok)s linha(s); %(ign)s ignorada(s) por estarem "
            "vazias ou incompletas.", ok=len(criadas), ign=ignoradas))
        self._gz_conciliar_linhas(resolvidas)
        return True


    # ------------------------------------------------------------------
    # SEM `@api.model` (08/09/2026): botão de view manda os ids como
    # posicional, e `call_kw_model` os repassa a um método que não os
    # espera — TypeError no clique. O irmão em exame_catalogo.py tinha
    # o mesmo defeito; corrigir um e deixar o outro é como o problema
    # sobrevive.
    def action_gz_baixar_modelo(self):
        """Planilha em branco com as colunas que o importador aceita.

        **Por que isto existe.** O importador procura os nomes técnicos
        em qualquer linha das vinte primeiras — tolerância boa. Mas não
        havia como DESCOBRIR quais são: quem preenchia adivinhava,
        errava um acento, e a importação recusava sem dizer o que
        faltava.

        Duas abas: a de dados, pronta para colar; e a de instruções, com
        o que cada coluna significa e um exemplo. A segunda é o que
        transforma "planilha rejeitada" em "ah, faltava a competência".

        A linha de exemplo vai preenchida e marcada — quem recebe vê o
        formato esperado de data e de valor sem perguntar. E é a
        primeira coisa a apagar, o que o texto diz.
        """
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font, PatternFill
        except ImportError:
            raise UserError(_(
                "A biblioteca openpyxl não está disponível nesta "
                "instalação. Sem ela não é possível gerar a planilha."))

        livro = Workbook()
        dados = livro.active
        dados.title = "Remessa"

        cabecalho = Font(bold=True, color="FFFFFF")
        fundo_obrig = PatternFill("solid", fgColor="0F6E56")
        fundo_opc = PatternFill("solid", fgColor="6E7E76")

        for col, (nome, rotulo, obrigatoria, exemplo, _ajuda) in enumerate(
                DESCRICAO_COLUNAS, start=1):
            # Linha 1: o rótulo humano. Linha 2: o nome TÉCNICO, que é o
            # que o importador procura. Duas linhas porque quem preenche
            # precisa entender, e o sistema precisa casar.
            celula = dados.cell(row=1, column=col, value=rotulo)
            celula.font = cabecalho
            celula.fill = fundo_obrig if obrigatoria else fundo_opc
            celula.alignment = Alignment(horizontal="center")

            tecnica = dados.cell(row=2, column=col, value=nome)
            tecnica.font = Font(bold=True)

            dados.cell(row=3, column=col, value=exemplo)
            dados.column_dimensions[
                celula.column_letter].width = max(len(rotulo) + 4, 16)

        dados.cell(row=4, column=1,
                   value="APAGUE A LINHA 3 (exemplo) e cole seus dados "
                         "a partir daqui. NÃO apague a linha 2.")
        dados.cell(row=4, column=1).font = Font(bold=True, color="993C1D")

        guia = livro.create_sheet("Instruções")
        guia.column_dimensions["A"].width = 22
        guia.column_dimensions["B"].width = 16
        guia.column_dimensions["C"].width = 22
        guia.column_dimensions["D"].width = 80

        for col, titulo in enumerate(
                ["Coluna (nome técnico)", "Obrigatória", "Exemplo",
                 "O que é"], start=1):
            c = guia.cell(row=1, column=col, value=titulo)
            c.font = cabecalho
            c.fill = fundo_obrig

        for linha, (nome, rotulo, obrigatoria, exemplo, ajuda) in enumerate(
                DESCRICAO_COLUNAS, start=2):
            guia.cell(row=linha, column=1, value="%s (%s)" % (rotulo, nome))
            guia.cell(row=linha, column=2,
                      value="sim" if obrigatoria else "não")
            guia.cell(row=linha, column=3, value=exemplo)
            celula = guia.cell(row=linha, column=4, value=ajuda)
            celula.alignment = Alignment(wrap_text=True, vertical="top")

        fim = len(DESCRICAO_COLUNAS) + 3
        guia.cell(row=fim, column=1, value="Importante").font = Font(bold=True)
        guia.cell(row=fim + 1, column=1, value=(
            "A linha 2 da aba Remessa tem os nomes técnicos e NÃO pode "
            "ser alterada — é por ela que o sistema encontra as colunas. "
            "A ordem das colunas pode mudar; os nomes, não.\n\n"
            "Uma linha por UC e por competência. Se a mesma UC aparece "
            "em dois meses, são duas linhas."))
        guia.cell(row=fim + 1, column=1).alignment = Alignment(
            wrap_text=True, vertical="top")
        guia.merge_cells(start_row=fim + 1, start_column=1,
                         end_row=fim + 1, end_column=4)

        fluxo = io.BytesIO()
        livro.save(fluxo)
        anexo = self.env["ir.attachment"].create({
            "name": "modelo-remessa-cooperativa.xlsx",
            "type": "binary",
            "datas": base64.b64encode(fluxo.getvalue()),
            "mimetype": ("application/vnd.openxmlformats-officedocument."
                         "spreadsheetml.sheet"),
        })
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % anexo.id,
            "target": "self",
        }

    @api.model
    def _gz_localizar_cabecalho(self, aba):
        """Acha a linha dos nomes técnicos, onde quer que ela esteja.

        Procurar em vez de fixar a linha 3: quem preenche a planilha
        acrescenta linhas de título, remove a legenda, cola numa aba
        nova. Fixar a posição transformaria cada uma dessas
        pequenas liberdades num erro de importação.
        """
        for indice, linha in enumerate(
                aba.iter_rows(min_row=1, max_row=20, values_only=True), start=1):
            valores = [str(c).strip().lower() if c else "" for c in linha]
            if "cpf" in valores and "competencia" in valores:
                return {nome: pos for pos, nome in enumerate(valores)
                        if nome in COLUNAS}, indice
        return None, 0

    @api.model
    def _gz_ler_linha(self, linha, cabecalho):
        def pega(campo):
            pos = cabecalho.get(campo)
            if pos is None or pos >= len(linha):
                return None
            return linha[pos]

        cpf = re.sub(r"\D", "", str(pega("cpf") or ""))
        uc = str(pega("uc") or "").strip()
        if not cpf and not uc:
            return None            # linha vazia

        competencia = self._gz_normalizar_competencia(pega("competencia"))
        if not competencia:
            return None

        situacao = str(pega("situacao") or "ativo").strip().lower()
        if situacao not in ("ativo", "cancelado", "suspenso"):
            situacao = "ativo"

        return {
            "cpf": cpf,
            "uc": uc,
            "nome": str(pega("nome") or "").strip(),
            "competencia": competencia,
            "situacao": situacao,
            "dependentes": int(pega("dependentes") or 0),
            "valor": self._gz_para_float(pega("valor")),
            "data_pagamento": self._gz_para_data(pega("data_pagamento")),
        }

    @api.model
    def _gz_normalizar_competencia(self, valor):
        """AAAA-MM a partir do que vier.

        Excel converte 2026-07 em data automaticamente, e cada
        cooperativa digita de um jeito. Aceitar as três formas evita
        recusar arquivo por causa de formatação de célula.
        """
        if not valor:
            return None
        if hasattr(valor, "strftime"):
            return valor.strftime("%Y-%m")
        texto = str(valor).strip()
        m = re.match(r"^(\d{4})[-/](\d{1,2})", texto)
        if m:
            return "%s-%02d" % (m.group(1), int(m.group(2)))
        m = re.match(r"^(\d{1,2})[-/](\d{4})$", texto)   # 07/2026
        if m:
            return "%s-%02d" % (m.group(2), int(m.group(1)))
        return None

    @api.model
    def _gz_para_float(self, valor):
        if valor is None or valor == "":
            return 0.0
        if isinstance(valor, (int, float)):
            return float(valor)
        texto = str(valor).strip().replace(".", "").replace(",", ".")
        try:
            return float(texto)
        except ValueError:
            return 0.0

    @api.model
    def _gz_para_data(self, valor):
        if not valor:
            return False
        if hasattr(valor, "strftime"):
            return fields.Date.to_date(valor)
        try:
            return fields.Date.to_date(str(valor).strip()[:10])
        except (ValueError, TypeError):
            return False

    # ------------------------------------------------------------------
    # Conciliação
    # ------------------------------------------------------------------
    def action_gz_conciliar(self):
        """Cruza cada linha com o cadastro e classifica a divergência."""
        self.ensure_one()
        self._gz_conciliar_linhas(self.linha_ids._gz_chaves_resolvidas())
        return True

    def _gz_conciliar_linhas(self, resolvidas):
        """A conciliação (o botão e a importação): cada linha, os ausentes e o resumo.
        `resolvidas`: as chaves (`_gz_chave_resolucao`) já tratadas pela recepção (Q64)."""
        self.ensure_one()
        for linha in self.linha_ids:
            linha._gz_conciliar(resolvidas)
        self._gz_marcar_ausentes(resolvidas)
        self.estado = "conciliado"
        self.message_post(body=_(
            "🔍 Conciliação concluída: %(div)s divergência(s) em "
            "%(tot)s linha(s).",
            div=self.total_divergencias, tot=self.total_linhas))
        return True

    def _gz_marcar_ausentes(self, resolvidas=frozenset()):
        """Pacientes com esta cooperativa que NÃO vieram na remessa.

        A divergência mais cara, e a única que não tem linha no arquivo:
        são atendimentos sendo prestados sem desconto ativo do outro
        lado. Só aparece cruzando o sentido inverso.
        """
        self.ensure_one()
        # BUG-08 (onda 1): a UC casa pela CHAVE (dígitos sem os zeros à esquerda), não pelo texto
        ucs = set(self.linha_ids.mapped("uc"))
        chaves = {uc_chave(uc) for uc in ucs} - {""}
        cpfs = set(self.linha_ids.mapped("cpf"))

        cadastrados = self.env["gz.clinica.paciente.convenio"].search([
            ("convenio_id", "=", self.cooperativa_id.id),
            ("ativo", "=", True),
        ])
        ausentes = cadastrados.filtered(
            lambda c: (c.gz_uc_chave or uc_chave(c.numero_identificacao)) not in chaves
            and c.numero_identificacao not in ucs
            and re.sub(r"\D", "", c.paciente_id.vat or "") not in cpfs)

        Linha = self.env["gz.clinica.convenio.remessa.linha"]
        for cadastro in ausentes:
            linha = Linha.create({
                "remessa_id": self.id,
                "cpf": re.sub(r"\D", "", cadastro.paciente_id.vat or ""),
                "uc": cadastro.numero_identificacao,
                "nome": cadastro.paciente_id.name,
                "competencia": self.competencia,
                "situacao": "ausente",
                "carteirinha_id": cadastro.id,
                "paciente_id": cadastro.paciente_id.id,
                "divergencia": "ausente_remessa",
            })
            if linha._gz_chave_resolucao() in resolvidas:
                linha.resolvida = True          # Q64: já tratada antes da reimportação

    def action_gz_ver_divergencias(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Divergências — %s") % self.display_name,
            "res_model": "gz.clinica.convenio.remessa.linha",
            "view_mode": "list,form",
            "domain": [("remessa_id", "=", self.id),
                       ("divergencia", "!=", False)],
        }


class ConvenioRemessaLinha(models.Model):
    _name = "gz.clinica.convenio.remessa.linha"
    _description = "Linha da remessa da cooperativa"
    _order = "divergencia desc, nome"
    _rec_name = "nome"

    remessa_id = fields.Many2one(
        "gz.clinica.convenio.remessa", required=True, ondelete="cascade",
        index=True)
    cooperativa_id = fields.Many2one(
        related="remessa_id.cooperativa_id", store=True)

    # ── O que veio no arquivo ─────────────────────────────────────────
    cpf = fields.Char(string="CPF", index=True, help="CPF do associado, conforme a cooperativa.")
    uc = fields.Char(string="UC", index=True, help="Unidade consumidora cobrada.")
    nome = fields.Char(string="Nome", help="Nome como a cooperativa escreve.")
    competencia = fields.Char(string="Competência", index=True, help="Mês de referência da cobrança.")
    situacao = fields.Selection(
        [("ativo", "Ativo"), ("cancelado", "Cancelado"),
         ("suspenso", "Suspenso"), ("ausente", "Não veio na remessa")],
        string="Situação", index=True, help="Situação informada pela cooperativa. 'Não veio na remessa' = cadastrado aqui e fora da lista.")
    dependentes = fields.Integer(string="Dependentes autorizados", help="Dependentes que a cooperativa está cobrando.")
    valor = fields.Monetary(string="Valor", help="Valor cobrado na conta de energia.")
    data_pagamento = fields.Date(string="Pagamento", help="Quando a cooperativa repassou.")
    currency_id = fields.Many2one(
        "res.currency", default=lambda s: s.env.company.currency_id)

    # ── O que a conciliação encontrou ─────────────────────────────────
    paciente_id = fields.Many2one("res.partner", string="Paciente", index=True, help="Associado encontrado no cadastro pelo CPF ou pela UC.")
    carteirinha_id = fields.Many2one(
        "gz.clinica.paciente.convenio", string="Cadastro", help="Vínculo de convênio que corresponde a esta linha.")
    dependentes_cadastrados = fields.Integer(
        string="Dependentes no cadastro", readonly=True, help="Dependentes que temos cadastrados — compare com os cobrados.")
    divergencia = fields.Selection(
        [("sem_cadastro", "No relatório, sem cadastro na clínica"),
         ("ausente_remessa", "Cadastrado, fora do relatório"),
         ("cancelado_ativo", "Cancelado, mas ativo na clínica"),
         ("cancelado_anterior", "Cancelado de contrato anterior"),
         ("dependentes", "Nº de dependentes divergente"),
         ("duplicada", "Linha duplicada")],
        string="Divergência", index=True, help="O que não bate: sem cadastro (inclusive o CPF que não é de ninguém da UC — confira quem é), fora da remessa, cancelado ainda ativo (linha da competência do contrato atual), cancelado de contrato anterior (linha de antes do contrato atual), dependentes diferentes ou duplicado. A conferência só aponta: ninguém é desativado por ela. A recepção resolve com o titular (a saída ou o cancelamento pelo termo, no balcão) e marca \"Resolvida\".")
    resolvida = fields.Boolean(
        string="Resolvida", copy=False,
        help="Marque depois de tratar. A lista de trabalho mostra só o "
             "que ainda está aberto.")
    # Correção 1 da obra 0512 (REV-1/Q51): as unidades da família (a regra de quem a recepção vê).
    unidade_ids = fields.Many2many(
        "res.company", "gz_remessa_linha_unidade_rel", "linha_id", "company_id",
        string="Unidades", compute="_compute_unidade_ids", store=True,
        help="As unidades da família desta linha: a recepção vê só as linhas das suas unidades.")

    @api.depends("carteirinha_id", "cooperativa_id")
    def _compute_unidade_ids(self):
        """A unidade é a da FAMÍLIA (`res.partner._gz_unidades_da_familia`, a mesma regra da
        tarefa do falecimento): a filial do convênio, as consultas, o cadastro. Sem cadastro, a
        filial da cooperativa (ou nenhuma: aí só o gestor vê)."""
        for linha in self:
            cadastro = linha.carteirinha_id.sudo()
            if cadastro:
                pessoa = cadastro.paciente_id if cadastro.tipo_titularidade == "titular" \
                    else (cadastro.titular_id or cadastro.paciente_id)
                linha.unidade_ids = pessoa._gz_unidades_da_familia(cadastro)
            else:
                linha.unidade_ids = linha.cooperativa_id.sudo().convenio_company_id

    # ------------------------------------------------------------------

    def _gz_registrar_uc(self):
        """Cria ou atualiza a `gz.clinica.uc` desta linha.

        Guarda o valor e a competência na UC porque é o que permite a
        conferência "quantos a cooperativa cobra × quantos estão
        cadastrados" — a informação mais útil da remessa, e a que hoje
        a recepção só descobre quando o dependente chega e não está no
        sistema.

        Não levanta: uma falha aqui não pode abortar a conciliação da
        remessa inteira, que é o que a pessoa veio fazer.
        """
        self.ensure_one()
        if not self.uc or not self.cooperativa_id:
            return self.env["gz.clinica.uc"].browse()
        try:
            uc = self.env["gz.clinica.uc"].sudo().gz_localizar(
                self.uc, self.cooperativa_id, criar=True,
                consumidor=self.nome)
            if uc:
                uc.write({
                    "valor_remessa": self.valor,
                    "competencia_remessa": self.competencia,
                    # O nome só é atualizado se estava vazio: a
                    # cooperativa às vezes manda abreviado, e
                    # sobrescrever perderia o que já foi conferido.
                    **({"consumidor": self.nome}
                       if self.nome and not uc.consumidor else {}),
                })
            return uc
        except Exception:  # noqa: BLE001
            _logger.exception(
                "GZ remessa: falha ao registrar a UC %s da linha %s.",
                self.uc, self.id)
            return self.env["gz.clinica.uc"].browse()

    def _gz_conciliar(self, resolvidas=frozenset()):
        """Encontra o cadastro e classifica.

        `resolvidas` (Q64, correção 2 da obra 0512): as chaves (`_gz_chave_resolucao`) que a
        recepção já tinha tratado antes da reimportação — a linha nova com a mesma chave nasce
        "Resolvida" e a tarefa da recepção não volta.

        Casa por UC primeiro, CPF depois. A UC é o vínculo real — um
        titular pode ter duas UCs, e o CPF sozinho não diria qual delas
        tem o convênio. Dentro da UC, a pessoa da linha (`_gz_vinculo_da_uc`).
        """
        self.ensure_one()
        # A UC nasce da remessa. É o que resolve o cadastro por
        # digitação: quando a recepção for ligar o associado, a UC já
        # existe na lista, com o valor cobrado e o nome do consumidor
        # que a cooperativa tem.
        self._gz_registrar_uc()
        Carteirinha = self.env["gz.clinica.paciente.convenio"]
        cadastro, cpf_fora_da_uc = self._gz_vinculo_da_uc()
        # I1-B1 (2010b): CPF que não é de ninguém da UC não procura a pessoa em outra família —
        # a linha fica sem cadastro, para a recepção conferir.
        if not cadastro and self.cpf and not cpf_fora_da_uc:
            cadastro = Carteirinha.search([
                ("convenio_id", "=", self.cooperativa_id.id),
                ("paciente_id.vat", "like", self.cpf[:9]),
            ], limit=1)

        vals = {
            "carteirinha_id": cadastro.id or False,
            "paciente_id": cadastro.paciente_id.id or False,
            "divergencia": False,
        }

        # Duplicidade dentro da própria remessa: mesma UC e competência
        # aparecendo mais de uma vez. Aconteceu nos dois arquivos reais.
        gemeas = self._gz_gemeas()
        if gemeas:
            vals["divergencia"] = "duplicada"
        elif not cadastro:
            vals["divergencia"] = "sem_cadastro"
        elif self.situacao == "cancelado" and cadastro.ativo:
            # A mais cara: a clínica atende como conveniado quem a
            # cooperativa já desligou. C3/BUG-02 (2011): só se a linha é da competência do
            # contrato ATUAL em diante. A "cancelado" de antes dele (remessa atrasada, UC velha
            # repetida) é do contrato anterior. Q51 (obra 0512): as duas só APONTAM — a recepção
            # resolve com o titular; a conferência não desativa ninguém.
            if self._gz_anterior_ao_contrato(cadastro)[0]:
                vals["divergencia"] = "cancelado_anterior"
            else:
                vals["divergencia"] = "cancelado_ativo"
        else:
            usando = Carteirinha.search_count(self._gz_dominio_da_uc() + [
                ("ativo", "=", True),
            ])
            vals["dependentes_cadastrados"] = max(usando - 1, 0)
            if self.dependentes and vals["dependentes_cadastrados"] > self.dependentes:
                vals["divergencia"] = "dependentes"

        if vals["divergencia"] and not self.resolvida \
                and self._gz_chave_resolucao(vals["paciente_id"]) in resolvidas:
            vals["resolvida"] = True
        self.write(vals)
        if self.divergencia == "cancelado_ativo" and not self.resolvida:
            self._gz_divergencia_avisar_recepcao()

    # ── Q64 (correção 2 da obra 0512, RA-4): o "Resolvida" sobrevive à reimportação ─────────
    def _gz_chave_resolucao(self, paciente_id=None):
        """A chave de uma divergência tratada: (cooperativa, competência, pessoa). A pessoa é o
        cadastro achado (`paciente_id`); sem cadastro, o CPF do arquivo. `paciente_id`: o da
        conciliação em curso (antes de gravar)."""
        self.ensure_one()
        pessoa = paciente_id if paciente_id is not None else self.paciente_id.id
        return (self.cooperativa_id.id, self.competencia or "",
                ("paciente", pessoa) if pessoa else ("cpf", re.sub(r"\D", "", self.cpf or "")))

    def _gz_chaves_resolvidas(self):
        """As chaves das linhas "Resolvida" destas (antes de a reimportação apagá-las)."""
        return frozenset(linha._gz_chave_resolucao() for linha in self if linha.resolvida)

    # ── Correção 1 da obra 0512 (REV-1/Q51): a divergência chega à recepção ────────────────
    def _gz_divergencia_familia(self):
        """A ficha da família (o titular) e o resumo da tarefa desta linha."""
        self.ensure_one()
        cadastro = self.carteirinha_id.sudo()
        titular = cadastro.paciente_id if cadastro.tipo_titularidade == "titular" \
            else (cadastro.titular_id or cadastro.paciente_id)
        resumo = _(RESUMO_DIVERGENCIA) % {
            "coop": self.cooperativa_id.name or "", "comp": self.competencia or "",
            "nome": cadastro.paciente_id.name or self.nome or ""}
        return titular, resumo

    def _gz_divergencia_tarefas(self):
        """As tarefas ABERTAS desta divergência (na ficha da família, pelo resumo)."""
        self.ensure_one()
        titular, resumo = self._gz_divergencia_familia()
        return self.env["mail.activity"].sudo().search([
            ("res_model", "=", "res.partner"), ("res_id", "=", titular.id),
            ("summary", "=", resumo)])

    def _gz_divergencia_avisar_recepcao(self):
        """Uma tarefa para cada pessoa da recepção de cada unidade da família
        (`res.company._gz_recepcao_responsaveis`), na ficha do titular (o link da família).
        Idempotente: quem já tem a tarefa aberta desta divergência não ganha outra. Ninguém é
        desativado: a recepção resolve com o titular e marca "Resolvida"."""
        self.ensure_one()
        titular, resumo = self._gz_divergencia_familia()
        if not titular:
            return self.env["mail.activity"]
        responsaveis = self.env["res.users"]
        for unidade in self.unidade_ids:
            responsaveis |= unidade._gz_recepcao_responsaveis()
        ja_tem = self._gz_divergencia_tarefas().mapped("user_id")
        nota = Markup("<p>%s</p>") % _(
            "A cooperativa %(coop)s mandou %(nome)s como CANCELADO(A) na remessa de %(comp)s, "
            "mas no cadastro a pessoa continua ativa. Ninguém foi desativado. Fale com o "
            "titular: se a saída ou o cancelamento foi pedido, faça pelo termo no balcão; se "
            "foi engano da cooperativa, peça a correção a ela. Depois, em Recepção › "
            "Divergências da remessa, marque \"Resolvida\".") % {
            "coop": self.cooperativa_id.name or "", "comp": self.competencia or "",
            "nome": escape(self.carteirinha_id.sudo().paciente_id.name or self.nome or "")}
        feitas = self.env["mail.activity"]
        for usuario in responsaveis - ja_tem:
            feitas |= titular.sudo().activity_schedule(
                "mail.mail_activity_data_todo", summary=resumo, note=nota, user_id=usuario.id)
        return feitas

    def action_gz_marcar_resolvida(self):
        """A recepção (ou o gestor) marca a divergência como resolvida — só este campo; a ACL da
        recepção continua só de leitura (nenhuma escrita genérica). A regra por unidade vale: a
        recepção não marca a linha de outra unidade. A gravação é `_gz_marcar_resolvida` (a
        mesma do balcão)."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "action_gz_marcar_resolvida")
        self.check_access("read")
        self._gz_marcar_resolvida(self.env.user)
        return True

    @api.private
    def _gz_marcar_resolvida(self, autor):
        """O "Resolvida" do botão do backend e do balcão: marca as linhas abertas pela gravação
        ÚNICA (o `write`, que conclui as tarefas — RA-5), em nome de `autor`. Quem chama já
        conferiu quem pode (o botão: papel + regra da unidade; o balcão: a porta da unidade).
        Devolve as linhas marcadas."""
        marcadas = self.sudo().filtered(lambda l: not l.resolvida)
        if marcadas:
            marcadas.with_context(**{CHAVE_AUTOR_RESOLVIDA: autor}).write({"resolvida": True})
        return marcadas

    def write(self, vals):
        """RA-5 (correção 2 da obra 0512): "Resolvida" ligado por QUALQUER caminho (o botão, o
        balcão, o interruptor do gestor na lista, a reimportação) conclui as tarefas da recepção
        desta divergência — uma gravação só."""
        abrem = self.filtered(lambda l: not l.resolvida) if vals.get("resolvida") \
            else self.browse()
        resultado = super().write(vals)
        if abrem:
            autor = self.env.context.get(CHAVE_AUTOR_RESOLVIDA)
            if not (isinstance(autor, models.BaseModel) and autor._name == "res.users"):
                autor = self.env.user
            abrem._gz_concluir_tarefas_resolvida(autor)
        return resultado

    def _gz_concluir_tarefas_resolvida(self, autor):
        """Conclui as tarefas abertas da divergência destas linhas (já marcadas "Resolvida")."""
        for linha in self.sudo():
            tarefas = linha._gz_divergencia_tarefas() if linha.carteirinha_id else None
            if tarefas:
                tarefas.sudo().action_feedback(
                    feedback=_("Divergência marcada como resolvida por %s.") % (autor.name or ""))

    @api.model
    def _gz_divergencias_abertas(self, unidade):
        """As divergências "cancelado pela cooperativa e ainda ativo" ABERTAS das famílias desta
        `unidade` (`unidade_ids`, a mesma regra da lista da recepção). A fonte da lista do backend
        (regra por unidade) e da pendência do balcão."""
        if not unidade:
            return self.browse()
        return self.sudo().search([("divergencia", "=", "cancelado_ativo"),
                                   ("resolvida", "=", False),
                                   ("unidade_ids", "in", unidade.ids)], order="id")

    def _gz_dominio_da_uc(self):
        """Os vínculos DESTA cooperativa com a UC da linha (BUG-08, onda 1): pela CHAVE da UC
        (`gz_uc_chave`, os dígitos sem os zeros à esquerda — `0996.091-30` = `996.091-30` =
        `99609130`), a mesma do índice "um titular por UC"; o texto exato continua valendo para o
        convênio que não é cooperativa (sem chave)."""
        self.ensure_one()
        dominio = [("convenio_id", "=", self.cooperativa_id.id)]
        chave = uc_chave(self.uc)
        if chave:
            return dominio + ["|", ("gz_uc_chave", "=", chave),
                              ("numero_identificacao", "=", self.uc)]
        return dominio + [("numero_identificacao", "=", self.uc)]

    def _gz_gemeas(self):
        """Quantas OUTRAS linhas desta remessa têm a mesma UC (pela chave) e a mesma competência
        — a cobrança duplicada. Sem dígitos na UC, o texto exato (como antes)."""
        self.ensure_one()
        chave = uc_chave(self.uc)
        if not chave:
            return self.search_count([
                ("remessa_id", "=", self.remessa_id.id), ("uc", "=", self.uc),
                ("competencia", "=", self.competencia), ("id", "!=", self.id)])
        self.flush_model(["remessa_id", "uc", "competencia"])
        self.env.cr.execute("""
            SELECT count(*) FROM gz_clinica_convenio_remessa_linha
             WHERE remessa_id = %s AND id != %s
               AND competencia IS NOT DISTINCT FROM %s
               AND NULLIF(ltrim(regexp_replace(COALESCE(uc, ''), '[^0-9]', '', 'g'), '0'), '')
                   = %s""", (self.remessa_id.id, self.id, self.competencia or None, chave))
        return self.env.cr.fetchone()[0]

    @api.private
    def _gz_contrato_atual(self, cadastro=None):
        """`(vínculo do titular ativo, início do contrato atual)` da família do `cadastro`.

        C3/BUG-02 (2011). O início é `data_inicio_contrato` do titular ATIVO (a readesão a põe em
        hoje; a transferência a repassa; a adesão retroativa a põe na data dela) — e não o
        MOMENTO do evento de adesão (`_gz_inicio_contrato_familia`), que numa adesão lançada com
        data passada é o dia do lançamento e faria toda linha anterior parecer "de contrato
        anterior". Sem titular ativo ou sem data: `(vazio, False)` — nada a comparar."""
        self.ensure_one()
        cadastro = cadastro or self.carteirinha_id
        vazio = self.env["gz.clinica.paciente.convenio"]
        if not cadastro:
            return vazio, False
        cadastro = cadastro.sudo()
        pessoa = cadastro.paciente_id if cadastro.tipo_titularidade == "titular" \
            else cadastro.titular_id
        if not pessoa:
            return vazio, False
        titular = vazio.sudo().search([
            ("paciente_id", "=", pessoa.id), ("convenio_id", "=", cadastro.convenio_id.id),
            ("tipo_titularidade", "=", "titular"), ("ativo", "=", True)], limit=1)
        if not titular:
            return vazio, False
        return vazio.browse(titular.id), titular.data_inicio_contrato or titular.data_adesao or False

    @api.private
    def _gz_anterior_ao_contrato(self, cadastro=None):
        """`(anterior, início)`: a competência da linha é ANTERIOR ao mês em que começou o
        contrato atual da família (C3/BUG-02, 2011). Igual ou posterior: não é anterior. Sem
        competência legível ou sem contrato atual: não é anterior (o comportamento de antes)."""
        self.ensure_one()
        inicio = self._gz_contrato_atual(cadastro)[1]
        competencia = self.remessa_id._gz_normalizar_competencia(self.competencia)
        if not (inicio and competencia):
            return False, inicio
        return competencia < inicio.strftime("%Y-%m"), inicio

    def _gz_vinculo_da_uc(self):
        """O vínculo DESTA linha dentro da UC — a pessoa certa, nunca a ordem (H2-M2, 2010b).

        A UC é da família: titular e dependentes têm o mesmo número. Com `limit=1` e a ordem do
        vínculo (`ativo desc, id desc`), o achado era o dependente mais novo, e a linha CANCELADO
        do titular tirava só esse dependente — o titular que a cooperativa cancelou (quem
        autoriza o desconto na fatura) continuava ativo, sem multa nem termo de cancelamento.

        Agora, por filtro explícito:
        1. o vínculo cujo paciente tem o CPF da linha (só os dígitos);
        2. SEM CPF: o TITULAR da UC (o ativo, se houver) — e, se a UC só tem dependentes com este
           número, o vínculo do titular deles neste convênio.
        3. COM CPF que não é de ninguém da UC (I1-B1, 2010b): nenhum vínculo. Cair no titular
           derrubaria a família inteira (multa, cascata) por causa de um dependente sem CPF no
           cadastro ou de um erro da cooperativa; a linha vira "sem cadastro na clínica" e a
           recepção confere.
        Sem titular identificável, nenhum vínculo: a linha não cai num dependente por acaso.

        Devolve `(vínculo, cpf_fora_da_uc)`: o segundo diz que a UC tem cadastro e o CPF da linha
        não é de ninguém dela — a conciliação então não procura o CPF em outra família.
        """
        self.ensure_one()
        Carteirinha = self.env["gz.clinica.paciente.convenio"]
        if not self.uc:
            return Carteirinha, False
        da_uc = Carteirinha.search(self._gz_dominio_da_uc())
        if not da_uc:
            return Carteirinha, False
        cpf = re.sub(r"\D", "", self.cpf or "")
        if cpf:
            do_cpf = da_uc.filtered(
                lambda v: re.sub(r"\D", "", v.paciente_id.vat or "") == cpf)
            if do_cpf:
                return do_cpf.filtered("ativo")[:1] or do_cpf[:1], False
            return Carteirinha, True
        titulares = da_uc.filtered(lambda v: v.tipo_titularidade == "titular")
        if not titulares:
            pessoas = da_uc.filtered(
                lambda v: v.tipo_titularidade == "dependente").titular_id
            if pessoas:
                titulares = Carteirinha.search([
                    ("convenio_id", "=", self.cooperativa_id.id),
                    ("paciente_id", "in", pessoas.ids),
                    ("tipo_titularidade", "=", "titular"),
                ])
        return titulares.filtered("ativo")[:1] or titulares[:1], False

    def action_gz_abrir_paciente(self):
        self.ensure_one()
        if not self.paciente_id:
            raise UserError(_("Esta linha não tem paciente vinculado."))
        return {
            "type": "ir.actions.act_window",
            "res_model": "res.partner",
            "res_id": self.paciente_id.id,
            "view_mode": "form",
        }
